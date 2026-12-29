"""验证后台索引只重试可安全重跑的模型失败。"""

import asyncio
import sqlite3
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn

import pytest

from aureus.common import ManualClock
from aureus.heartbeat import background_tasks
from aureus.heartbeat.background_tasks import IndexKind, IndexLifecycle, IndexSupervisor
from aureus.organs import OrganCallError
from aureus.safety import LedgerUnavailableError, PermissionDeniedError

pytestmark = pytest.mark.asyncio


async def test_index_lifecycle_runs_once_until_cooldown_expires_or_resets() -> None:
    clock = ManualClock(datetime(2026, 12, 12, tzinfo=UTC))
    lifecycle = IndexLifecycle(clock, asyncio.Event())
    runs = 0
    probes = 0

    def probe() -> Coroutine[Any, Any, None]:
        nonlocal probes
        probes += 1
        return build()

    async def build() -> None:
        nonlocal runs
        runs += 1
        lifecycle.defer(10)

    lifecycle.start(probe)
    lifecycle.start(probe)
    first = lifecycle.current
    assert first is not None
    await first
    assert runs == 1
    clock.advance(timedelta(seconds=9))
    lifecycle.start(probe)
    assert probes == 1
    clock.advance(timedelta(seconds=1))
    lifecycle.start(probe)
    second = lifecycle.current
    assert second is not None
    await second
    lifecycle.reset_cooldown()
    lifecycle.start(probe)
    third = lifecycle.current
    assert third is not None
    await third
    assert probes == runs == 3


async def test_index_shutdown_timeout_keeps_unfinished_cleanup_observable() -> None:
    lifecycle = IndexLifecycle(ManualClock(datetime(2026, 12, 12, tzinfo=UTC)), asyncio.Event())
    started = asyncio.Event()
    release = asyncio.Event()

    async def build() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            await release.wait()

    lifecycle.start(build)
    await asyncio.wait_for(started.wait(), timeout=1)
    with pytest.raises(TimeoutError, match="停机限时"):
        await lifecycle.close(timeout=0)
    assert lifecycle.current is not None
    release.set()
    await lifecycle.close(timeout=1)
    assert lifecycle.current is None


async def test_index_failure_blocks_restart_until_collected_once() -> None:
    wake = asyncio.Event()
    lifecycle = IndexLifecycle(ManualClock(datetime(2026, 12, 12, tzinfo=UTC)), wake)
    error = sqlite3.OperationalError("索引失败")

    async def build() -> NoReturn:
        raise error

    lifecycle.start(build)
    await asyncio.wait_for(wake.wait(), timeout=1)
    lifecycle.start(build)
    with pytest.raises(sqlite3.OperationalError) as failure:
        lifecycle.collect_error()
    assert failure.value is error
    await lifecycle.close(timeout=1)
    assert lifecycle.current is None


async def test_index_shutdown_observes_failure_during_cancellation() -> None:
    lifecycle = IndexLifecycle(ManualClock(datetime(2026, 12, 12, tzinfo=UTC)), asyncio.Event())
    started = asyncio.Event()
    error = sqlite3.OperationalError("清理失败")

    async def build() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError as cancelled:
            await asyncio.sleep(0)
            raise error from cancelled

    lifecycle.start(build)
    await asyncio.wait_for(started.wait(), timeout=1)
    lifecycle.cancel()
    await asyncio.sleep(0)
    with pytest.raises(sqlite3.OperationalError) as failure:
        await lifecycle.close(timeout=1)
    assert failure.value is error
    assert lifecycle.current is None


@pytest.mark.parametrize(
    "kind", ["expression", "emoji_cache", "emoji_images", "images", "knowledge"]
)
async def test_index_restarts_three_times_then_raises_the_original_failure(
    kind: IndexKind, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    delays: list[float] = []
    errors = [OrganCallError("embedding", [f"模型失败 {attempt}"]) for attempt in range(4)]
    raised: list[OrganCallError] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)

    async def build() -> NoReturn:
        error = errors[len(raised)]
        raised.append(error)
        raise error

    monkeypatch.setattr(background_tasks, "sleep", sleep)
    with pytest.raises(OrganCallError) as failure:
        await IndexSupervisor().run_batch(kind, build)

    assert failure.value is errors[-1]
    assert raised == errors
    assert delays == [1, 5, 30]
    assert [record.exc_info[1] for record in caplog.records if record.exc_info] == errors
    assert all(kind in record.message for record in caplog.records)


async def test_index_restart_counts_are_independent_and_success_does_not_reset_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delays: list[float] = []
    failing = True

    async def sleep(delay: float) -> None:
        delays.append(delay)

    async def build() -> tuple[bool, bool]:
        nonlocal failing
        failing = not failing
        if not failing:
            raise OrganCallError("embedding", ["模型暂时失败"])
        return True, True

    monkeypatch.setattr(background_tasks, "sleep", sleep)
    supervisor = IndexSupervisor()
    assert await supervisor.run_batch("expression", build) == (True, True)
    assert await supervisor.run_batch("images", build) == (True, True)
    assert await supervisor.run_batch("expression", build) == (True, True)

    assert delays == [1, 1, 5]


@pytest.mark.parametrize(
    "error",
    [
        PermissionDeniedError("embedding", "权限拒绝"),
        LedgerUnavailableError("embedding", "账本不可写"),
        sqlite3.OperationalError("库写入失败"),
        ValueError("状态错误"),
        OrganCallError("embedding", ["服务商冷却"], skipped_by_circuit=True),
        asyncio.CancelledError(),
    ],
)
async def test_index_does_not_retry_state_errors_circuit_skips_or_cancellation(
    error: BaseException, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    async def sleep(_delay: float) -> NoReturn:
        pytest.fail("不应为这类异常安排重试")

    async def build() -> NoReturn:
        nonlocal calls
        calls += 1
        raise error

    monkeypatch.setattr(background_tasks, "sleep", sleep)
    with pytest.raises(type(error)) as failure:
        await IndexSupervisor().run_batch("images", build)
    assert failure.value is error
    assert calls == 1
