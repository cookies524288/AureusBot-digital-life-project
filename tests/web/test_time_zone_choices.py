"""Round-trip named zones through the host list, configuration and calendar."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from aureus.common import load_runtime_config
from tests.web.config_rig import ConfigRig


def test_time_zone_list_budget_boundaries_and_host_restore(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        assert rig.client.get("/api/config/timezones").status_code == 401
        rig.log_in()
        choices = rig.client.get("/api/config/timezones").raise_for_status().json()
        assert "Asia/Shanghai" in choices and "America/New_York" in choices
        current = rig.client.get("/api/config").json()["config"]["time"]
        assert current["timezone"] is None
        payload = {"changes": {"time": {"timezone": "Asia/Shanghai", "day_start_hour": 4}}}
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
        invalid = {"changes": {"time": {"timezone": "Mars/Base"}}}
        assert rig.client.put("/api/config", json=invalid).status_code == 422
        assert load_runtime_config(rig.paths).time.timezone == "Asia/Shanghai"
        rig.client.put(
            "/api/config", json={"changes": {"time": {"timezone": None}}}
        ).raise_for_status()
        restored = load_runtime_config(rig.paths)
        assert restored.time.timezone is None and restored.time.day_start_hour == 4
    finally:
        rig.close()
