"""D285：启动只结算已落盘结果；清空只留确实未移交的失败事实。"""

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from aureus.common import InitiativeConfig
from aureus.feedback import PROACTIVE_CONTACT, Outcome
from aureus.heartbeat import (
    EVENT_INITIATIVE_CONSIDERED,
    EVENT_INITIATIVE_RESULT,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_records import (
    INTERNAL_REPLY_RECORD,
    PLANNED_REPLY_EMOJI,
    delivery_callbacks,
)
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, consider
from tests.heartbeat.test_judging_flow import CHANNEL, Rig

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    opened = Env(tmp_path)
    yield opened
    for rig in opened.rigs:
        await rig.heartbeat.shut_down()
    for store in reversed(opened.closers):
        store.close()


async def _offline_answer(env: Env) -> tuple[InitiativeConfig, TimelineRecord]:
    """让一次主动联系等待，再在心跳没处理时把用户的来信落进时间线。"""
    policy = InitiativeConfig(enabled=True, max_per_day=1)
    rig = env.build(due_reminder=True, policy=policy)
    await rig.exchange("你好")
    await consider(env, rig)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    env.clock.advance(timedelta(hours=1))
    rig.timeline.append(
        EVENT_MESSAGE,
        "我在",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    await rig.heartbeat.shut_down()
    return policy, considered


def _initiative_record(rig: Rig, *, planned_emoji: bool = False) -> TimelineRecord:
    metadata = {
        "initiative": True,
        "to_user": True,
        "channel": CHANNEL,
        "reply_segments": ["主动问候"],
        INTERNAL_REPLY_RECORD: True,
    }
    if planned_emoji:
        metadata[PLANNED_REPLY_EMOJI] = True
    return rig.timeline.append(
        EVENT_MESSAGE,
        "主动问候",
        ActorType.ME,
        visibility=VisibilityScope.USER_ONLY,
        metadata=metadata,
    )


def _queue_unhanded(
    rig: Rig, record: TimelineRecord, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], None]:
    """模拟已记录、尚未交给通道的主动文字和一份可选表情。"""
    outbox = rig.heartbeat._reply_outbox
    deliver_due = outbox._deliver_due
    monkeypatch.setattr(outbox, "_deliver_due", lambda *_: None)
    target = Perception(
        CHANNEL,
        "local",
        "在吗",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
    )
    outbox.enqueue(target, record, ("主动问候",), None, None)
    outbox.enqueue(target, record, (), None, None, emoji=EmojiReplyPart("synthetic-optional"))

    def deliver_all() -> None:
        monkeypatch.setattr(outbox, "_deliver_due", deliver_due)
        outbox.deliver_due()

    return deliver_all


async def _clear_via(rig: Rig, action: str) -> None:
    heartbeat = rig.heartbeat
    if action == "stop":
        await heartbeat.shut_down()
        return
    if action == "pause":
        heartbeat.set_maintenance_paused(True)
    else:
        heartbeat.halt("合成测试急停")
    await heartbeat.flush_channel_records()
    await heartbeat.shut_down()


async def test_offline_answer_settles_before_wake_up_returns(env: Env) -> None:
    policy, considered = await _offline_answer(env)

    restored = env.build(policy=policy)

    [result] = restored.records(EVENT_INITIATIVE_RESULT)
    assert result.metadata == {
        "answered": True,
        "message_id": considered.metadata["message_id"],
    }
    assert restored.heartbeat._initiative.state.pending_since is None
    feedback = env.feedback.find_by_source(PROACTIVE_CONTACT, considered.metadata["message_id"])
    assert feedback is not None and feedback.outcome is Outcome.SUCCESS


async def test_cancelled_startup_settles_the_offline_answer_once(env: Env) -> None:
    policy, considered = await _offline_answer(env)

    restored = env.build(policy=policy, wake=False)
    running = asyncio.create_task(restored.heartbeat.run())
    try:
        async with asyncio.timeout(5):
            while restored.heartbeat.downtime is None:
                await asyncio.sleep(0.01)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)

    [result] = restored.records(EVENT_INITIATIVE_RESULT)
    assert result.metadata == {
        "answered": True,
        "message_id": considered.metadata["message_id"],
    }
    again = env.build(policy=policy)
    assert again.records(EVENT_INITIATIVE_RESULT) == [result]


@pytest.mark.parametrize("action", ["stop", "pause", "halt"])
async def test_clear_records_only_the_unhanded_text(
    env: Env, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    rig = env.build(due_reminder=True, policy=InitiativeConfig(enabled=True))
    record = _initiative_record(rig)
    deliver_all = _queue_unhanded(rig, record, monkeypatch)

    await _clear_via(rig, action)

    deliver_all()
    [failure] = rig.records(EVENT_REPLY_DELIVERY_FAILED)
    assert failure.metadata["reply_id"] == record.id
    assert failure.metadata["segment"] == 1
    assert failure.metadata["segment_total"] == 1
    assert "未投递" in failure.content
    assert not rig.sent

    env.clock.advance(timedelta(minutes=11))
    restored = env.build(policy=InitiativeConfig(enabled=True))
    assert restored.records(EVENT_REPLY_DELIVERY_FAILED) == [failure]
    assert not restored.sent


async def test_clear_keeps_a_recorded_planned_emoji_failure(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = env.build(due_reminder=True, policy=InitiativeConfig(enabled=True))
    record = _initiative_record(rig, planned_emoji=True)
    outbox = rig.heartbeat._reply_outbox
    monkeypatch.setattr(outbox, "_deliver_due", lambda *_: None)
    target = Perception(
        CHANNEL,
        "local",
        "在吗",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
    )
    outbox.enqueue(target, record, (), None, None, emoji=EmojiReplyPart("synthetic-planned"))

    await rig.heartbeat.shut_down()

    [failure] = rig.records(EVENT_REPLY_DELIVERY_FAILED)
    assert failure.metadata["reply_id"] == record.id
    assert failure.metadata.get("segment") is None
    assert failure.metadata[PLANNED_REPLY_EMOJI] is True


async def test_text_receipt_preserves_planned_emoji_evidence(env: Env) -> None:
    rig = env.build()
    record = _initiative_record(rig, planned_emoji=True)
    confirm, _ = delivery_callbacks(rig.timeline, record, record.content, 1)
    confirm()
    [receipt] = rig.records(EVENT_REPLY_DELIVERED)
    assert receipt.metadata["segment"] == receipt.metadata["segment_total"] == 1
    assert receipt.metadata[PLANNED_REPLY_EMOJI] is True
