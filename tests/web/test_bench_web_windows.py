"""合成压测分窗验收（D382）。"""

import json
import sqlite3
from contextlib import closing
from io import StringIO
from pathlib import Path

import pytest

from aureus.common.sqlite import WritePhases, WriteTiming
from scripts import bench_web_load as bench

SCALE = bench.Scale(20, 5, 5, 50, 10, 123)


def test_window_report_persists_independent_samples(tmp_path: Path) -> None:
    report = tmp_path / "report.jsonl"
    workdir = tmp_path / "bench"
    args = [
        "--workdir",
        str(workdir),
        "--duration",
        "6",
        "--window-seconds",
        "3",
        "--jsonl-report",
        str(report),
        "--expressions",
        "20",
        "--jargons",
        "5",
        "--emojis",
        "5",
        "--inbox",
        "50",
        "--vectors",
        "10",
    ]
    assert bench.main(args) == 0
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert [row["window"] for row in rows] == [1, 2]
    for row in rows:
        assert row["ok"] and row["expected_windows"] == 2
        assert row["active_tasks"] and row["database_bytes"] and row["python_heap_bytes"]
        assert row["writes"] and row["totals"]["non_2xx"] == 0
        assert all(item["count"] and item["p99_ms"] >= 0 for item in row["endpoints"].values())
    with closing(sqlite3.connect(bench.AureusPaths(workdir).database_file)) as database:
        keys = database.execute(
            "SELECT message_id FROM inbox_messages WHERE message_id LIKE 'bench-background-%'"
        ).fetchall()
        assert len(keys) > 1
        numbers = sorted(int(key.rsplit("-", 1)[1]) for (key,) in keys)
        assert numbers == list(range(1, len(keys) + 1))
    with pytest.raises(FileExistsError):
        bench.main(args)


@pytest.mark.asyncio
async def test_window_keeps_only_peak_hold_sample_for_each_operation(tmp_path: Path) -> None:
    with bench.open_environment(tmp_path, SCALE) as environment:
        endpoint = bench._endpoints(environment, [(1, "fake")])[0]
        stats = bench.RequestStats()
        writes = bench.WriteStats()
        stream = StringIO()
        report = bench.WindowReport(stream, 1, SCALE, 2)
        database = tmp_path / "private-database.db"
        writes.record(WriteTiming("add", database, 9, 1, "committed"))
        writes.record(
            WriteTiming("add", database, 2, 15, "error", phases=WritePhases(1, 2, 3, 4, 5))
        )
        writes.record(WriteTiming("add", database, 3, 4, "committed", 8, queued=True))
        writes.record(WriteTiming("other", database, 5, 0, "gate_timeout", 7, queued=True))
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, writes, 1, False)
        assert not writes.max_held_sample
        writes.record(
            WriteTiming("add", database, 0, 3, "committed", 0, WritePhases(5, 4, 2, 1, 6), True)
        )
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, writes, 1, False)
    assert database.name not in stream.getvalue()
    first, second = [json.loads(line)["writes"] for line in stream.getvalue().splitlines()]
    assert first["add"] == {
        "count": 3,
        "max_wait_ms": 9000,
        "max_held_ms": 15000,
        "max_held_sample": {
            "result": "error",
            "queued": False,
            "timing_scope": "gate_acquired_to_release",
            "gate_wait_ms": 2000,
            "queue_wait_ms": 0,
            "phases_ms": {
                "connection": 1000,
                "begin": 2000,
                "body": 3000,
                "transaction_exit": 4000,
                "close": 5000,
            },
        },
    }
    timeout = first["other"]["max_held_sample"]
    assert timeout["queued"] and timeout["result"] == "gate_timeout"
    assert timeout["queue_wait_ms"] == 7000 and timeout["gate_wait_ms"] == 5000
    assert timeout["phases_ms"] is None
    assert list(second) == ["add"]
    assert second["add"]["count"] == 1 and second["add"]["max_held_ms"] == 3000
    peak = second["add"]["max_held_sample"]
    assert peak["queued"] and peak["timing_scope"] == "begin_to_transaction_exit"
    assert peak["queue_wait_ms"] == peak["gate_wait_ms"] == 0
    assert peak["result"] == "committed" and peak["phases_ms"]["transaction_exit"] == 1000


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, 500])
async def test_window_rejects_missing_or_failed_sample(tmp_path: Path, failure: int | None) -> None:
    with bench.open_environment(tmp_path, SCALE) as environment:
        endpoint = bench._endpoints(environment, [(1, "fake")])[0]
        stats = bench.RequestStats()
        writes = bench.WriteStats()
        stream = StringIO()
        report = bench.WindowReport(stream, 1, SCALE, 2)
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, writes, 1, True)
        assert not stats.durations
        if failure:
            stats.add(endpoint.name, 11, failure)
        with pytest.raises(RuntimeError, match="第 2 窗"):
            report.write(environment, [endpoint], stats, writes, 1, True)
        assert not json.loads(stream.getvalue().splitlines()[-1])["ok"]
