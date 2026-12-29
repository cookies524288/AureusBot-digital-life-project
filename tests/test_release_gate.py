"""3.146 发布门禁的阈值、退出码和报告合同（合成数据）。"""

import json
import subprocess
import sys
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from aureus.host.app import create_host_app
from aureus.host.supervisor import WorkerHealth
from scripts import bench_web_load, release_gate
from scripts.release_gate import BackendRun, BrowserRun
from tests.host.test_health import FakeSupervisor
from tests.test_check_soak import _labelled_window


@pytest.mark.parametrize(
    ("values", "fraction", "expected"),
    [([], 0.95, 0.0), ([12.0], 0.95, 12.0), ([30.0, 10.0, 20.0], 0.95, 29.0)],
)
def test_scripts_share_linear_percentile(
    values: list[float], fraction: float, expected: float
) -> None:
    assert bench_web_load.linear_percentile(values, fraction) == pytest.approx(expected)
    assert release_gate.linear_percentile(values, fraction) == pytest.approx(expected)


def test_release_gate_can_start_as_script(tmp_path: Path) -> None:
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", str(release_gate.SCRIPT_PATH), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "--strict" in completed.stdout


def _candidate_package() -> str:
    return str(release_gate.PROJECT_ROOT / "aureus" / "__init__.py")


def _scale() -> dict[str, int]:
    return {
        "expressions": 20,
        "jargons": 5,
        "emojis": 5,
        "inbox_messages": 50,
        "vectors": 10,
        "seed": 20261129,
    }


def _backend_report(
    *,
    p95_ms: float = 10.0,
    non_2xx: int = 0,
    max_held_ms: float = 10.0,
    no_writers: bool = False,
    writes: bool = True,
) -> dict[str, Any]:
    return {
        "aureus_package": _candidate_package(),
        "scale": _scale(),
        "duration_seconds": 1.0,
        "no_writers": no_writers,
        "endpoints": {
            "inbox_messages": {
                "count": 20,
                "p50_ms": 5.0,
                "p95_ms": p95_ms,
                "max_ms": p95_ms + 5.0,
                "non_2xx": non_2xx,
            },
            "expression_list_24": {
                "count": 20,
                "p50_ms": 5.0,
                "p95_ms": p95_ms,
                "max_ms": p95_ms + 5.0,
                "non_2xx": non_2xx,
            },
        },
        "writes": (
            {
                "bench.seed_language": {
                    "count": 2,
                    "failed_count": 0,
                    "max_wait_ms": 1.0,
                    "max_held_ms": max_held_ms,
                    "max_held_sample": {"result": "committed"},
                }
            }
            if writes
            else {}
        ),
        "totals": {"requests": 40, "non_2xx": 2 * non_2xx},
    }


def _browser_report(
    *,
    refresh_ms: float = 500.0,
    tab_ms: list[float] | None = None,
    click_ms: list[float] | None = None,
) -> dict[str, Any]:
    return {
        "status": "ok",
        "error": None,
        "aureus_package": _candidate_package(),
        "runs": 1,
        "refresh_ms": [refresh_ms],
        "tab_ms": tab_ms or [80.0, 120.0, 160.0],
        "click_ms": click_ms or [40.0, 60.0, 80.0],
        "bundle": {"index_sha256": "synthetic", "asset_count": 1},
    }


def _serial_report(*, p95_ms: float = 10.0, non_2xx: int = 0) -> dict[str, Any]:
    return {
        "serial": True,
        "aureus_package": _candidate_package(),
        "scale": _scale(),
        "requests_per_endpoint": 100,
        "endpoints": {
            "expression_list_24": {
                "count": 100,
                "p50_ms": p95_ms / 2,
                "p95_ms": p95_ms,
                "max_ms": p95_ms + 5.0,
                "non_2xx": non_2xx,
            }
        },
        "writes": {},
        "totals": {"requests": 100, "non_2xx": non_2xx},
    }


def _clean_commit() -> dict[str, object]:
    return {"hash": "synthetic-commit", "branch": "synthetic", "dirty": False, "changed_files": 0}


def _install_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release_gate, "_git_info", _clean_commit)
    monkeypatch.setattr(
        release_gate,
        "_run_migration",
        lambda workdir: {
            "status": "passed",
            "aureus_package": _candidate_package(),
            "from_version": None,
            "to_version": "0002_background_jobs_read_models",
            "fresh": True,
            "backup_created": True,
            "error": None,
        },
    )


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    backend: dict[str, Any] | None = None,
    browser: dict[str, Any] | None = None,
    serial: dict[str, Any] | None = None,
    browser_error: str | None = None,
    backend_error: str | None = None,
    serial_error: str | None = None,
) -> dict[str, int]:
    calls = {"backend": 0, "browser": 0, "serial": 0}

    def fake_backend(
        workdir: Path,
        *,
        mode: str,
        index: int,
        duration: float,
        scale: tuple[int, int, int, int, int, int] | None,
    ) -> BackendRun:
        del workdir, duration, scale
        calls["backend"] += 1
        if backend_error is not None:
            return BackendRun(mode, index, ["fake-bench"], None, backend_error, "", "")
        payload = (
            backend if backend is not None else _backend_report(no_writers=mode == "no_writers")
        )
        payload = {**payload, "no_writers": mode == "no_writers"}
        return BackendRun(mode, index, ["fake-bench"], payload, None, "", "")

    def fake_serial(
        workdir: Path,
        *,
        index: int,
        scale: tuple[int, int, int, int, int, int] | None,
    ) -> BackendRun:
        del workdir, scale
        calls["serial"] += 1
        if serial_error is not None:
            return BackendRun("serial", index, ["fake-serial"], None, serial_error, "", "")
        payload = serial if serial is not None else _serial_report()
        return BackendRun("serial", index, ["fake-serial"], payload, None, "", "")

    def fake_browser(workdir: Path, runs: int) -> BrowserRun:
        del workdir, runs
        calls["browser"] += 1
        if browser_error is not None:
            return BrowserRun(["fake-browser"], None, browser_error, 1, "", "")
        payload = browser if browser is not None else _browser_report()
        return BrowserRun(["fake-browser"], payload, None, 0, "", "")

    _install_candidate(monkeypatch)
    monkeypatch.setattr(release_gate, "_run_bench_mode", fake_backend)
    monkeypatch.setattr(release_gate, "_run_bench_serial", fake_serial)
    monkeypatch.setattr(release_gate, "_run_browser", fake_browser)
    return calls


@pytest.mark.parametrize(
    ("target", "field", "conflicting", "exit_code", "gate"),
    [
        ("default", "failed_count", "1", 0, "backend.default.run1"),
        ("serial", "p95_ms", "151", 0, "backend.serial.run1"),
        ("browser", "refresh_ms", "[1001]", 0, "browser.run"),
        ("browser", "click_ms", "NaN", 0, "browser.run"),
        ("browser", "tab_ms", "[400]", 7, "browser.run"),
        ("browser", "", "", 7, "browser.run"),
        ("default", "", "", 7, "backend.default.run1"),
    ],
)
def test_report_files_cannot_hide_a_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    field: str,
    conflicting: str,
    exit_code: int,
    gate: str,
) -> None:
    def run(
        command: list[str], *, env: dict[str, str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if "--json-report" in command:
            path = Path(command[command.index("--json-report") + 1])
            mode = "no_writers" if "--no-writers" in command else "default"
            if "--serial" in command:
                mode = "serial"
            payload = (
                _serial_report()
                if mode == "serial"
                else _backend_report(no_writers=mode == "no_writers")
            )
        else:
            path = Path(env["AUREUS_RELEASE_BROWSER_REPORT"])
            mode = "browser"
            payload = _browser_report()
        raw = json.dumps(payload)
        if mode == target and field:
            key = f'"{field}":'
            assert key in raw
            raw = raw.replace(key, f"{key} {conflicting}, {key}", 1)
        path.write_text(raw, encoding="utf-8")
        return subprocess.CompletedProcess(command, exit_code if mode == target else 0, "", "")

    _install_candidate(monkeypatch)
    monkeypatch.setattr(release_gate.subprocess, "run", run)
    assert release_gate.main(["--strict", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert [item["gate"] for item in report["failures"]] == [gate]
    detail = report["failures"][0]["detail"]
    if exit_code:
        assert "退出码 7" in detail
    if field:
        assert "JSON" in detail


@pytest.mark.parametrize("result", ["error", "gate_timeout"])
def test_zero_failure_count_cannot_hide_a_failed_peak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: str
) -> None:
    backend = _backend_report()
    backend["writes"]["bench.seed_language"]["max_held_sample"] = {"result": result}
    _install_fakes(monkeypatch, backend=backend)
    assert release_gate.main(["--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert [item["gate"] for item in report["failures"]] == [
        f"backend.{mode}.bench.seed_language.failed_count" for mode in ("default", "no_writers")
    ]


def test_backend_thresholds_pass() -> None:
    assert (
        release_gate._evaluate_backend(
            _backend_report(p95_ms=500.0, max_held_ms=250.0), mode="default"
        )
        == []
    )


def test_labelled_backend_checks_writers_and_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release_gate, "_git_output", lambda *_: "a" * 40)
    evaluate = partial(release_gate._evaluate_backend, mode="default", expected_wiring="runtime")
    assert evaluate(_labelled_window(1)) == []
    assert evaluate(_backend_report())[0]["gate"] == "backend.default.evidence"
    assert evaluate(_labelled_window(1, "standalone"))[0]["gate"] == "backend.default.evidence"
    report = _labelled_window(1)
    del report["writes"]["memory.expression_index_commit"]
    assert evaluate(report)[0]["gate"] == "backend.default.evidence"
    assert [item["gate"] for item in evaluate(_labelled_window(1, failed="error"))] == [
        "backend.default.inbox.add.failed_count"
    ]
    assert [item["gate"] for item in evaluate(_labelled_window(1, over=True))] == [
        "backend.default.inbox.add.max_held"
    ]
    monkeypatch.setattr(release_gate, "_git_output", lambda *_: "f" * 40)
    assert evaluate(_labelled_window(1))[0]["gate"] == "backend.default.evidence"


def test_serial_comparison_requires_all_lists_and_exact_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(release_gate, "_git_output", lambda *_: "a" * 40)
    evaluate = partial(release_gate._evaluate_serial, expected_wiring="runtime")
    report = _labelled_window(1)
    for key in ("window", "expected_windows", "window_seconds"):
        del report[key]
    endpoints = {
        name: {**stats, "count": 100}
        for name, stats in report["endpoints"].items()
        if release_gate._is_list_endpoint(name)
    }
    report.update(
        serial=True,
        requests_per_endpoint=100,
        no_writers=True,
        enabled_writers=[],
        reader_borrows=0,
        endpoints=endpoints,
        totals={"requests": 1200, "non_2xx": 0},
        writes={},
    )
    report["session_activity"].update(triggered=0, responses=0, persisted=0)
    assert evaluate(report) == []
    assert evaluate({**report, "duration_seconds": 121})[0]["gate"] == "backend.serial.evidence"
    assert evaluate({**report, "completed": False})[0]["gate"] == "backend.serial.evidence"
    for endpoint in endpoints.values():
        endpoint["count"] = 2
    report.update(requests_per_endpoint=2, totals={"requests": 24, "non_2xx": 0})
    assert release_gate._evaluate_serial(report) == []
    assert evaluate(report)[0]["gate"] == "backend.serial.evidence"
    del endpoints["expression_list_24"]
    report["totals"]["requests"] = 22
    assert release_gate._evaluate_serial(report)[0]["gate"] == "backend.serial.evidence"


@pytest.mark.parametrize(
    ("report", "gate"),
    [
        (_backend_report(p95_ms=500.1), "backend.default.inbox_messages.p95"),
        (_backend_report(non_2xx=1), "backend.default.non_2xx"),
        (
            _backend_report(max_held_ms=250.1),
            "backend.default.bench.seed_language.max_held",
        ),
        (_backend_report(writes=False), "backend.default.writes"),
    ],
)
def test_backend_failures_are_explicit(report: dict[str, Any], gate: str) -> None:
    failures = release_gate._evaluate_backend(report, mode="default")
    assert [item["gate"] for item in failures] == [gate]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("count", None),
        ("count", 0),
        ("count", True),
        ("count", 1.5),
        ("failed_count", None),
        ("failed_count", False),
        ("failed_count", "0"),
        ("failed_count", 0.0),
        ("failed_count", -1),
        ("failed_count", 1),
        ("failed_count", 3),
        ("max_held_ms", None),
        ("max_held_ms", -1),
        ("max_held_ms", True),
        ("max_held_ms", float("nan")),
        ("max_held_ms", float("inf")),
        ("max_held_ms", "invalid"),
        ("max_held_ms", "10"),
        ("max_wait_ms", None),
        ("max_wait_ms", -1),
        ("max_wait_ms", True),
        ("max_wait_ms", float("nan")),
        ("max_wait_ms", float("inf")),
        ("max_wait_ms", "invalid"),
    ],
)
def test_invalid_write_samples_fail(field: str, value: object) -> None:
    report = _backend_report()
    stats = report["writes"]["bench.seed_language"]
    if value is None:
        del stats[field]
    else:
        stats[field] = value
    failures = release_gate._evaluate_backend(report, mode="default")
    assert field in failures[0]["detail"]
    assert [item["gate"] for item in failures] == [
        f"backend.default.bench.seed_language.{field.removesuffix('_ms')}"
    ]


def test_backend_summary_ignores_invalid_write_durations() -> None:
    report = _backend_report()
    report["writes"]["bench.seed_language"]["max_held_ms"] = "invalid"
    summary = release_gate._backend_summary([BackendRun("default", 1, [], report, None, "", "")])
    assert summary["max_write_held_ms"] is None
    assert summary["max_write_operation"] is None
    report["writes"]["valid"] = {"count": 1, "max_held_ms": 0, "max_wait_ms": 0}
    summary = release_gate._backend_summary([BackendRun("default", 1, [], report, None, "", "")])
    assert summary["max_write_held_ms"] == 0
    assert summary["max_write_operation"] == "valid"


@pytest.mark.parametrize("serial", [False, True])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("count", 0),
        ("count", True),
        ("count", 1.5),
        ("p95_ms", None),
        ("p95_ms", -1),
        ("p95_ms", True),
        ("p95_ms", float("nan")),
        ("p95_ms", float("inf")),
        ("p95_ms", "10"),
        ("non_2xx", None),
        ("non_2xx", False),
        ("non_2xx", -1),
        ("non_2xx", 101),
    ],
)
def test_invalid_endpoint_samples_fail_even_for_lists(
    serial: bool, field: str, value: object
) -> None:
    report = _serial_report() if serial else _backend_report()
    stats = report["endpoints"]["expression_list_24"]
    if value is None:
        del stats[field]
    else:
        stats[field] = value
    failures = (
        release_gate._evaluate_serial(report)
        if serial
        else release_gate._evaluate_backend(report, mode="default")
    )
    assert any(
        "expression_list_24" in item["gate"] and field in item["detail"] for item in failures
    )


@pytest.mark.parametrize("serial", [False, True])
@pytest.mark.parametrize(
    "totals",
    [
        None,
        {"requests": 0, "non_2xx": 0},
        {"requests": 41, "non_2xx": 0},
        {"requests": 40, "non_2xx": False},
        {"requests": 100, "non_2xx": -1},
    ],
)
def test_invalid_or_inconsistent_totals_fail(serial: bool, totals: object) -> None:
    report = _serial_report() if serial else _backend_report()
    report["totals"] = totals
    failures = (
        release_gate._evaluate_serial(report)
        if serial
        else release_gate._evaluate_backend(report, mode="default")
    )
    assert any(item["gate"].endswith(".totals") for item in failures)


def test_serial_cannot_hide_failed_requests_in_totals() -> None:
    report = _serial_report(non_2xx=1)
    report["totals"]["non_2xx"] = 0
    assert [item["gate"] for item in release_gate._evaluate_serial(report)] == [
        "backend.serial.totals"
    ]


def test_concurrent_list_p95_is_covered_by_serial_gate() -> None:
    report = _backend_report(p95_ms=10.0)
    report["endpoints"]["expression_list_24"]["p95_ms"] = 900.0
    assert release_gate._evaluate_backend(report, mode="default") == []


def test_strict_uses_serial_list_p95() -> None:
    assert release_gate._evaluate_serial(_serial_report(p95_ms=150.0)) == []
    failures = release_gate._evaluate_serial(_serial_report(p95_ms=150.1))
    assert [item["gate"] for item in failures] == ["backend.serial.expression_list_24.p95"]
    assert release_gate._evaluate_serial(_serial_report(non_2xx=1)) == [
        {
            "gate": "backend.serial.non_2xx",
            "detail": "共 1 个非 2xx 响应。",
        }
    ]


def test_browser_thresholds_pass_and_fail() -> None:
    assert release_gate._evaluate_browser(_browser_report()) == []
    failures = release_gate._evaluate_browser(
        _browser_report(refresh_ms=1000.1, tab_ms=[100.0, 400.0], click_ms=[100.0, 350.0])
    )
    assert {item["gate"] for item in failures} == {
        "browser.refresh",
        "browser.tab.p95",
        "browser.click.p95",
    }


def test_browser_missing_samples_fails() -> None:
    failures = release_gate._evaluate_browser(
        {
            "status": "ok",
            "aureus_package": _candidate_package(),
            "refresh_ms": [],
            "tab_ms": [],
            "click_ms": [],
        }
    )
    assert [item["gate"] for item in failures] == ["browser.samples"]


def test_non_candidate_package_is_rejected() -> None:
    other = str(release_gate.PROJECT_ROOT.parent / "elsewhere" / "aureus" / "__init__.py")
    backend = _backend_report()
    backend["aureus_package"] = other
    assert [item["gate"] for item in release_gate._evaluate_backend(backend, mode="default")] == [
        "backend.default.candidate"
    ]
    serial = _serial_report()
    serial["aureus_package"] = other
    assert [item["gate"] for item in release_gate._evaluate_serial(serial)] == [
        "backend.serial.candidate"
    ]
    browser = _browser_report()
    browser["aureus_package"] = other
    assert [item["gate"] for item in release_gate._evaluate_browser(browser)] == [
        "browser.candidate"
    ]
    migration: dict[str, object] = {
        "status": "passed",
        "aureus_package": other,
        "to_version": "0002",
    }
    assert [item["gate"] for item in release_gate._evaluate_migration(migration)] == [
        "process.migration.candidate"
    ]


def test_candidate_package_must_match_exact_absolute_init_file() -> None:
    nested = str(
        release_gate.PROJECT_ROOT
        / ".release-gate"
        / "candidate-54ccc3bc"
        / "aureus"
        / "__init__.py"
    )
    other_file = str(release_gate.PROJECT_ROOT / "scripts" / "release_gate.py")
    relative = "aureus/__init__.py"
    invalid = "invalid\0path"
    reports = (
        (
            _backend_report(),
            lambda report: release_gate._evaluate_backend(report, mode="default"),
            "backend.default.candidate",
        ),
        (_serial_report(), release_gate._evaluate_serial, "backend.serial.candidate"),
        (_browser_report(), release_gate._evaluate_browser, "browser.candidate"),
        (
            {"status": "passed", "aureus_package": None, "to_version": "0002"},
            release_gate._evaluate_migration,
            "process.migration.candidate",
        ),
    )

    for value in (nested, other_file, relative, invalid):
        for template, evaluate, expected_gate in reports:
            report = dict(template)
            report["aureus_package"] = value
            assert [item["gate"] for item in evaluate(report)] == [expected_gate]


def test_migration_and_health_failures() -> None:
    assert release_gate._evaluate_migration({"status": "failed", "error": "合成失败"})
    assert release_gate._evaluate_health(
        {"status": "failed", "state": "starting"},
        strict=False,
        expected_schema="0002",
    )
    assert release_gate._evaluate_health(
        {
            "status": "passed",
            "state": "ready",
            "schema_version": "0001",
            "restarts": 1,
        },
        strict=False,
        expected_schema="0002",
    )
    assert release_gate._evaluate_health(
        {
            "status": "passed",
            "state": "ready",
            "schema_version": "0002",
            "restarts": 1,
        },
        strict=True,
        expected_schema="0002",
    )


def _host_health(restarts: int = 0, *, scheduler: str = "ready") -> httpx.Response:
    health = WorkerHealth(
        "ready",
        schema_version="0002_background_jobs_read_models",
        scheduler=scheduler,
        restarts=restarts,
    )
    with TestClient(create_host_app(FakeSupervisor(health))) as client:
        response = client.get("/api/health")
    return httpx.Response(response.status_code, content=response.content)


def _run_with_health(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    response: httpx.Response | httpx.HTTPError,
    *,
    strict: bool = True,
) -> dict[str, Any]:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/health"
        if isinstance(response, httpx.HTTPError):
            raise response
        return response

    _install_fakes(monkeypatch)
    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=transport))
    url = "https://candidate.invalid/api/health?token=private-url"
    flags = ["--strict", f"--health-url={url}"] if strict else ["--health-url", url]
    code = release_gate.main(["--workdir", str(tmp_path), *flags])
    raw = (tmp_path / "release-gate.json").read_text(encoding="utf-8")
    report = json.loads(raw)
    assert code == int(not report["passed"])
    assert "private-upstream" not in raw
    assert "private-url" not in raw
    return report


@pytest.mark.parametrize(
    ("strict", "restarts", "passes"), [(True, 0, True), (True, 2, False), (False, 2, True)]
)
def test_gate_accepts_host_contract_and_enforces_restart_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strict: bool, restarts: int, passes: bool
) -> None:
    report = _run_with_health(tmp_path, monkeypatch, _host_health(restarts), strict=strict)
    assert report["passed"] is passes
    worker = report["process"]["worker"]
    assert worker["restarts"] == restarts
    assert worker["status"] == ("passed" if passes else "failed")
    assert worker["schema_version"] == report["process"]["migration"]["to_version"]
    assert [item["gate"] for item in report["failures"]] == (
        [] if passes else ["process.worker.restarts"]
    )


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("restarts", [0, 2])
def test_gate_accepts_explicitly_disabled_scheduler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strict: bool, restarts: int
) -> None:
    response = _host_health(restarts, scheduler="disabled")
    assert response.status_code == 200
    report = _run_with_health(tmp_path, monkeypatch, response, strict=strict)
    assert report["process"]["worker"]["scheduler"] == "disabled"
    assert report["process"]["worker"]["restarts"] == restarts
    assert report["passed"] is (not strict or restarts == 0)
    assert [item["gate"] for item in report["failures"]] == (
        [] if report["passed"] else ["process.worker.restarts"]
    )


@pytest.mark.parametrize(
    ("field", "value", "gate"),
    [
        ("role", "worker", "health"),
        ("state", None, "health"),
        ("status", "starting", "health"),
        ("worker", None, "health"),
        ("worker", ["private-upstream"], "health"),
        ("scheduler", None, "health"),
        ("scheduler", "unknown", "health"),
        ("scheduler", "starting", "health"),
        ("scheduler", "missing", "health"),
        ("scheduler", "stopped", "health"),
        ("scheduler", "failed", "health"),
        ("scheduler", ["disabled"], "health"),
        ("error", None, "health"),
        ("error", "private-upstream", "health"),
        ("schema_version", None, "schema"),
        ("schema_version", "private-upstream", "schema"),
        ("restarts", None, "restarts"),
        ("restarts", False, "restarts"),
        ("restarts", -1, "restarts"),
        ("restarts", 0.0, "restarts"),
        ("restarts", "0", "restarts"),
    ],
)
def test_non_strict_gate_also_requires_valid_worker_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: object, gate: str
) -> None:
    payload = _host_health().json()
    if value is None:
        del payload[field]
    else:
        payload[field] = value
    report = _run_with_health(
        tmp_path, monkeypatch, httpx.Response(200, json=payload), strict=False
    )
    assert report["passed"] is False
    assert report["process"]["worker"]["status"] == "failed"
    assert [item["gate"] for item in report["failures"]] == [f"process.worker.{gate}"]


def test_http_failure_overrides_ready_host_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = httpx.Response(503, content=_host_health().content)
    report = _run_with_health(tmp_path, monkeypatch, response)
    assert report["process"]["worker"]["http_status"] == 503
    assert [item["gate"] for item in report["failures"]] == ["process.worker.health"]


@pytest.mark.parametrize("prefix", [b'"restarts":2,', b'"invalid":NaN,'])
def test_ambiguous_health_json_cannot_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: bytes
) -> None:
    body = _host_health().content
    response = httpx.Response(200, content=b"{" + prefix + body[1:])
    report = _run_with_health(tmp_path, monkeypatch, response)
    assert [item["gate"] for item in report["failures"]] == ["process.worker.health"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json=[]),
        httpx.Response(200, text="private-upstream"),
        httpx.ConnectError("private-upstream"),
    ],
)
def test_health_probe_failure_is_reported_without_upstream_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response: httpx.Response | httpx.HTTPError
) -> None:
    report = _run_with_health(tmp_path, monkeypatch, response)
    assert report["passed"] is False
    assert [item["gate"] for item in report["failures"]] == ["process.worker.health"]


def test_main_no_browser_passes_backend_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fakes(monkeypatch)
    assert release_gate.main(["--no-browser", "--workdir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert calls == {"backend": 2, "browser": 0, "serial": 0}
    assert report["passed"] is True
    assert report["browser"]["status"] == "not-run"
    assert report["process"]["worker"]["status"] == "not-verified"
    assert any("--health-url" in item for item in report["unverified"])
    assert any("--no-browser" in item for item in report["unverified"])


def test_main_no_browser_strict_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fakes(monkeypatch)
    assert release_gate.main(["--no-browser", "--strict", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert [item["gate"] for item in report["failures"]] == ["browser.strict"]


def test_strict_rejects_unknown_git_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fakes(monkeypatch)
    monkeypatch.setattr(
        release_gate, "_git_info", lambda: {**_clean_commit(), "dirty": None, "changed_files": None}
    )
    assert release_gate.main(["--strict", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert [item["gate"] for item in report["failures"]] == ["commit.status"]


def test_main_missing_backend_report_fails_and_writes_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fakes(monkeypatch, backend_error="压测报告缺失")
    assert release_gate.main(["--no-browser", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["failures"][0]["gate"] == "backend.default.run1"


def test_invalid_samples_still_produce_failure_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = _backend_report()
    backend["totals"]["non_2xx"] = "invalid"
    for stats in backend["endpoints"].values():
        stats["p95_ms"] = None
    _install_fakes(monkeypatch, backend=backend)
    assert release_gate.main(["--no-browser", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["backend"]["summary"]["p95_max_ms"] is None
    assert any(item["gate"] == "backend.default.totals" for item in report["failures"])


@pytest.mark.parametrize("missing", [True, False])
def test_invalid_write_samples_still_produce_failure_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: bool,
) -> None:
    backend = _backend_report()
    stats = backend["writes"]["bench.seed_language"]
    if missing:
        del stats["max_held_ms"]
    else:
        stats["max_held_ms"] = "invalid"
    stats["max_wait_ms"] = "invalid"
    _install_fakes(monkeypatch, backend=backend)
    assert release_gate.main(["--no-browser", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["backend"]["summary"]["max_write_held_ms"] is None
    assert "写事务最长持有 无有效样本" in capsys.readouterr().out
    assert {item["gate"] for item in report["failures"]} >= {
        "backend.default.bench.seed_language.max_held",
        "backend.no_writers.bench.seed_language.max_held",
        "backend.default.bench.seed_language.max_wait",
        "backend.no_writers.bench.seed_language.max_wait",
    }


def test_main_p95_failure_exits_nonzero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fakes(
        monkeypatch,
        backend=_backend_report(p95_ms=900.0, no_writers=True),
    )
    assert release_gate.main(["--no-browser", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert any(item["gate"].endswith(".p95") for item in report["failures"])


def test_main_strict_exit_code_differs_from_normal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fakes(
        monkeypatch,
        backend=_backend_report(p95_ms=200.0, no_writers=True),
        serial=_serial_report(p95_ms=200.0),
    )
    assert release_gate.main(["--no-browser", "--workdir", str(tmp_path)]) == 0
    assert (
        release_gate.main(["--no-browser", "--strict", "--workdir", str(tmp_path / "strict")]) == 1
    )


def test_main_serial_p95_failure_exits_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fakes(monkeypatch, serial=_serial_report(p95_ms=200.0))
    assert release_gate.main(["--strict", "--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert [item["gate"] for item in report["failures"]] == [
        "backend.serial.expression_list_24.p95"
    ]


def test_main_missing_browser_report_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fakes(monkeypatch, browser_error="浏览器基线报告缺失")
    assert release_gate.main(["--workdir", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert [item["gate"] for item in report["failures"]] == ["browser.run"]
    assert report["browser"]["status"] == "blocked"


def test_main_browser_pass_marks_final_build_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fakes(monkeypatch)
    assert release_gate.main(["--workdir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "release-gate.json").read_text(encoding="utf-8"))
    assert report["browser"]["status"] == "passed"
    assert report["data"]["backend"]["runner"] == "scripts/bench_web_load.py"
    assert "test_console_browser.py" in report["data"]["browser"]["fixture"]
    assert any("3.138 最终唯一构建" in item for item in report["unverified"])
