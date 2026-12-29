"""耐久分窗报告复核：只合成报告，不启动压测。"""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from aureus.common import SystemClock
from aureus.common.sqlite import WritePhases, WriteTiming
from scripts import bench_metrics, check_soak, release_gate
from scripts import bench_web_load as bench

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


def _labelled_window(
    window: int,
    wiring: str = "runtime",
    *,
    failed: str | None = None,
    over: bool = False,
    inbox_adds: int = 1,
) -> dict[str, Any]:
    row = _row(window)
    environment = Mock(spec=bench.BenchEnvironment)
    stats = bench.RequestStats()
    for endpoint in bench._endpoints(environment, [(0, "sample")]):
        stats.add(endpoint.name, 1, 200)
    writes = bench.WriteStats()
    priorities = {
        "inbox.add": 1,
        "timeline.write": 1,
        "memory.emoji.review_catalog": 0,
        "memory.language.observe_samples": 2,
    }
    operations = [
        *bench_metrics.BACKGROUND_WRITERS,
        "memory.emoji.review_catalog",
        "memory.expression_index_begin",
        "memory.expression_index_stage",
        "session.touch",
    ]
    operations.extend(["inbox.add"] * (inbox_adds - 1))
    for index, operation in enumerate(operations, 1):
        priority = priorities.get(operation) if wiring == "runtime" else None
        queued = priority is not None
        held = 0.2501 if operation == "inbox.add" and over else 0.25
        started = float(window * 10 + index)
        writes.record(
            WriteTiming(
                operation,
                Path("synthetic.db"),
                0,
                held,
                "committed",
                queued=queued,
                priority=priority,
                sample_id=window * 100 + index,
                setup_seconds=0 if queued else None,
                connection_mode="reuse" if queued else "direct",
                gate_held_seconds=held,
                caller_seconds=held,
                caller_result="committed",
                monotonic_started=started,
                monotonic_ended=started + held,
            )
        )
    if failed is not None:
        writes.record(
            WriteTiming(
                "inbox.add",
                Path("synthetic.db"),
                0,
                0,
                failed,
                sample_id=window * 100 + len(operations) + 1,
                queued=True,
                priority=1,
                setup_seconds=0,
                connection_mode="reuse",
                gate_held_seconds=0 if failed == "error" else None,
                caller_seconds=0,
                caller_result=failed,
                monotonic_started=0 if failed == "error" else None,
                monotonic_ended=0 if failed == "error" else None,
            )
        )
    row.update(bench.report_payload(stats, writes, scale=_SCALE, duration=60, no_writers=False))
    row.update(
        wiring=wiring,
        revision="a" * 40,
        completed=True,
        reader_pool_size=8 if wiring == "runtime" else 0,
        reader_borrows=5 if wiring == "runtime" else None,
        pending_count=0 if wiring == "runtime" else None,
        enabled_writers=list(bench_metrics.BACKGROUND_WRITERS),
        session_activity={
            "pending": 0,
            "persisted": 1,
            "failed": 0,
            "triggered": 1,
            "responses": 1,
            "coalesced": 0,
        },
    )
    return row


@pytest.mark.parametrize(
    "change",
    [
        "mode",
        "duplicate",
        "revision",
        "source",
        "legacy",
        "missing",
        "missing-writer",
        "pool",
        "borrow",
        "pending",
        "committed",
        "outcome",
        "path",
        "scope",
        "retained",
        "percentile",
        "max",
        "peak",
        "failures",
        "incomplete",
        "priority",
        "setup",
    ],
)
def test_mixed_wiring_and_incomplete_samples_fail_review(
    tmp_path: Path, change: str, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = _labelled_window(1), _labelled_window(2)
    operation = second["writes"]["inbox.add"]
    gate = operation["distributions"]["gate_held"]
    match change:
        case "mode":
            second = _labelled_window(2, "standalone")
        case "legacy":
            second = _row(2)
        case "duplicate":
            second = first
        case "revision":
            second["revision"] = "f" * 40
        case "source":
            first["aureus_package"] = second["aureus_package"] = "C:/copy/aureus/__init__.py"
        case "missing":
            del second["endpoints"]["inbox_conversations"]
        case "missing-writer":
            del second["writes"]["timeline.write"]
        case "pool":
            second["reader_pool_size"] = 7
        case "borrow":
            second["reader_borrows"] = False
        case "pending":
            second.update(pending_count=1, oldest_pending_ms=1)
        case "committed":
            operation["committed_count"] = False
        case "outcome":
            operation["outcome_counts"] = {"cancelled": 1}
        case "path":
            operation["path_counts"] = {"direct": 1}
        case "scope":
            operation["scope_counts"] = {"gate_acquired_to_release": 1}
        case "retained":
            gate["retained_count"] = 0
        case "percentile":
            gate["p99_ms"] = 1
        case "max":
            gate["max_sample"]["gate_held_ms"] = -1
        case "peak":
            operation["max_held_sample"]["sample_id"] = 999
        case "failures":
            operation["distributions"]["caller"]["failed_count"] = 1
        case "incomplete":
            second["completed"] = False
        case "priority":
            operation["priority_counts"] = {"0": 1}
        case "setup":
            second = _labelled_window(2, failed="setup_error")
        case _:
            pytest.fail(change)
    path = tmp_path / "invalid.jsonl"
    path.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(path, "--strict") == 1
    result = capsys.readouterr()
    assert "C:/copy" not in result.err
    assert result.err or json.loads(result.out)["write_performance_passed"] is False


@pytest.mark.parametrize(
    ("extra", "adds", "borrows", "status"),
    [
        (0, 1, 0, 1),
        (0, 1, 1, 0),
        (1, 1, 0, 0),
        (1, 1, -1, 1),
        (1, 1, False, 1),
        (1, 1, None, 1),
        (0, bench.INBOX_CONVERSATION_COUNT - 2, 0, 1),
        (0, bench.INBOX_CONVERSATION_COUNT - 1, 0, 0),
    ],
)
def test_runtime_borrow_count_depends_on_first_page_and_background_inserts(
    tmp_path: Path, extra: int, adds: int, borrows: int | None, status: int
) -> None:
    first, second = _labelled_window(1, inbox_adds=adds), _labelled_window(2)
    for row in (first, second):
        row["scale"]["inbox_messages"] = (
            bench.INBOX_CONVERSATION_COUNT * bench.MESSAGE_PAGE_LIMIT + extra
        )
    second["reader_borrows"] = borrows
    path = tmp_path / "reader.jsonl"
    path.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(path, "--strict") == status


@pytest.mark.parametrize("wiring", ["standalone", "runtime"])
def test_explicit_comparison_requires_matching_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wiring: str
) -> None:
    path = tmp_path / "trial.jsonl"
    options = ("--strict", "--expect-wiring", wiring)
    monkeypatch.setattr(release_gate, "_git_output", lambda *_: "a" * 40)
    path.write_text("".join(_line(row) for row in _at_limit()), encoding="utf-8")
    assert _run(path, *options) == 1
    first, second = _labelled_window(1, wiring), _labelled_window(2, wiring)
    path.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(path, *options) == 0
    monkeypatch.setattr(release_gate, "_git_output", lambda *_: "f" * 40)
    assert _run(path, *options) == 1


@pytest.mark.parametrize("cause", ["nonpeak", "breach", "slow-read"])
def test_labelled_strict_checks_actual_outcomes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cause: str
) -> None:
    first = _labelled_window(1)
    second = _labelled_window(
        2, failed="error" if cause == "nonpeak" else None, over=cause == "breach"
    )
    if cause == "slow-read":
        second["endpoints"]["inbox_messages"].update(p95_ms=501, p99_ms=501, max_ms=501)
    path = tmp_path / "negative.jsonl"
    path.write_text(_line(first) + _line(second), encoding="utf-8")
    assert _run(path, "--strict") == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["write_performance_passed"] is (cause == "slow-read")
    assert summary["failed_write_windows"] == int(cause == "nonpeak")
    assert summary["over_limit_windows"] == int(cause == "breach")
    assert summary["slow_non_list_endpoints"] == (
        ["inbox_messages"] if cause == "slow-read" else []
    )


def test_short_strict_controls(tmp_path: Path) -> None:
    """R158 F. Exercise the real checker process, retaining receipts on request."""
    directory = Path(os.environ.get("AUREUS_STRICT_CONTROL_DIR", tmp_path / "strict-controls"))
    directory.mkdir(parents=True, exist_ok=False)
    clock = SystemClock()
    revision = release_gate._git_output("rev-parse", "HEAD")
    first, exact = _at_limit()
    breach = _row(2)
    for name, windows, expected in (
        ("exact", [first, exact], 0),
        ("breach", [first, breach], 1),
        ("incomplete", [first], 1),
    ):
        path = (directory / f"{name}.jsonl").resolve()
        content = "".join(_line(row) for row in windows).encode("utf-8")
        path.write_bytes(content)
        command = [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "scripts.check_soak",
            str(path),
            *_OPTIONS,
            "--strict",
        ]
        started = clock.now().isoformat()
        start = time.perf_counter()
        child = subprocess.run(
            command,
            cwd=release_gate.PROJECT_ROOT,
            timeout=30,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        receipt = {
            "command": command,
            "mode": f"strict-{name}",
            "revision": revision,
            "started_at": started,
            "finished_at": clock.now().isoformat(),
            "elapsed_seconds": time.perf_counter() - start,
            "exit": child.returncode,
            "report": str(path),
            "sha256": hashlib.sha256(content).hexdigest(),
            "stdout": child.stdout,
            "stderr": child.stderr,
        }
        release_gate._write_json(directory / f"{name}-receipt.json", receipt)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt["sha256"]
        assert child.returncode == expected, receipt
        if name == "incomplete":
            assert child.stdout == "" and "只有 1 窗" in child.stderr
            continue
        result = json.loads(child.stdout)
        assert result["sampling_complete"] is True and result["windows"] == 2
        assert result["write_performance_passed"] is (name == "exact")
        assert result["over_limit_windows"] == int(name == "breach")
        assert result["writes"]["review"]["max_held_ms"] == (250 if name == "exact" else 500)
        if name == "breach":
            saved = result["writes"]["save"]
            assert saved["max_held_window"] == 2 and saved["max_held_ms"] == 375
            assert saved["max_held_sample"] == breach["writes"]["save"]["max_held_sample"]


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
