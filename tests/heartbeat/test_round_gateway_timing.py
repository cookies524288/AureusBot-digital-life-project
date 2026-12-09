"""用真实网关和合成器官隔离测量许可、执行和记账的时间。"""

import asyncio
from types import SimpleNamespace

import pytest

from aureus.common import SafetyConfig
from aureus.heartbeat import round_timing
from aureus.heartbeat.round_trace import CURRENT_TRACE, observed_organ_call
from aureus.safety import PermissionDeniedError
from tests.safety.test_gateway import Harness, ok
from tests.safety.test_gateway import harness as harness


@pytest.mark.asyncio
async def test_gateway_wait_rejection_and_bookkeeping_are_not_execution_time(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)

    async def process() -> None:
        nonlocal now
        now += 0.375
        assert timing.calls_snapshot()[-1]["duration_ms"] == 375

    organ = harness.add_organ([ok()], during_call=process)
    gateway = harness.build(SafetyConfig(max_concurrent_organ_calls=1))
    record = harness.ledger.record_with_retry

    async def slow_record(organ_id, attempts):
        nonlocal now
        now += 4
        return await record(organ_id, attempts)

    monkeypatch.setattr(harness.ledger, "record_with_retry", slow_record)
    token = CURRENT_TRACE.set(SimpleNamespace(timing=timing))
    original_admit = gateway._admit

    def timed_admit(request):
        nonlocal now
        original_admit(request)
        now += 0.125

    monkeypatch.setattr(gateway, "_admit", timed_admit)
    try:
        async with gateway._call_permits:
            admitted = asyncio.create_task(observed_organ_call(gateway, harness.request()))
            await asyncio.sleep(0)
            now += 8
            assert timing.calls_snapshot() == []
        await admitted
        async with gateway._call_permits:
            rejected = asyncio.create_task(observed_organ_call(gateway, harness.request()))
            await asyncio.sleep(0)
            now += 10
            harness.emergency_stop.engage("合成急停")
        with pytest.raises(PermissionDeniedError):
            await rejected
    finally:
        CURRENT_TRACE.reset(token)
    assert organ.calls == 1
    assert [(item["status"], item["duration_ms"]) for item in timing.calls_snapshot()] == [
        ("completed", 375),
        ("rejected", None),
    ]
    assert timing.metadata()["gateway_wait_ms"] == 18125
    assert timing.metadata()["bookkeeping_ms"] == 4000
