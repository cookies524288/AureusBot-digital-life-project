"""Round-trip fixed zones while preserving legacy choices and the host default."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from aureus.common import load_runtime_config, load_timezone
from tests.web.config_rig import ConfigRig


def test_time_zone_list_budget_boundaries_and_host_restore(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        assert rig.client.get("/api/config/timezones").status_code == 401
        rig.log_in()
        choices = rig.client.get("/api/config/timezones").raise_for_status().json()
        expected = [
            *range(-720, 841, 60),
            -570,
            -210,
            -150,
            210,
            270,
            330,
            345,
            390,
            525,
            570,
            630,
            765,
            825,
        ]
        assert choices == [
            f"UTC{'-' if value < 0 else '+'}{abs(value) // 60}:{abs(value) % 60:02d}"
            for value in sorted(expected)
        ]
        for choice, minutes in zip(choices, sorted(expected), strict=True):
            assert load_timezone(choice).utcoffset(None) == timedelta(minutes=minutes)
        current = rig.client.get("/api/config").json()["config"]["time"]
        assert current["timezone"] is None
        legacy = {"changes": {"time": {"timezone": "America/New_York"}}}
        rig.client.put("/api/config", json=legacy).raise_for_status()
        rig.client.put(
            "/api/config", json={"changes": {"time": {"day_start_hour": 5}}}
        ).raise_for_status()
        assert load_runtime_config(rig.paths).time.timezone == "America/New_York"
        payload = {"changes": {"time": {"timezone": "UTC+8:00", "day_start_hour": 4}}}
        rig.client.put("/api/config", json=payload).raise_for_status()
        saved = rig.client.get("/api/config").json()
        assert saved["config"]["time"] == payload["changes"]["time"]
        assert saved["pending_runtime"]["time.timezone"] is None
        runtime = load_runtime_config(rig.paths)
        calendar = runtime.time.build_calendar()
        first = datetime(2026, 2, 28, 20, tzinfo=UTC)
        assert calendar.month_bounds(first)[0] == first
        assert calendar.day_of(first) == date(2026, 3, 1)
        assert calendar.month_bounds(first - timedelta(seconds=1))[1] == first
        assert calendar.day_of(first - timedelta(seconds=1)) == date(2026, 2, 28)
        for invalid_name in ("Mars/Base", "UTC+08:00", "UTC+8:77"):
            invalid = {"changes": {"time": {"timezone": invalid_name}}}
            assert rig.client.put("/api/config", json=invalid).status_code == 422
            assert load_runtime_config(rig.paths).time.timezone == "UTC+8:00"
        rig.client.put(
            "/api/config", json={"changes": {"time": {"timezone": None}}}
        ).raise_for_status()
        restored = load_runtime_config(rig.paths)
        assert restored.time.timezone is None and restored.time.day_start_hour == 4
    finally:
        rig.close()
