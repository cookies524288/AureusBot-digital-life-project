"""旧平台消息仍可浏览，但不重新触发心跳。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.conversation_round import MentionPull, _ReplyJob, with_mention_pull
from aureus.heartbeat.dialogue_format import _dialogue_line
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.inbox_attention import InboxResidence
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.navigation_enter import enter
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.reply_strategy import choose_strategy
from aureus.timeline import TimelineQuery
from tests.test_inbox_native_viewport import room as room


def _message(text: str, message_id: str, *, timestamp: int | None = None) -> Perception:
    return Perception(
        "qq",
        "friend",
        text,
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", message_id),
        source_timestamp=timestamp,
    )


def test_stale_configuration_and_effective_timestamp_are_explicit(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    old = store.add(
        _message("旧来信", "old", timestamp=int((now - timedelta(hours=1)).timestamp()))
    )
    assert old is not None
    record = inbox_message_to_record(old)
    assert record.timestamp == now - timedelta(hours=1)
    line = _dialogue_line(record, "用户", UTC)
    assert "源时间" not in line
    assert "23:00" in line


@pytest.mark.asyncio
async def test_mention_pull_counts_real_recent_messages_only(tmp_path) -> None:
    now = datetime(2026, 12, 10, tzinfo=UTC)
    clock = ManualClock(now)
    store = InboxStore(tmp_path / "inbox.db", clock)
    key = ConversationKey("qq", "bot", "group", "room")
    old = store.add(_message("旧", "old", timestamp=int((now - timedelta(hours=1)).timestamp())))
    fresh = store.add(
        _message("新", "fresh", timestamp=int((now - timedelta(minutes=1)).timestamp()))
    )
    assert old and fresh
    assert store.count_recent_messages(key, since=now - timedelta(minutes=5), now=now) == 1
    strategy = choose_strategy(None, HeartbeatConfig())
    job = _ReplyJob(
        strategy=strategy,
        history=(inbox_message_to_record(old), inbox_message_to_record(fresh)),
        messages=(),
        user_name="",
        full_context="",
        replyer_context="",
        judge_context="",
        judge_history=(),
        base_strategy=strategy,
        person_id=None,
        viewer_is_user=False,
        build_contexts=lambda full, reply, mood: (full, reply),
        residence=InboxResidence(key, 35),
    )
    result = with_mention_pull(job, (MentionPull(key, "room", 0),), now, store)
    assert result.recent_message_count == 1


@pytest.mark.asyncio
async def test_old_priority_and_returned_batch_do_not_start_planner(room) -> None:
    heart, store, clock, _entry, organs = room
    from dataclasses import replace

    from aureus.attention.inbox import Priority
    from aureus.heartbeat.conversation_round import _Heard

    now = clock.now()
    old = int((now - timedelta(hours=1)).timestamp())
    own = store.add_delivered(
        replace(_message("己方原件", "own"), sender_id="bot"), sender_name="助手"
    )
    mention = store.add(replace(_message("旧提及", "mention", timestamp=old), mentioned=True))
    quote = store.add(replace(_message("旧引用", "quote", timestamp=old), quoted_message_id="own"))
    assert own and mention and quote
    inbox = heart._platform_inbox
    assert (await inbox.priority_messages(min_timestamp=now - timedelta(minutes=30))).messages == []
    assert {m.id for m in (await inbox.priority_messages()).messages} == {mention.id, quote.id}
    heart._enqueue_reply(
        _Heard(mention.perception, inbox_message_to_record(mention), False), Priority.MENTION
    )
    await heart._maybe_start_thought()
    assert not heart._unanswered and heart._thought is None
    interrupted = heart._timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
    assert interrupted[-1].metadata["reason"] == "消息已过期，不再作为新消息回复"
    assert not organs.requests


@pytest.mark.asyncio
async def test_enter_all_expired_unread_opens_browsing_round(room) -> None:
    heart, store, clock, entry, organs = room
    old = int((clock.now() - timedelta(hours=1)).timestamp())
    assert store.add(_message("一小时前的原件", "old", timestamp=old))
    await enter(heart._navigation, EnterPlatformConversation(entry, 10))
    assert heart._thought and heart._thought.navigation_opened
    await heart.wait_for_thought()
    planner = next(request for request in organs.requests if request.context.get("task") == "plan")
    assert "距今约 60 分钟" in planner.prompt
    assert "收到新消息" not in planner.prompt
