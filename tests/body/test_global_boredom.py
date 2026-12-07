"""全局无聊值使用时间线里的真实刺激，失败和草稿不造成清零。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.body.signals import compute_global_boredom
from aureus.common import BodyConfig, ManualClock
from aureus.heartbeat import events
from aureus.heartbeat.boredom_stimulation import BoredomStimulation
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery

START = datetime(2026, 12, 7, 12, tzinfo=UTC)


def test_boredom_increases_faster_when_active_and_disabled_ablation() -> None:
    config = BodyConfig()
    clock = ManualClock(START)
    initial = compute_global_boredom(clock.now(), None, START, 1.0, config)
    assert initial.level == 0 and initial.last_stimulation_at is None
    clock.advance(timedelta(hours=3))
    active = compute_global_boredom(clock.now(), None, START, 1.0, config)
    night = compute_global_boredom(clock.now(), None, START, 0.25, config)
    assert 0 < night.level < active.level < 1 and active.high and not night.high
    clock.advance(timedelta(hours=1))
    later = compute_global_boredom(clock.now(), None, START, 1.0, config)
    assert later.level > active.level and later.idle_minutes == 240
    off = compute_global_boredom(clock.now(), None, START, 1.0, BodyConfig(boredom_enabled=False))
    assert not off.enabled and off.level == 0.0 and not off.high


@pytest.mark.asyncio
async def test_recovery_and_runtime_refresh_use_completed_events(tmp_path: Path) -> None:
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock := ManualClock(START))
    timeline.open()
    try:
        incoming = await timeline.async_append(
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
        assert state.last_stimulation_at == incoming.timestamp
        before = compute_global_boredom(clock.now(), state.last_stimulation_at, START, 1.0, config)
        assert before.high

        await timeline.async_append(
            events.EVENT_EXPLORATION_RESULT,
            "已浏览但无新发现",
            ActorType.ME,
            metadata={"outcome": "boring"},
        )
        await state.refresh(before.level, ignored_action="explore")
        assert state.last_stimulation_at == incoming.timestamp
        await state.relieve("explore", before.level, "合成发现材料")
        assert state.last_stimulation_at == clock.now()
        assert state.describe_last_relief() == "探索完成 · 刚刚"
        after = compute_global_boredom(clock.now(), state.last_stimulation_at, START, 1.0, config)
        assert after.level == 0.0
        [relief] = timeline.query(TimelineQuery(event_type=events.EVENT_BOREDOM_RELIEVED))
        assert relief.metadata["previous_level"] == before.level
        assert relief.metadata["summary"] == "合成发现材料"

        clock.advance(timedelta(minutes=15))
        recovered = BoredomStimulation(timeline, clock, enabled=True)
        recovered.restore()
        assert recovered.last_stimulation_at == relief.timestamp
        assert recovered.describe_last_relief() == "探索完成 · 15 分钟前"
        await timeline.async_append(
            events.EVENT_MESSAGE, "测试新消息", ActorType.USER, metadata={"channel": "terminal"}
        )
        await recovered.refresh(0.1)
        assert recovered.last_stimulation_at == clock.now()
        assert recovered.describe_last_relief() == "收到新消息 · 刚刚"

        disabled = BoredomStimulation(timeline, clock, enabled=False)
        disabled.restore()
        await disabled.refresh(0.5)
        await disabled.relieve("explore", 0.5, "关闭期间")
        assert disabled.last_stimulation_at is None
        assert len(timeline.query(TimelineQuery(event_type=events.EVENT_BOREDOM_RELIEVED))) == 2
    finally:
        timeline.close()
