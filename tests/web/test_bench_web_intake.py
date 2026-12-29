"""Short synthetic intake replay for R158 E. No HTTP traffic or platform login."""

import asyncio
import json
import os
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest

import aureus
from aureus.common import ManualClock
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    open_connection,
    remove_write_timing_observer,
)
from aureus.common.statistics import linear_percentile
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.web.session import TOUCH_WRITE_INTERVAL
from scripts import bench_web_load as bench

_SCALE = bench.Scale(20, 5, 5, 50, 10, 20261129)
_CYCLES = 30
_LIMIT_SECONDS = 30.0


def _distribution(values: list[float]) -> dict[str, int | float]:
    return {
        "count": len(values),
        "p50_ms": linear_percentile(values, 0.50),
        "p95_ms": linear_percentile(values, 0.95),
        "p99_ms": linear_percentile(values, 0.99),
        "max_ms": max(values),
    }


def _verify_reopened(database: Path, heard: list[int], unread: list[int]) -> None:
    with closing(open_connection(database, read_only=True)) as reader:
        assert reader.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not reader.execute("PRAGMA foreign_key_check").fetchall()
        assert not reader.execute("SELECT id FROM web_sessions").fetchall()
        assert [
            row[0] for row in reader.execute("SELECT message_id FROM inbox_heard ORDER BY rowid")
        ] == heard
        rows = reader.execute(
            """SELECT m.id, m.id > c.last_read_id FROM inbox_messages m
               JOIN inbox_conversations c ON m.conversation_id = c.id
               WHERE c.platform = 'qq' ORDER BY m.id"""
        ).fetchall()
        start = _SCALE.inbox_messages + 1
        assert [row[0] for row in rows] == list(range(start, start + _CYCLES * 3))
        assert [row[0] for row in rows if row[1]] == unread


def test_runtime_intake_short_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = Path(os.environ.get("AUREUS_INTAKE_REPORT", tmp_path / "intake.json"))
    assert not output.exists()
    clock = ManualClock(datetime(2026, 12, 25, tzinfo=UTC))
    monkeypatch.setattr(bench, "SystemClock", lambda: clock)
    callers: dict[str, list[float]] = defaultdict(list)
    heard: list[int] = []
    unread: list[int] = []
    ages: list[float] = []
    counts: list[int] = []
    pause, resume = Event(), Event()
    prepared = time.perf_counter()
    with bench.open_environment(tmp_path / "fixture", _SCALE, wiring="runtime") as env:
        assert env.wiring == "runtime" and env.reader_pool is not None
        database = env.paths.database_file
        queue = env.write_queue
        assert queue is not None
        token = env.sessions.create()
        persist = env.sessions._write_last_active

        def pause_before_gate(session_id: int, moment: datetime) -> None:
            pause.set()
            assert resume.wait(timeout=5)
            persist(session_id, moment)

        def observe(timing: WriteTiming) -> None:
            writes.record(timing)
            if timing.database == database and timing.queued:
                # Result-ready observer runs before the queue settles this receipt.
                count, age = queue.pending_snapshot()
                counts.append(count)
                if age is not None:
                    ages.append(age * 1000)

        @contextmanager
        def measure(operation: str) -> Iterator[None]:
            start = time.perf_counter()
            assert start < origin + _LIMIT_SECONDS, "intake admission deadline"
            yield
            callers[operation].append((time.perf_counter() - start) * 1000)

        async def touch() -> None:
            with measure("session.touch"):
                active = await env.sessions.touch(token)
            env.sessions.request_finished(time.perf_counter())
            assert active

        with (
            closing(open_connection(database, read_only=True)) as reader,
            asyncio.Runner() as runner,
        ):
            origin = time.perf_counter()
            writes = bench.WriteStats(database=database, origin=origin)
            add_write_timing_observer(observe)
            try:
                for cycle in range(_CYCLES):
                    group = str(cycle % 3)
                    ids: list[int] = []
                    message = through = None
                    for index in range(3):
                        number = str(3 * cycle + index + 1)
                        perception = Perception(
                            "qq",
                            "sender",
                            number,
                            VisibilityScope.PUBLIC,
                            TrustLevel.VERIFIED_CONTACT,
                            route=MessageRoute("receiver", "group", group, number),
                        )
                        with measure("inbox.add"):
                            message = env.inbox.add(perception)
                        assert message is not None
                        ids.append(message.id)
                        if index == 1:
                            through = env.inbox.committed_message_id()
                            assert through == message.id
                    assert message is not None and through is not None
                    conversation = message.conversation
                    with measure("inbox.read_latest_and_clear"):
                        batch = env.inbox.read_latest_and_clear(
                            conversation, limit=2, through=through
                        )
                    actual = [item.id for item in batch]
                    assert actual == ids[:2]
                    with measure("inbox.heard"):
                        runner.run(env.inbox.async_note_heard(actual))
                    heard.extend(actual)
                    assert [row.id for row in env.inbox.list_unread(conversation)] == ids[2:]
                    if cycle >= _CYCLES - 3:
                        unread.append(ids[2])
                    cursor = reader.execute(
                        """SELECT last_read_id FROM inbox_conversations
                           WHERE platform='qq' AND recipient_id=?""",
                        (group,),
                    ).fetchone()
                    assert cursor[0] == through
                    assert reader.execute("SELECT COUNT(*) FROM inbox_heard").fetchone()[0] == len(
                        heard
                    )
                    clock.advance(TOUCH_WRITE_INTERVAL + timedelta(seconds=1))
                    last = cycle == _CYCLES - 1
                    if last:
                        monkeypatch.setattr(env.sessions, "_write_last_active", pause_before_gate)
                    started = time.perf_counter()
                    runner.run(touch())
                    if last:
                        try:
                            assert pause.wait(timeout=5)
                            with measure("session.revoke"):
                                env.sessions.revoke(token)
                        finally:
                            resume.set()
                    assert env.sessions.flush_pending()
                    callers["session.revoke_drain" if last else "session.persistence"].append(
                        (time.perf_counter() - started) * 1000
                    )
                    sessions = reader.execute("SELECT last_active_at FROM web_sessions").fetchall()
                    if last:
                        assert not sessions and env.sessions.is_revoked(token)
                    else:
                        assert [datetime.fromisoformat(row[0]) for row in sessions] == [clock.now()]
            finally:
                resume.set()
                remove_write_timing_observer(observe)
            finished = time.perf_counter()
        assert queue.pending_snapshot() == (0, None)
        activity = env.sessions.activity_report()
        assert activity["failed"] == activity["pending"] == 0
        assert activity["responses"] == activity["persisted"] == _CYCLES
        evidence = writes.report()
        for operation, count in {
            "inbox.add": 90,
            "inbox.read_latest_and_clear": 30,
            "inbox.heard": 30,
            "session.touch": 30,
            "session.revoke": 1,
        }.items():
            assert evidence[operation]["count"] == evidence[operation]["committed_count"] == count
            assert evidence[operation]["failed_count"] == 0
        assert evidence["inbox.add"]["path_counts"] == {"queued": 90}
        assert ages and len(ages) == len(counts)
        report = {
            "wiring": env.wiring,
            "revision": env.revision,
            "scale": asdict(_SCALE),
            "aureus_package": str(Path(aureus.__file__).resolve()),
            "prepared_seconds": origin - prepared,
            "duration_seconds": finished - origin,
            "completed": finished - origin <= _LIMIT_SECONDS,
            "cycles": _CYCLES,
            "messages": 90,
            "heard": len(heard),
            "unread": len(unread),
            "sessions": 0,
            "writes": evidence,
            "session_activity": activity,
            "caller": {name: _distribution(values) for name, values in callers.items()},
            "queue": {
                "max_pending_at_completion": max(counts),
                "pending_at_end": 0,
                "oldest_ms_at_completion": _distribution(ages),
            },
        }
    report["shutdown_seconds"] = time.perf_counter() - finished
    _verify_reopened(database, heard, unread)
    report["reopen_integrity"] = True
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    assert report["completed"]
