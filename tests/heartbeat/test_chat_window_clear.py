"""Maintainer clears affect bot projections, leaving local originals available (D433)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection

import pytest

from aureus.attention.working_memory import WorkingMemory
from aureus.common import ManualClock
from aureus.common.sqlite import read_only_connection
from aureus.heartbeat.chat_history import ChatHistory, clear_chat_window
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.platform_history import HistoryQuery, PlatformHistory
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.timeline.database import PrivateEvent
from aureus.timeline.platform_history import LegacyPlatformHistory
from aureus.web.inbox_history import inbox_message
from tests.heartbeat.test_judging_flow import make_rig


async def _clear(
    timeline: TimelineDatabase, source: Perception, limit: int, before_id: int | None = None
) -> frozenset[int]:
    def change(db: Connection) -> tuple[frozenset[int], list[PrivateEvent]]:
        ids = clear_chat_window(db, source, before_id=before_id, limit=limit)
        checkpoint = WorkingMemory.clear_checkpoint(
            db, hard=False, local_ids=ids if before_id is None else None, previous=None
        )
        return ids, [checkpoint]

    return await timeline.audited_change(change)


@pytest.mark.asyncio
async def test_archived_window_excludes_both_directions_and_preserves_local_history(
    tmp_path: Path,
) -> None:
    path = tmp_path / "chat.db"
    clock = ManualClock(datetime(2026, 12, 19, tzinfo=UTC))
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)

    def message(text: str, account: str = "bot") -> Perception:
        return Perception(
            "qq",
            "peer",
            text,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(account, "group", "group", text),
        )

    try:
        old = store.add(message("old"))
        incoming = store.add(message("cleared in"))
        outgoing = store.add_delivered(
            replace(message("cleared out"), sender_id="bot"), sender_name="Bot"
        )
        other = store.add(message("other", "another bot"))
        store.archive(message("notice"), sender_name="", conversation_name="", notice=True)
        command = store.archive(
            message("/clear_soft"), sender_name="", conversation_name="", notice=False
        )
        assert old and incoming and outgoing and other and command
        store.mark_read([old.id, incoming.id])
        key = incoming.conversation
        revision = store.global_history_revision()
        ids = await _clear(timeline, command.perception, 2, command.id)
        assert ids == {incoming.id, outgoing.id}
        store = InboxStore(path, clock)
        assert store.global_history_revision() == revision
        assert store.get_message_by_id(other.id) == other
        assert store.find_platform_message(key, "cleared in") is None
        assert store.find_platform_message(key, "cleared out") is None
        assert store.get_focus_records(ids) == {}
        bot = ChatHistory(timeline, store, lambda _: True)
        assert await bot.project(inbox_message_to_record(incoming)) is None
        assert [row.id for row in bot.inbox_page(key, None, 10)[0]] == [old.id]
        listing = store.list_conversations(include_preview=True)
        assert next(row for row in listing if row.key == key).last_message_preview is None
        history = PlatformHistory(store, LegacyPlatformHistory(path), clock)
        result = history.read(key, VisibilityScope.GROUP, HistoryQuery(10, None, None))
        assert "old" in result and "cleared" not in result
        visible = {
            item.id: inbox_message(item) for item in store.list_messages(key, visible_to_user=True)
        }
        assert visible[incoming.id]["content"] == "cleared in"
        assert visible[incoming.id]["direction"] == "incoming"
        assert visible[outgoing.id]["content"] == "cleared out"
        assert visible[outgoing.id]["direction"] == "outgoing"
        new = store.add(replace(message("new"), quoted_message_id="cleared in"))
        assert new
        assert await _clear(timeline, command.perception, 2, command.id) == {old.id}
        assert await _clear(timeline, command.perception, 2, command.id) == set()
        page, older = bot.inbox_page(key, None, 10)
        assert not older and [row.id for row in page] == [new.id]
        assert "chat_references" not in page[0].metadata
        assert [row.id for row in store.list_unread(key)] == [new.id]
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_local_clear_survives_restart_and_respects_channel_and_receipts(
    tmp_path: Path,
) -> None:
    rig = make_rig([], tmp_path, None)
    heart, timeline = rig.heartbeat, rig.timeline
    heart.attach_channel("web", rig.sent.append)
    scope = VisibilityScope.USER_ONLY
    source = Perception("web", "local", "/clear_soft", scope, TrustLevel.VERIFIED_USER)
    try:
        old, incoming, terminal = [
            timeline.append(
                "message",
                content,
                ActorType.USER,
                actor_id="local",
                visibility=scope,
                metadata={"channel": channel, "trust": "verified_user"},
            )
            for channel, content in (("web", "old"), ("web", "new"), ("terminal", "terminal"))
        ]
        draft = timeline.append(
            "message",
            "draft",
            ActorType.ME,
            visibility=scope,
            metadata={"channel": "web", "outbox_internal": True, "to_user": True},
        )
        delivered = timeline.append(
            "reply_delivered",
            "reply",
            ActorType.ME,
            visibility=scope,
            metadata={"channel": "web", "reply_id": draft.id, "segment": 1},
        )
        legacy = timeline.platform_history
        assert legacy.web_private_window(0, 10) == (old, incoming, delivered)
        ids = await _clear(timeline, source, 2)
        assert ids == {incoming.id, delivered.id}
        with read_only_connection(tmp_path / "aureus.db") as connection:
            assert legacy.web_private_window(0, 10, connection=connection) == (old,)
            assert legacy.web_private_evidence(connection, incoming.id) == incoming
            assert legacy.web_private_evidence(connection, delivered.id) == delivered
        listing = await heart._navigation._web_entry()
        assert listing and listing.last_message_preview is None
        page = await heart._navigation.pages.conversation_page(WEB_KEY)
        assert [row.content for row in page.messages] == ["old"]
        assert await _clear(timeline, source, 2) == {old.id}
        fresh = timeline.append(
            "message", "fresh", ActorType.USER, visibility=scope, metadata={"channel": "web"}
        )
        assert timeline.get(incoming.id) == incoming and timeline.get(delivered.id) == delivered
    finally:
        await heart.shut_down()
        rig.ledger.close()
        timeline.close()
    reopened = TimelineDatabase(tmp_path / "aureus.db", heart._clock)
    reopened.open()
    try:
        history = ChatHistory(reopened, None, lambda _: True)
        assert await history.project_many([old, incoming, delivered, terminal, fresh]) == [
            terminal,
            fresh,
        ]
        assert reopened.query(
            TimelineQuery(
                event_types=("message", "reply_delivered"),
                visibility=scope,
                without_metadata=("outbox_internal",),
            )
        ) == [old, incoming, terminal, delivered, fresh]
    finally:
        reopened.close()
