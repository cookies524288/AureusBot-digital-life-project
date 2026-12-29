"""生命节律快照在总览契约内，短期核心缓存不缓存实时读数。"""

from datetime import timedelta
from pathlib import Path

from tests.web.test_timeline_api import Rig


def test_vital_signs_are_structured_and_live_under_overview_cache(tmp_path: Path) -> None:
    rig = Rig(tmp_path, overview_snapshot_cache_enabled=True)
    try:
        rig.log_in()
        first = rig.client.get("/api/overview")
        assert first.status_code == 200
        assert first.json()["vital_signs"] is None
        rig.heartbeat.vital_signs_value = {
            "daily_quota": 100,
            "optional_ceiling": 85,
            "month_remaining": 210,
            "global_boredom": None,
            "global_boredom_high": False,
            "last_boredom_relief": None,
            "flow_level": 0.72,
            "flow_high": True,
            "expression_pace": 0.82,
        }
        rig.clock.advance(timedelta(seconds=1))
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        body = second.json()
        assert body["stale"] is True
        assert body["vital_signs"] == {
            **rig.heartbeat.vital_signs_value,
            "global_boredom": None,
            "global_boredom_high": False,
            "last_boredom_relief": None,
        }
    finally:
        rig.close()
