"""耐久分窗报告复核：只合成报告，不启动压测。"""

import json
from pathlib import Path
from typing import Any

import pytest

from aureus.common.sqlite import WritePhases, WriteTiming
from scripts import bench_web_load as bench
from scripts import check_soak, release_gate

_SCALE = bench.Scale(20, 5, 5, 50, 10, 0)
_OPTIONS = ["--duration", "120", "--window-seconds", "60"]


def _row(window: int) -> dict[str, Any]:
    requests = bench.RequestStats()
    for delay in [100] * 100 if window == 1 else [0] * 98 + [200, 300]:
        requests.add("feed", delay, 200)
    requests.add("other", 0, 204)
    writes = bench.WriteStats()
    database = Path("synthetic.db")
    writes.record(WriteTiming("save", database, 1, 0, "committed"))
    if window == 2:
        writes.record(
            WriteTiming(
                "save",
                database,
                0.125,
                0.375,
                "committed",
                queue_waited_seconds=0.25,
                phases=WritePhases(body_seconds=0.125, transaction_exit_seconds=0.25),
                queued=True,
            )
        )
    held = release_gate.BACKEND_WRITE_HELD_MS / 1000
    writes.record(WriteTiming("review", database, 0, held * window, "committed"))
    row = bench.report_payload(
        requests, writes, scale=_SCALE, duration=59.5 + window - 1, no_writers=False
    )
    row.update(
        window=window,
        expected_windows=2,
        window_seconds=60,
        ok=True,
        missing_endpoints=[],
        active_tasks=1,
        database_bytes=4096,
        python_heap_bytes=1024,
    )
    return row


def _line(row: dict[str, Any]) -> str:
    return json.dumps(row) + "\n"


def _run(path: Path, *options: str) -> int:
    return check_soak.main([str(path), *_OPTIONS, *options])


def _at_limit() -> tuple[dict[str, Any], dict[str, Any]]:
    first, second = _row(1), _row(1)
    second.update(window=2, duration_seconds=60.5)
    return first, second


def test_complete_report_summarizes_per_window_peaks_and_distinct_slow_windows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "sample.jsonl"
    first, second = _row(1), _row(2)
    second["endpoints"] = dict(reversed(second["endpoints"].items()))
    content = _line(first) + _line(second)
    report.write_text(content, encoding="utf-8")
    assert _run(report) == 0
    assert report.read_text(encoding="utf-8") == content
    output = capsys.readouterr()
    result = json.loads(output.out)
    assert not output.err and first["aureus_package"] not in json.dumps(result, ensure_ascii=False)
    assert result["sampling_complete"] is True and "发布" in result["note"]
    assert result["windows"] == 2 and result["duration_seconds"] == 120
    assert result["requests"] == 202
    assert result["endpoints"]["feed"] == {
        "p95_ms": 100,
        "p95_window": 1,
        "p99_ms": second["endpoints"]["feed"]["p99_ms"],
        "p99_window": 2,
        "max_ms": second["endpoints"]["feed"]["max_ms"],
        "max_window": 2,
    }
    assert result["endpoints"]["other"]["p95_ms"] == 0
    assert result["endpoints"]["other"]["max_ms"] == 0
    assert result["endpoints"]["other"]["max_window"] == 1
    assert result["over_limit_windows"] == 1
    assert result["writes"]["review"]["over_limit_windows"] == 1
    saved = result["writes"]["save"]
    assert saved["count"] == 3 and saved["max_held_window"] == 2
    assert saved["max_held_ms"] == 375 and saved["over_limit_windows"] == 1
    peak = saved["max_held_sample"]
    assert peak == second["writes"]["save"]["max_held_sample"]
    assert peak["gate_wait_ms"] == 125 and peak["queue_wait_ms"] == 250
    assert peak["phases_ms"]["connection"] is None
    assert peak["phases_ms"]["transaction_exit"] == 250


def test_strict_rejects_slow_windows_without_losing_complete_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "slow.jsonl"
    first, second = _row(1), _row(2)
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(report) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["sampling_complete"] is True
    assert result["write_performance_passed"] is False
    assert result["write_failures_complete"] is True
    assert result["failed_write_windows"] == 0
    assert result["over_limit_windows"] == 1
    assert _run(report, "--strict") == 1
    assert json.loads(capsys.readouterr().out) == result


def test_strict_accepts_exact_limit_and_preserves_independent_measurements(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = _at_limit()
    first.update(
        active_tasks=4, python_heap_bytes=2048, resident_bytes=35000, wal_bytes=0, shm_bytes=32768
    )
    second.update(database_bytes=8192, resident_bytes=40000, wal_bytes=8256, shm_bytes=0)
    first_save, second_save = first["writes"]["save"], second["writes"]["save"]
    first_save.update(max_queue_wait_ms=400, count=2)
    second_save.update(max_queue_wait_ms=0, max_wait_ms=1500)
    first_save["max_held_sample"]["writer_cpu_ms"] = 0
    second_save["max_held_sample"]["writer_cpu_ms"] = None
    report = tmp_path / "exact.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(report, "--strict") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["write_performance_passed"] is True
    assert result["over_limit_windows"] == 0
    resources = result["resources"]
    assert resources["active_tasks"] == {
        "first": 4,
        "first_window": 1,
        "last": 1,
        "last_window": 2,
        "max": 4,
        "max_window": 1,
        "samples": 2,
    }
    assert resources["python_heap_bytes"]["last"] == 1024
    assert resources["database_bytes"]["max"] == 8192
    assert resources["resident_bytes"]["max_window"] == 2
    assert resources["wal_bytes"] == {
        "first": 0,
        "first_window": 1,
        "last": 8256,
        "last_window": 2,
        "max": 8256,
        "max_window": 2,
        "samples": 2,
    }
    assert resources["shm_bytes"]["first"] == resources["shm_bytes"]["max"] == 32768
    assert resources["shm_bytes"]["last"] == 0 and resources["shm_bytes"]["max_window"] == 1
    saved = result["writes"]["save"]
    assert saved["max_wait_ms"] == 1500 and saved["max_wait_window"] == 2
    assert saved["max_queue_wait_ms"] == 400 and saved["max_queue_wait_window"] == 1
    assert saved["max_held_window"] == 1 and saved["max_held_sample"]["writer_cpu_ms"] == 0
    assert saved["failed_count"] == saved["failed_windows"] == 0


@pytest.mark.parametrize("failure", ["error", "gate_timeout"])
def test_strict_detects_nonpeak_failures_and_counts_each_failed_window_once(
    tmp_path: Path, failure: str, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = _at_limit()
    first["writes"]["save"]["max_held_sample"]["result"] = failure
    first["writes"]["save"]["failed_count"] = 1
    first["writes"]["review"].update(count=4, failed_count=2)
    second["writes"]["review"].update(count=2, failed_count=1)
    report = tmp_path / "partial.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(report, "--strict") == 1
    result = json.loads(capsys.readouterr().out)
    assert result["write_performance_passed"] is False
    assert result["over_limit_windows"] == 0
    assert result["failed_write_windows"] == 2
    review = result["writes"]["review"]
    assert review["failed_count"] == 3 and review["failed_windows"] == 2
    assert review["first_failure_window"] == 1
    assert review["max_held_sample"]["result"] == "committed"
    assert result["writes"]["save"]["failed_count"] == 1


@pytest.mark.parametrize("failure", [False, True])
def test_partial_legacy_evidence_never_approves_strict_performance(
    tmp_path: Path, failure: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = _at_limit()
    first["resident_bytes"] = None
    legacy = second["writes"]["review"]
    del legacy["failed_count"]
    del legacy["max_queue_wait_ms"]
    if failure:
        legacy["max_held_sample"]["result"] = "error"
    else:
        del legacy["max_held_sample"]
    report = tmp_path / "legacy.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(report) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["write_failures_complete"] is False
    assert result["write_performance_passed"] is (False if failure else None)
    assert result["failed_write_windows"] == int(failure)
    assert result["writes"]["review"]["failed_count"] is None
    assert "resident_bytes" not in result["resources"]
    assert "wal_bytes" not in result["resources"] and "shm_bytes" not in result["resources"]
    assert _run(report, "--strict") == 1
    assert json.loads(capsys.readouterr().out) == result


def test_legacy_peak_never_borrows_another_sample(tmp_path: Path) -> None:
    first, second = _row(1), _row(2)
    del second["writes"]["save"]["max_held_sample"]
    del second["writes"]["review"]
    report = tmp_path / "old.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    result = check_soak.check_report(report, duration=120, window_seconds=60)
    writes = result["writes"]
    assert isinstance(writes, dict)
    assert writes["save"]["max_held_window"] == 2 and writes["save"]["max_held_sample"] is None
    assert writes["review"]["count"] == 1 and writes["review"]["over_limit_windows"] == 0


def test_request_max_peak_keeps_first_window_on_tie(tmp_path: Path) -> None:
    first, second = _row(1), _row(2)
    first["endpoints"]["feed"]["max_ms"] = second["endpoints"]["feed"]["max_ms"]
    report = tmp_path / "tied.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")

    result = check_soak.check_report(report, duration=120, window_seconds=60)

    endpoints = result["endpoints"]
    assert isinstance(endpoints, dict)
    assert endpoints["feed"]["max_ms"] == second["endpoints"]["feed"]["max_ms"]
    assert endpoints["feed"]["max_window"] == 1


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("window", 1),
        ("window", 3),
        ("window", 2.0),
        ("expected_windows", 3),
        ("window_seconds", 30),
        ("duration_seconds", 0),
        ("duration_seconds", True),
        ("duration_seconds", float("inf")),
        ("ok", 1),
        ("ok", False),
        ("missing_endpoints", ["feed"]),
        ("aureus_package", "C:/copy/aureus/__init__.py"),
        ("aureus_package", None),
        ("scale.seed", 1),
        ("scale.seed", False),
        ("scale.expressions", 20.0),
        ("no_writers", True),
        ("no_writers", 0),
        ("endpoints", {}),
        ("endpoints.other.count", True),
        ("endpoints.other.non_2xx", 1),
        ("endpoints.other.p50_ms", -1),
        ("endpoints.other.p95_ms", False),
        ("endpoints.feed.p99_ms", 301),
        ("endpoints.feed.max_ms", float("nan")),
        ("totals.requests", 100),
        ("totals.requests", 101.0),
        ("totals.non_2xx", False),
        ("writes", {}),
        ("writes.save.count", 0),
        ("writes.review.count", True),
        ("writes.review.max_wait_ms", -1),
        ("writes.review.failed_count", False),
        ("writes.review.failed_count", -1),
        ("writes.review.failed_count", 2),
        ("writes.review.failed_count", 1),
        ("writes.save.max_queue_wait_ms", 249),
        ("writes.save.max_queue_wait_ms", True),
        ("writes.save.max_queue_wait_ms", None),
        ("writes.save.max_held_sample.writer_cpu_ms", -1),
        ("writes.save.max_held_sample.writer_cpu_ms", False),
        ("writes.save.max_held_sample.writer_cpu_ms", "0"),
        ("writes.save.max_held_ms", "0"),
        ("writes.save.max_held_sample", None),
        ("writes.save.max_held_sample.result", "error"),
        ("writes.save.max_held_sample.queued", 1),
        ("writes.save.max_held_sample.timing_scope", "gate_acquired_to_release"),
        ("writes.save.max_held_sample.gate_wait_ms", 1001),
        ("writes.save.max_held_sample.queue_wait_ms", False),
        ("writes.save.max_held_sample.phases_ms.body", -1),
        ("writes.save.max_held_sample.phases_ms.begin", False),
        ("active_tasks", True),
        ("database_bytes", 0),
        ("wal_bytes", True),
        ("wal_bytes", -1),
        ("wal_bytes", None),
        ("shm_bytes", False),
        ("shm_bytes", -1),
        ("shm_bytes", None),
        ("shm_bytes", 0.0),
        ("python_heap_bytes", -1),
        ("resident_bytes", False),
        ("resident_bytes", 0),
        ("resident_bytes", 1.5),
    ],
)
def test_invalid_window_rejected_without_printing_source_or_partial_summary(
    tmp_path: Path, field: str, invalid: object, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = _row(1), _row(2)
    target = second
    *parents, key = field.split(".")
    for name in parents:
        target = target[name]
    target[key] = invalid
    report = tmp_path / "invalid.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(report) == 1
    output = capsys.readouterr()
    assert not output.out and "第 2 行" in output.err
    assert first["aureus_package"] not in output.err and "C:/copy" not in output.err


@pytest.mark.parametrize("change", ["missing", "renamed", "short"])
def test_incomplete_sampling_rejected(tmp_path: Path, change: str) -> None:
    first, second = _row(1), _row(2)
    if change == "missing":
        del second["missing_endpoints"]
    elif change == "renamed":
        second["endpoints"]["renamed"] = second["endpoints"].pop("other")
    else:
        second["duration_seconds"] = 60.49
    report = tmp_path / "invalid.jsonl"
    report.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(report) == 1


@pytest.mark.parametrize(
    "tail",
    [b"", b"\n", b"[]\n", b"{\n", b"\xff\n", _line(_row(2)).rstrip().encode(), b"{}\n{}\n"],
)
def test_missing_or_damaged_lines_fail(tmp_path: Path, tail: bytes) -> None:
    report = tmp_path / "truncated.jsonl"
    report.write_bytes(_line(_row(1)).encode() + tail)
    assert _run(report) == 1
    assert _run(report, "--strict") == 1


def test_report_must_have_exactly_the_expected_lines(tmp_path: Path) -> None:
    report = tmp_path / "windows.jsonl"
    assert _run(report) == 1
    report.write_text("", encoding="utf-8")
    assert _run(report) == 1
    report.write_text(_line(_row(1)) + _line(_row(2)) + _line(_row(3)), encoding="utf-8")
    assert _run(report) == 1


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--duration", "1"],
        ["--window-seconds", "1"],
        ["--duration", "0", "--window-seconds", "1"],
        ["--duration", "1", "--window-seconds", "0"],
        ["--duration", "3", "--window-seconds", "2"],
    ],
)
def test_invalid_cli_usage_rejected(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as failure:
        check_soak.main(["synthetic.jsonl", *arguments])
    assert failure.value.code == 2
