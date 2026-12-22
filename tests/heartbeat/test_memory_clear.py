"""Maintainer working-memory reset across both modes and in-flight work (D433)."""

import asyncio
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from aureus.attention import Priority, SummaryOutcome
from aureus.attention.working_memory import CHECKPOINT, TASK
from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel, thought_slot
from aureus.heartbeat.conversation_round import _Heard
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.navigation_enter import WEB_KEY
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.reply_outbox import ReplyOutbox
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_working_memory import NOW, _heartbeat, _Organs

WEB = Perception("web", "local", "/clear_soft", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)


@pytest.fixture
def host(tmp_path: Path) -> Iterator[Heartbeat]:
    clock = ManualClock(NOW)
    path = tmp_path / "memory.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    try:
        config = HeartbeatConfig(working_memory_capacity=2, working_memory_retain=1)
        heart = _heartbeat(tmp_path, clock, timeline, config, _Organs(), InboxStore(path, clock))
        timeline.append(
            CHECKPOINT,
            "ordinary",
            ActorType.ME,
            metadata={"through": 0, "summaries": {"all": "old"}},
        )
        timeline.append(
            TASK,
            "curated",
            ActorType.ME,
            metadata={"source": "focus", "activity_projection": "tool_v1", "revision": 0},
        )
        assert heart._working_memory is not None
        heart._working_memory.restore()
        yield heart
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("hard", [False, True])
async def test_clear_preserves_history_seen_actions_and_correct_summary(
    host: Heartbeat, tmp_path: Path, hard: bool
) -> None:
    timeline = host._timeline
    memory = host._working_memory
    assert memory is not None
    records = [
        timeline.append(
            "message",
            text,
            ActorType.USER,
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web"},
        )
        for text in ("oldest", "middle", "newest")
    ]
    await host._focus_memory.record_rule_items(records, reason="test", scope_label="web", now=NOW)
    await host._focus_memory.record_activity("action", "kept", scope_label="web", now=NOW)
    host._focus_memory.set_nightly_reflection("night")
    for record in records:
        host._unanswered.add(_Heard(WEB, record, True), Priority.USER, "web")
    assert await memory.dialogue_window(exclude=()) == records[-2:]
    assert await clear_working_memory(host, WEB, before_id=None, hard=hard) == {
        records[1].id,
        records[2].id,
    }
    assert [heard.record for heard in host._unanswered] == records[:1]
    assert "night" in await host._focus_memory.summary()
    host._focus_memory.set_nightly_reflection("")
    assert (
        await memory.finish(SummaryOutcome(records[1].id, {"all": "late"}, revision=0), NOW) == ()
    )
    reopened = _heartbeat(
        tmp_path,
        ManualClock(NOW),
        timeline,
        host._config,
        _Organs(),
        host._conversation.inbox_store,
    )
    for current in (host, reopened):
        working = current._working_memory
        assert working is not None
        if current is not host:
            working.restore()
        assert await working.summaries() == ({} if hard else {"all": "old"})
        assert await current._focus_memory.summary() == ("" if hard else "curated")
        assert not await working.dialogue_window(exclude=())
        assert not current.focus_memory_store.items()
        assert not current.focus_memory_store.unseen([row.id for row in records])
        assert current.focus_memory_store.activities()[0]["summary"] == "kept"
        assert await current._conversation.chat_history.project_many(records) == records[:1]
    assert timeline.get_many([row.id for row in records]) == records


@pytest.mark.asyncio
async def test_late_focus_compaction_and_later_recovery_cannot_restore_hard_clear(
    host: Heartbeat,
) -> None:
    focus = host._focus_memory
    originals = [host._timeline.append("message", text, ActorType.USER) for text in ("A", "B")]
    await focus.record_rule_items(originals, reason="test", scope_label="web", now=NOW)
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(request: OrganRequest) -> OrganResponse:
        started.set()
        await release.wait()
        return OrganResponse(request.organ_id, "obsolete")

    task = asyncio.create_task(focus.compact(2, 1, NOW, delayed, ModelPreference.PREFERRED))
    await asyncio.wait_for(started.wait(), timeout=3)
    await clear_working_memory(host, WEB, before_id=None, hard=True)
    release.set()
    assert await task == ()
    assert await focus.summary() == ""
    inbox = host._conversation.inbox_store
    assert inbox is not None
    inbox.mark_recalled(ConversationKey("qq", "bot", "group", "room"), "earlier")
    assert await focus.compact(2, 1, NOW, delayed, ModelPreference.PREFERRED) == ()
    assert await focus.summary() == ""
    assert host._working_memory is not None
    assert await host._working_memory.prepare(NOW, ModelPreference.PREFERRED) is None


@pytest.mark.asyncio
async def test_failed_change_rolls_back_inbox_focus_and_checkpoint(
    host: Heartbeat, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox = host._conversation.inbox_store
    assert inbox is not None
    source = Perception(
        "qq",
        "owner",
        "pending",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "original"),
    )
    message = inbox.add(source)
    assert message is not None
    record = inbox_message_to_record(message)
    await host._focus_memory.record_rule_items([record], reason="test", scope_label="qq", now=NOW)
    host._unanswered.add(_Heard(source, record, False), Priority.CONTACT, message.conversation)
    checkpoints = host._timeline.query(TimelineQuery(event_type=CHECKPOINT))

    def fail(connection: sqlite3.Connection) -> None:
        connection.execute("DELETE FROM working_memory_focus_items")
        raise sqlite3.OperationalError("simulated write failure")

    monkeypatch.setattr(host.focus_memory_store, "clear_active", fail)
    with pytest.raises(sqlite3.OperationalError, match="simulated write failure"):
        await clear_working_memory(host, source, before_id=message.id + 1, hard=True)
    assert inbox.get_message_by_id(message.id) is not None
    assert host.focus_memory_store.items()[0]["record_id"] == message.id
    assert host._timeline.query(TimelineQuery(event_type=CHECKPOINT)) == checkpoints
    assert await host._focus_memory.summary() == "curated"
    assert [heard.record for heard in host._unanswered] == [record]


@pytest.mark.asyncio
async def test_clear_reprojects_active_view_and_keeps_other_session_drafts(host: Heartbeat) -> None:
    row = host._timeline.append(
        "message",
        "original",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web"},
    )
    navigation = host._navigation
    navigation.current = PlatformConversationEntry(WEB_KEY, "web")
    snapshot = navigation.pages.render_page(
        await navigation.pages.conversation_page(WEB_KEY), "web", ()
    )
    assert "original" in snapshot.body_text
    host.set_pseudo_cli_snapshot(replace(snapshot, model_context_text="cached prompt"))
    navigation.pages.page_index, navigation.pages.page_anchor = 2, row.id
    navigation.pages._platform_anchors.append(row.id)

    async def pending() -> None:
        await asyncio.Event().wait()

    thought_slot.start(
        host,
        pending(),
        name="reply",
        strategy=host._current_strategy(),
        replying_to=(_Heard(WEB, row, True),),
    )
    terminal = replace(WEB, channel="terminal")
    discard = Mock()
    outbox = host._reply_outbox = ReplyOutbox(
        ManualClock(NOW),
        HeartbeatConfig(typing_delay_enabled=True),
        Mock(return_value=True),
        discard,
        Mock(),
    )
    for target in (WEB, terminal):
        outbox.enqueue(target, row, ["first", "later"], None, None)
    await clear_working_memory(host, terminal, before_id=None, hard=False)
    await host.wait_for_thought()
    assert host._thought is not None and host._thought.preserve_inbox_batch
    assert outbox.has_pending(WEB) and not outbox.has_pending(terminal)
    assert host.pseudo_cli_snapshot() == snapshot
    assert navigation.pages.page_index == 2
    await clear_working_memory(host, WEB, before_id=None, hard=True)
    await host._collect_finished_thought()
    assert not host._unanswered and not outbox.pending
    assert discard.call_count == 2
    page = host.pseudo_cli_snapshot()
    assert page is not None and page.mode == "in_conversation"
    assert "original" not in page.body_text and not page.model_context_text
    assert navigation.pages.page_index == 0 and navigation.pages.page_anchor is None
    assert not navigation.pages._platform_anchors


@pytest.mark.asyncio
async def test_failed_view_refresh_keeps_committed_clear_ids(
    host: Heartbeat, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    row = host._timeline.append(
        "message",
        "old",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web"},
    )
    navigation = host._navigation
    navigation.current = PlatformConversationEntry(WEB_KEY, "web")
    navigation.pages.render_page(await navigation.pages.conversation_page(WEB_KEY), "web", ())
    monkeypatch.setattr(
        navigation.pages,
        "conversation_page",
        AsyncMock(side_effect=sqlite3.OperationalError("read failed")),
    )
    assert await clear_working_memory(host, WEB, before_id=None, hard=True) == {row.id}
    assert host.pseudo_cli_snapshot() is None
    assert "read failed" in caplog.text
    assert await host._conversation.chat_history.project(row) is None


@pytest.mark.asyncio
async def test_old_review_rejected_but_new_selection_can_be_saved(host: Heartbeat) -> None:
    started, release = asyncio.Event(), asyncio.Event()
    focus = host._focus_memory
    original = host._timeline.append("message", "old", ActorType.USER)

    async def select(request: OrganRequest) -> OrganResponse:
        started.set()
        await release.wait()
        suggestion = json.dumps({"items": [{"id": original.id, "why": "pending"}]})
        return OrganResponse(request.organ_id, suggestion)

    task = asyncio.create_task(
        focus.select_page(
            [original],
            scope_label="local",
            user_name="owner",
            timezone=None,
            preference=ModelPreference.PREFERRED,
            now=NOW,
            call=select,
        )
    )
    await asyncio.wait_for(started.wait(), timeout=3)
    await clear_working_memory(host, WEB, before_id=None, hard=False)
    release.set()
    await task
    new = host._timeline.append("message", "current", ActorType.USER)
    await focus.record_rule_items([new], reason="test", scope_label="local", now=NOW)
    assert [row["record_id"] for row in host.focus_memory_store.items()] == [new.id]
