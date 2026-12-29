"""压测脚本的冒烟：极小规模在临时目录跑完，退出码 0 并打印表格（D207）。"""

import json
import os
import subprocess
import sys
from pathlib import Path

from scripts import bench_evidence, release_gate

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = PROJECT_ROOT / "scripts" / "bench_web_load.py"


def test_bench_web_load_smoke(tmp_path: Path) -> None:
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    report = tmp_path / "runtime.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--workdir",
            str(tmp_path / "bench"),
            "--wiring",
            "runtime",
            "--json-report",
            str(report),
            "--duration",
            "1",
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
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "请求耗时（毫秒）" in completed.stdout
    assert "写事务（毫秒）" in completed.stdout
    assert "接口" in completed.stdout and "非2xx" in completed.stdout
    assert "操作名" in completed.stdout and "最长持有" in completed.stdout
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["completed"] and payload["wiring"] == "runtime"
    assert payload["reader_pool_size"] == 8 and payload["reader_borrows"] > 0
    assert payload["pending_count"] == payload["session_activity"]["pending"] == 0
    assert payload["loop_delay"]["count"] > 0 and len(payload["endpoints"]) == 18
    assert payload["drain_seconds"] >= 0 and payload["warmup_seconds"] > 0
    assert payload["preparation_seconds"] > 0
    assert "session.create" not in payload["writes"]
    assert payload["writes"]["memory.emoji.review_catalog"]["path_counts"]["queued"] > 0
    assert payload["writes"]["inbox.add"]["priority_counts"]["1"] > 0
    assert payload["writes"]["inbox.add"]["distributions"]["caller"]["count"] > 0
    if (PROJECT_ROOT / ".git").exists():
        assert bench_evidence.validate_benchmark(
            payload,
            serial=False,
            expected_wiring="runtime",
            limit=release_gate.BACKEND_WRITE_HELD_MS,
        ) == ("runtime", payload["revision"])


def test_bench_web_load_serial_smoke(tmp_path: Path) -> None:
    """串行列表模式只打印请求表，并写出可被发布门禁读取的 JSON。"""
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    report = tmp_path / "serial.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--workdir",
            str(tmp_path / "bench"),
            "--serial",
            "--serial-requests",
            "2",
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
            "--json-report",
            str(report),
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "请求耗时（毫秒）" in completed.stdout
    assert "写事务（毫秒）" not in completed.stdout
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["serial"] is True
    assert payload["completed"] and payload["duration_seconds"] > 0
    assert payload["wiring"] == "standalone" and payload["reader_pool_size"] == 0
    assert payload["enabled_writers"] == []
    assert payload["requests_per_endpoint"] == 2
    assert payload["endpoints"]
    assert all(item["count"] == 2 for item in payload["endpoints"].values())
