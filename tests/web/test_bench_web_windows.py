"""合成压测分窗验收（D382）。"""

import json
import sqlite3
from contextlib import closing
from io import StringIO
from pathlib import Path

import pytest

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
