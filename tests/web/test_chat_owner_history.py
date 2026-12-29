"""Authenticated console history joins owner originals without consuming unread state."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.heartbeat import EVENT_MESSAGE, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, VisibilityScope
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import NOW

HISTORY = "/api/history?include_inbox=true"
OWNER = ConversationKey("qq", "100", "private", "200")
OTHER = replace(OWNER, recipient_id="300")
type History = tuple[ConfigRig, InboxStore, PeopleDirectory, set[ConversationKey]]


@pytest.fixture
def history(tmp_path: Path) -> Iterator[History]:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    people = PeopleDirectory(tmp_path / "people.db", clock)
    people.open()
    people.ensure_user("Owner", [("qq", OWNER.recipient_id), ("web", "local")])
    allowed = {OWNER, OTHER}
    rig = ConfigRig(
        tmp_path,
        clock=clock,
        inbox_store=inbox,
        people_directory=people,
        allows_inbox_conversation=allowed.__contains__,
    )
    try:
        yield rig, inbox, people, allowed
    finally:
        rig.close()
        people.close()


def incoming(text: str, key: ConversationKey = OWNER) -> Perception:
    return Perception(
        key.platform,
        key.recipient_id,
        text,
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
        route=MessageRoute(
            key.account_id, key.kind, key.recipient_id, text, key.temporary_group_id
        ),
    )


def test_history_checks_current_ownership_route_and_original(history: History) -> None:
    rig, inbox, people, allowed = history
    assert rig.client.get(HISTORY).status_code == 401
    rig.log_in()
    group = replace(OWNER, kind="group")
    temporary = replace(OWNER, temporary_group_id="400")
    allowed.update([group, temporary])
    inbox.add(incoming("owner"))
    inbox.add(incoming("not linked", OTHER))
    inbox.add(incoming("wrong bot", replace(OWNER, account_id="500")))
    inbox.add(incoming("group", group))
    inbox.add(incoming("temporary", temporary))
    inbox.add(replace(incoming("other sender"), sender_id=OTHER.recipient_id))
    inbox.add(replace(incoming("wrong trust"), trust=TrustLevel.VERIFIED_CONTACT))
    inbox.add(replace(incoming("wrong scope"), visibility=VisibilityScope.GROUP))
    inbox.add(incoming("/help"))
    inbox.add_delivered(incoming("outgoing"), sender_name="Bot")
    inbox.archive(incoming("archived"), sender_name="", conversation_name="", notice=False)
    inbox.archive(incoming("notice"), sender_name="", conversation_name="", notice=True)
    assert rig.client.get("/api/history").json() == []
    visible = rig.client.get(HISTORY).json()
    assert [item["content"] for item in visible] == ["owner"]
    assert rig.client.get(HISTORY + "&limit=1").json() == visible
    original = inbox.find_platform_message(OWNER, "owner")
    assert original and original.status == "unread"
    allowed.remove(OWNER)
    assert rig.client.get(HISTORY).json() == []
    allowed.add(OWNER)
    people.ensure_user("Owner", [("web", "local")])
    assert rig.client.get(HISTORY).json() == []


def test_history_never_replays_withdrawn_inbox_copies(history: History) -> None:
    rig, inbox, _, _ = history
    rig.log_in()
    original = inbox.add(incoming("original"))
    assert original
    rig.timeline.append(
        EVENT_MESSAGE,
        "copy",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "qq", "inbox_message_id": original.id},
    )
    for metadata in ({"channel": "qq"}, {"message_id": "original"}):
        rig.timeline.append(
            EVENT_MESSAGE,
            "legacy",
            ActorType.USER,
            visibility=VisibilityScope.USER_ONLY,
            metadata=metadata,
        )
    assert len(rig.client.get("/api/history").json()) == 3
    assert [item["content"] for item in rig.client.get(HISTORY).json()] == ["original"]
    assert rig.client.get(HISTORY + "&since_id=0").json() == []
    inbox.mark_recalled(OWNER, "original")
    assert rig.client.get(HISTORY).json() == []


def test_history_pages_by_receipt_time_with_separate_tied_ids(history: History) -> None:
    rig, inbox, people, _ = history
    rig.log_in()
    people.ensure_user("Owner", [("qq", OWNER.recipient_id), ("qq", OTHER.recipient_id)])
    terminal = rig.timeline.append(
        EVENT_MESSAGE,
        "terminal",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "terminal"},
    )
    first = inbox.add(replace(incoming("first"), source_timestamp=1))
    second = inbox.add(incoming("second", OTHER))
    assert first and second and terminal.id == first.id
    web = rig.timeline.append(
        EVENT_MESSAGE,
        "web",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web"},
    )
    rig.clock.advance(timedelta(microseconds=1))
    reply = rig.timeline.append(
        EVENT_REPLY_DELIVERED,
        "reply",
        ActorType.ME,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "qq", "source_inbox_message_id": second.id, "message_id": "sent"},
    )
    rows = rig.client.get(HISTORY).json()
    assert [row["id"] for row in rows] == [terminal.id, web.id, -first.id, -second.id, reply.id]
    assert rows[0]["channel"] == "terminal" and rows[0]["who"] == "user"
    assert rows[2] == {
        "id": -first.id,
        "time": NOW.isoformat(),
        "who": "user",
        "channel": "qq",
        "content": "first",
        "message_key": f"qq-inbox:{first.id}",
    }
    page = HISTORY + "&limit=2"
    assert rig.client.get(page).json() == rows[-2:]
    assert (
        rig.client.get(page + f"&before_id={reply.id}&before_inbox_id={second.id}").json()
        == rows[1:3]
    )
    assert (
        rig.client.get(page + f"&before_id={web.id}&before_inbox_id={first.id}").json() == rows[:1]
    )
    assert rig.client.get(HISTORY + "&replies_only=true").json() == rows[-1:]
    assert rig.client.get(HISTORY + "&since_id=0").json() == rows[:2] + rows[-1:]
    assert rig.client.get(HISTORY + "&before_inbox_id=0").status_code == 422
    assert rig.client.get(HISTORY + "&since_id=1&before_inbox_id=1").status_code == 422
