"""C# 退出监管策略的表驱动测试：不运行 exe，只编译纯策略文件（D205）。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="启动器使用 Windows .NET Framework"),
    pytest.mark.cli_integration,
]


@pytest.fixture(scope="module")
def samples() -> dict[str, list[dict[str, object]]]:
    script = Path(__file__).with_name("supervisor_policy_samples.ps1")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return json.loads(result.stdout)


def test_backoff_doubles_and_stops_after_five_crashes(
    samples: dict[str, list[dict[str, object]]],
) -> None:
    rows = samples["backoff"]
    assert [(row["action"], row["delay"]) for row in rows] == [
        ("Restart", 1),
        ("Restart", 2),
        ("Restart", 4),
        ("Restart", 8),
        ("Stop", 0),
    ]
    assert rows[-1]["crashes"] == 5
    assert rows[-1]["loop"] is True


def test_backoff_is_capped_at_300_seconds(
    samples: dict[str, list[dict[str, object]]],
) -> None:
    assert [row["delay"] for row in samples["cap"]] == [
        1,
        2,
        4,
        8,
        16,
        32,
        64,
        128,
        256,
        300,
    ]
    assert all(row["action"] == "Restart" for row in samples["cap"])


def test_stable_ten_minutes_resets_backoff(
    samples: dict[str, list[dict[str, object]]],
) -> None:
    rows = samples["stable"]
    assert [(row["delay"], row["crashes"]) for row in rows] == [(1, 1), (1, 1)]


def test_requested_exit_and_restart_are_not_counted(
    samples: dict[str, list[dict[str, object]]],
) -> None:
    assert samples["requested"] == [
        {"action": "Stop", "delay": 0, "crashes": 0, "loop": False},
        {"action": "Restart", "delay": 0, "crashes": 0, "loop": False},
        {"action": "Restart", "delay": 1, "crashes": 1, "loop": False},
    ]


def test_not_ready_exit_is_not_restarted_or_counted(
    samples: dict[str, list[dict[str, object]]],
) -> None:
    assert samples["not_ready"] == [
        {"action": "Stop", "delay": 0, "crashes": 0, "loop": False},
        {"action": "Restart", "delay": 1, "crashes": 1, "loop": False},
    ]


def test_retry_clears_the_crash_loop(
    samples: dict[str, list[dict[str, object]]],
) -> None:
    rows = samples["retry"]
    assert rows[4]["loop"] is True
    assert rows[-1] == {"action": "Restart", "delay": 1, "crashes": 1, "loop": False}
