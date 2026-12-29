"""D360 平台证据通过持久化的收件箱来源回查。"""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from aureus.channels import WebChannel
from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.language_runner import (
    learning_evidence_available,
    learning_evidence_current,
    trimmed_learning_sample,
)
from aureus.memory.language import LanguageStore
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from tests.people.test_social_ledger import ledger_rig as ledger_rig
from tests.web.app_builder import build_web_app
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password


def _perception() -> Perception:
    return Perception(
        "qq",
        "alice",
        "合成来信",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "group", "first"),
        source_message_id="first",
    )


def test_learning_evidence_survives_restart_and_recall(tmp_path: Path) -> None:
    path = tmp_path / "sources.db"
    clock = ManualClock(datetime(2026, 12, 10, tzinfo=UTC))
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    message = inbox.add(_perception())
    assert message is not None
    wrong = timeline.append("message", "同号本地消息", ActorType.USER)
    assert wrong.id == message.id
    queued = trimmed_learning_sample(inbox_message_to_record(message))
    assert queued is not None
    language = LanguageStore(path)
    language.open()
    language.observe([queued.sample], ())
    timeline.close()

    reopened = TimelineDatabase(path, clock)
    reopened.open()
    try:
        inbox = InboxStore(path, clock)
        scope = message.conversation.language_scope_key()
        with closing(open_connection(path)) as db:
            key, identifier = db.execute(
                "SELECT source_key, record_id FROM language_observations"
            ).fetchone()
            assert (key, identifier) == (f"inbox:{message.id}", message.id)
            assert learning_evidence_available(reopened, inbox, scope, key, identifier, db)
            assert learning_evidence_current(scope, key, identifier, db)
            inbox.mark_recalled(message.conversation, "first")
            assert not learning_evidence_available(reopened, inbox, scope, key, identifier, db)
            assert not learning_evidence_current(scope, key, identifier, db)
    finally:
        reopened.close()


def test_thread_reads_requested_inbox_source(ledger_rig) -> None:
    ledger, people, _, db = ledger_rig
    rig = Rig(db.parent)
    try:
        alice = people.meet("qq", "alice")
        bob = people.meet("qq", "bob")
        inbox = InboxStore(db, rig.clock)
        message = inbox.add(_perception())
        assert message is not None
        wrong = rig.timeline.append(
            "message",
            "同号旧消息",
            ActorType.PERSON,
            actor_id="bob",
            metadata={"person_id": bob.id, "channel": "web"},
        )
        assert wrong.id == message.id
        rig.app = build_web_app(
            config=rig.config,
            auth=rig.auth,
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=rig.sessions,
                timeline_db=rig.timeline,
                people_directory=people,
                social_ledger=ledger,
                inbox_store=inbox,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=lambda key: key == message.conversation,
            ),
        )
        set_password(rig)
        with rig.client() as client:
            login(client, GOOD)
            payload = {"topic": "合成话题", "record_id": message.id, "source_kind": "inbox"}
            headers = {"Origin": "http://testserver"}
            path = f"/api/people/{alice.id}/threads"
            assert client.post(path, headers=headers, json=payload).status_code == 200
            assert (
                client.post(
                    f"/api/people/{bob.id}/threads", headers=headers, json=payload
                ).status_code
                == 422
            )
            assert (
                client.post(
                    path, headers=headers, json={**payload, "source_kind": "timeline"}
                ).status_code
                == 422
            )
            inbox.mark_recalled(message.conversation, "first")
            assert client.post(path, headers=headers, json=payload).status_code == 422
        with closing(open_connection(db)) as conn:
            row = conn.execute(
                "SELECT evidence_ref FROM person_threads WHERE topic = ?", ("合成话题",)
            ).fetchone()
            assert row[0] == f"inbox:{message.id}"
    finally:
        rig.close()
