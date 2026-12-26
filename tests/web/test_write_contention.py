"""Tiny deterministic diagnostics fixtures, independent of the performance schedule."""

import json
import threading
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from aureus.common import ManualClock
from aureus.common import sqlite as storage
from aureus.heartbeat.inbox_store import InboxStore
from scripts import bench_write_contention as probe


def test_phases_preserve_bound_queries_and_source(tmp_path: Path) -> None:
    """Use a small stand-in and check that no path, private row or SQL arguments escape."""
    source = tmp_path / "private.sqlite3"
    store = InboxStore(source, ManualClock(probe.FROZEN))
    assert store.add(probe._message(1000))
    before = source.read_bytes()
    report = probe._phases(source, tmp_path)
    assert source.read_bytes() == before
    serialized = json.dumps(report)
    assert (
        "probe-" not in serialized and "synthetic" not in serialized and "private" not in serialized
    )
    assert set(report["plans"]) == {
        "exclusion",
        "conversation_upsert",
        "reply_lookup",
        "insert",
        "readback",
    }
    for name, case in report["cases"].items():
        assert case["holds"]["count"] == 12
        assert case["durations"]["worker.insert.execute"]["count"] == 12
        assert ("worker.reply_lookup.execute" in case["durations"]) == (name == "reply")


def test_trace_overlap_does_not_assign_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay one batch per arm and inspect redaction, trace boundaries and cleanup."""
    monkeypatch.setattr(probe, "REPLAY_ROUNDS", 1)
    monkeypatch.setattr(probe, "DISK", probe.bench.Scale(30, 15, 24, 60, 20, 123))
    previous = list(storage._write_timing_observers)
    baseline, traced = probe._disk(tmp_path, None)["arms"]
    assert baseline["trace"] is None and traced["trace"]["intervals"]
    assert traced["trace"]["checkpoint_progress"] is None
    assert traced["trace"]["ready_time"] is None
    assert all(arm["complete"] and len(arm["latency"]) == 18 for arm in (baseline, traced))
    assert previous == storage._write_timing_observers
    serialized = json.dumps(traced)
    assert (
        "probe-" not in serialized and "synthetic" not in serialized and "sqlite3" not in serialized
    )


def test_source_and_output_require_separate_fresh_fixtures(tmp_path: Path) -> None:
    """Reject missing generation evidence before opening a database."""
    with pytest.raises(RuntimeError):
        probe._source(tmp_path)
    with pytest.raises(FileExistsError):
        probe.main(["trace", "--workdir", str(tmp_path)])
    assert not list(tmp_path.iterdir())


def test_overlap_excludes_shared_boundary_and_retains_slow_disjoint_read(tmp_path: Path) -> None:
    """A slow read can finish outside every write, even with a known overlap earlier."""
    replay = probe._Replay(MagicMock(), MagicMock(), [], 107.0)
    replay.requests.update(near=[[250, 350]], edge=[[375, 400]], slow=[[400, 1200]])
    sample = storage.WriteTiming(
        "inbox.add",
        tmp_path,
        0,
        0.125,
        "committed",
        queued=True,
        monotonic_started=107.25,
        monotonic_ended=107.375,
        caller_result="committed",
        caller_seconds=0.13,
        sample_id=100,
    )
    report = replay.result(1, [sample], 1200)
    assert report["writes_overlapping_by_endpoint"] == {"near": 1}
    assert report["writes_overlapping_request"] == 1
    assert report["requests_ms"] == replay.requests
    assert report["holds"] == probe._summary([125.0])
    assert '"writer_cpu_ms": null' in json.dumps(report)


def test_memory_workers_stop_on_failed_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise cleanup with waiting stand-ins, without any competitor load."""
    source = tmp_path / "fixture.sqlite3"
    InboxStore(source, ManualClock(probe.FROZEN))
    add = InboxStore.add
    stopped: list[str] = []
    observers = list(storage._write_timing_observers)

    def wait(name: str, barrier: threading.Barrier, stop: threading.Event) -> int:
        barrier.wait()
        assert stop.wait(5)
        stopped.append(name)
        return 0

    def broken(store: InboxStore, message: probe.Perception) -> object:
        if message == probe._message(0):
            return add(store, message)
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(probe, "_compete", wait)
    monkeypatch.setattr(InboxStore, "add", broken)
    with (
        probe._memory_queue(tmp_path / "shell.sqlite3") as queue,
        pytest.raises(RuntimeError, match="synthetic failure"),
    ):
        probe._arm(source, queue, "python_2")
    assert stopped == ["python_2", "python_2"]
    assert observers == storage._write_timing_observers


def test_warmed_connection_restores_identical_wal_fixture(tmp_path: Path) -> None:
    """Each memory arm starts from the same rows on the same physical queue connection."""
    source = tmp_path / "fixture.sqlite3"
    with closing(storage.open_connection(source)) as connection:
        storage.enable_wal(connection)
    InboxStore(source, ManualClock(probe.FROZEN))
    with probe._memory_queue(tmp_path / "shell.sqlite3") as queue:
        first = probe._warm_store(source, queue).add(probe._message(1))
        before = queue.submit("test.identity", probe.WritePriority.USER, id).result(5)
        second = probe._warm_store(source, queue).add(probe._message(1))
        after = queue.submit("test.identity", probe.WritePriority.USER, id).result(5)
    assert first is not None and first == second
    assert before == after
