"""全局无聊值使用时间线里的真实刺激，失败和草稿不造成清零。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.body.signals import compute_global_boredom
from aureus.common import BodyConfig, ManualClock
from aureus.heartbeat import events
from aureus.heartbeat.boredom_stimulation import BoredomStimulation, EffectiveActivity
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery

START = datetime(2026, 12, 7, 12, tzinfo=UTC)


def test_default_boredom_reaches_action_threshold_after_fifteen_idle_minutes() -> None:
    config = BodyConfig()
    clock = ManualClock(START)
    initial = compute_global_boredom(clock.now(), None, START, config)
    assert initial.level == 0 and initial.last_stimulation_at is None
    clock.advance(timedelta(minutes=14))
    assert not compute_global_boredom(clock.now(), None, START, config).high
    clock.advance(timedelta(minutes=1))
    active = compute_global_boredom(clock.now(), None, START, config)
    assert active.high and active.idle_minutes == 15
    off = compute_global_boredom(clock.now(), None, START, BodyConfig(boredom_enabled=False))
    assert not off.enabled and off.level == 0.0 and not off.high


@pytest.mark.asyncio
async def test_recovery_and_runtime_refresh_use_completed_events(tmp_path: Path) -> None:
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock := ManualClock(START))
    timeline.open()
    try:
        await timeline.async_append(
            events.EVENT_MESSAGE, "测试来信", ActorType.USER, metadata={"channel": "terminal"}
        )
        config = BodyConfig()
        clock.advance(timedelta(minutes=40))
        await timeline.async_append(events.EVENT_MESSAGE, "未送达草稿", ActorType.ME)
        await timeline.async_append(
            events.EVENT_EXPLORATION_RESULT,
            "读取失败",
            ActorType.ME,
            metadata={"outcome": "fetch_failed"},
        )
        clock.advance(timedelta(hours=2))
        state = BoredomStimulation(timeline, clock, enabled=True)
        state.restore()
        assert state.last_stimulation_at is None
        before = compute_global_boredom(clock.now(), state.last_stimulation_at, START, config)
        assert before.high

        await timeline.async_append(
            events.EVENT_EXPLORATION_RESULT,
            "已浏览但无新发现",
            ActorType.ME,
            metadata={"outcome": "boring"},
        )
        await state.refresh(before.level, ignored_action="explore")
        assert state.last_stimulation_at is None
        await state.relieve(EffectiveActivity.EXPLORE, before.level, "合成发现材料")
        assert state.last_stimulation_at == clock.now()
        assert state.describe_last_relief() == "探索完成 · 刚刚"
        after = compute_global_boredom(clock.now(), state.last_stimulation_at, START, config)
        assert after.level == 0.0
        [relief] = timeline.query(TimelineQuery(event_type=events.EVENT_BOREDOM_RELIEVED))
        assert relief.metadata["previous_level"] == before.level
        assert relief.metadata["summary"] == "合成发现材料"

        clock.advance(timedelta(minutes=15))
        await timeline.async_append(
            events.EVENT_BOREDOM_RELIEVED, "旧版来信", ActorType.ME, metadata={"action": "incoming"}
        )
        recovered = BoredomStimulation(timeline, clock, enabled=True)
        recovered.restore()
        assert recovered.last_stimulation_at == relief.timestamp
        assert recovered.describe_last_relief() == "探索完成 · 15 分钟前"
        await timeline.async_append(
            events.EVENT_MESSAGE, "测试新消息", ActorType.USER, metadata={"channel": "terminal"}
        )
        await recovered.refresh(0.1)
        assert recovered.last_stimulation_at == relief.timestamp
        assert recovered.describe_last_relief() == "探索完成 · 15 分钟前"

        disabled = BoredomStimulation(timeline, clock, enabled=False)
        disabled.restore()
        await disabled.refresh(0.5)
        await disabled.relieve(EffectiveActivity.EXPLORE, 0.5, "关闭期间")
        assert disabled.last_stimulation_at is None
        assert len(timeline.query(TimelineQuery(event_type=events.EVENT_BOREDOM_RELIEVED))) == 2
    finally:
        timeline.close()
