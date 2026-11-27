"""假时钟验证习得语言的周期维护。"""

import asyncio
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import connect

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.language_maintenance import LanguageMaintenance
from aureus.memory import LanguageContent, LanguageKind, LanguageStore

START = datetime(2026, 11, 28, tzinfo=UTC)


@pytest.mark.asyncio
async def test_maintenance_waits_interval_then_runs_once_off_thread(tmp_path: Path) -> None:
    clock = ManualClock(START)
    store = LanguageStore(tmp_path / "language.sqlite", clock=clock)
    store.open()
    for number in range(2):
        store.add_entry(
            LanguageKind.EXPRESSION,
            LanguageContent(f"手工表达{number}", f"场景{number}"),
        )
    maintenance = LanguageMaintenance(store, clock, True, timedelta(hours=24), 10)

    maintenance.maybe_start(clock.now())
    assert maintenance._task is None
    clock.advance(timedelta(hours=24) - timedelta(seconds=1))
    maintenance.maybe_start(clock.now())
    assert maintenance._task is None
    clock.advance(timedelta(seconds=1))
    maintenance.maybe_start(clock.now())
    task = maintenance._task
    assert task is not None
    maintenance.maybe_start(clock.now())
    assert maintenance._task is task
    await maintenance.wait()
    assert task.done() and task.exception() is None


@pytest.mark.asyncio
async def test_disabled_maintenance_never_schedules(tmp_path: Path) -> None:
    clock = ManualClock(START)
    store = LanguageStore(tmp_path / "language.sqlite", clock=clock)
    store.open()
    maintenance = LanguageMaintenance(store, clock, False, timedelta(hours=24), 10)

    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(days=8))
    maintenance.maybe_start(clock.now())

    assert maintenance._task is None


@pytest.mark.asyncio
async def test_maintenance_applies_disable_limit_across_both_kinds(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    clock = ManualClock(START)
    store = LanguageStore(path, clock=clock)
    store.open()
    for kind in LanguageKind:
        for number in range(3):
            with closing(connect(path)) as connection, connection:
                cursor = connection.execute(
                    """INSERT INTO language_entries
                       (kind, text, detail, example, text_key, detail_key)
                       VALUES (?, ?, '', '', ?, '')""",
                    (kind, f"无释义{kind}{number}", f"{kind}{number}"),
                )
                entry_id = cursor.lastrowid
                for evidence_number in range(4):
                    source_key = f"synthetic:{kind}:{number}:{evidence_number}"
                    record_id = number * 10 + evidence_number
                    connection.execute(
                        "INSERT INTO language_observations VALUES (?, ?, ?)",
                        (source_key, record_id, f"person:{evidence_number}"),
                    )
                    connection.execute(
                        "INSERT INTO language_evidence VALUES (?, ?)",
                        (entry_id, source_key),
                    )
    maintenance = LanguageMaintenance(store, clock, True, timedelta(hours=1), 2)

    assert await maintenance.run_once() == (0, 2)
    assert (
        sum(
            not entry.is_enabled
            for entry in store.entries(LanguageKind.EXPRESSION, include_disabled=True)
        )
        == 2
    )
    assert (
        sum(
            not entry.is_enabled
            for entry in store.entries(LanguageKind.JARGON, include_disabled=True)
        )
        == 0
    )


@pytest.mark.asyncio
async def test_cancelled_task_is_consumed_by_wait(tmp_path: Path) -> None:
    clock = ManualClock(START)
    store = LanguageStore(tmp_path / "language.sqlite", clock=clock)
    store.open()
    maintenance = LanguageMaintenance(store, clock, True, timedelta(hours=1), 2)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=1))
    maintenance.maybe_start(clock.now())
    task = maintenance._task
    assert task is not None
    maintenance.cancel()
    await maintenance.wait()
    assert task.cancelled() or task.done()


@pytest.mark.asyncio
async def test_busy_deadline_defers_and_cancel_drains_only_started_transaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    store = LanguageStore(tmp_path / "language.sqlite", clock=clock)
    maintenance = LanguageMaintenance(store, clock, True, timedelta(hours=1), 2)
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    calls: list[str] = []

    def hold_transaction(kind: LanguageKind, limit: int) -> int:
        calls.append(f"merge:{kind}")
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
        return 0

    def next_transaction(kind: LanguageKind, limit: int, now: datetime) -> int:
        calls.append(f"disable:{kind}")
        return 0

    monkeypatch.setattr(store, "deduplicate", hold_transaction)
    monkeypatch.setattr(store, "disable_unused", next_transaction)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=1))
    maintenance.maybe_start(clock.now(), available=False)
    assert maintenance._task is None
    maintenance.maybe_start(clock.now())
    try:
        await asyncio.wait_for(entered.wait(), 3)
        maintenance.cancel()
        await asyncio.sleep(0)
        task = maintenance._task
        assert task is not None and not task.done()
    finally:
        release.set()
    await maintenance.wait()
    assert task.cancelled()
    assert calls == [f"merge:{LanguageKind.EXPRESSION}"]
