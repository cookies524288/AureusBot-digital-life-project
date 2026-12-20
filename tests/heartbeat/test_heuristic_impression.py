"""使用假器官和假时钟验证防抖语义印象。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast

import pytest

from aureus.body import BodyReading, EnergyTier
from aureus.body.energy import EnergyReading
from aureus.body.signals import FatigueReading, SleepReading, StressReading
from aureus.common import ManualClock, MemoryConfig
from aureus.heartbeat.heuristic_recall import HeuristicRecallPrefetch, impression_allowed
from aureus.heartbeat.main_loop import Heartbeat
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from tests.heartbeat.test_heuristic_recall import _prefetch_key, _record


@pytest.mark.asyncio
async def test_impression_prefetch_uses_fast_model_at_normal_energy_with_cache() -> None:
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    prefetch = HeuristicRecallPrefetch(clock)
    config = MemoryConfig(heuristic_impression_min_new_messages=2)
    key = _prefetch_key("synthetic")
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse("fast_model", "上次讨论了出行安排。")

    first = [_record(1, "先商量时间"), _record(2, "再安排车票")]
    result = await prefetch.impression(key, first, config, lambda: True, call)
    assert result == "上次讨论了出行安排。"
    assert calls[0].organ_id == "fast_model" and calls[0].purpose is CallPurpose.OPTIONAL
    second = [_record(3, "想起一件小事")]
    assert await prefetch.impression(key, second, config, lambda: True, call) == result
    assert len(calls) == 1
    clock.advance(timedelta(seconds=config.heuristic_impression_ttl_seconds))
    assert await prefetch.impression(key, second, config, lambda: True, call) is None
    assert len(calls) == 1
    assert (
        await prefetch.impression(
            key, [*second, _record(4, "时间改到上午")], config, lambda: True, call
        )
        == result
    )
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tier,high",
    [
        (EnergyTier.SAVING, False),
        (EnergyTier.LOW, False),
        (EnergyTier.OVERDRAFT, False),
        (EnergyTier.NORMAL, True),
        (EnergyTier.UNLIMITED, True),
    ],
)
async def test_impression_prefetch_degrades_to_keywords_at_low_energy_or_high_stress(
    tier: EnergyTier,
    high: bool,
) -> None:
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    prefetch = HeuristicRecallPrefetch(clock)
    reading = BodyReading(
        EnergyReading(tier),
        FatigueReading(True),
        StressReading(True, high=high),
        SleepReading(True),
    )

    async def call(request: OrganRequest) -> OrganResponse:
        pytest.fail(f"不得调用 {request.organ_id}")

    assert (
        await prefetch.impression(
            _prefetch_key("synthetic"),
            [_record(1, "还记得木卫二吗")],
            MemoryConfig(heuristic_impression_min_new_messages=1),
            lambda: impression_allowed(reading),
            call,
        )
        is None
    )


@pytest.mark.parametrize(
    "energy",
    [
        EnergyReading(EnergyTier.OVERDRAFT),
        EnergyReading(EnergyTier.NORMAL, used_today=50, optional_ceiling=50),
    ],
)
@pytest.mark.asyncio
async def test_consolidation_respects_overdraft_and_budget(energy: EnergyReading) -> None:
    """夜间即使有待处理整理，也先检查身体与可选额度。"""
    assert MemoryConfig().consolidation_enabled and MemoryConfig().consolidation_extract_enabled
    reading = BodyReading(
        energy, FatigueReading(True), StressReading(True), SleepReading(True, True)
    )
    heartbeat = SimpleNamespace(
        _memory_consolidator=object(),
        _reading=reading,
        _halt_status=SimpleNamespace(halted=False),
    )
    await Heartbeat._maybe_consolidate_memory(cast(Heartbeat, heartbeat))
