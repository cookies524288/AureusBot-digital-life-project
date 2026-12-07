"""总览的后台任务读数保持实时，且只公开状态字段。"""

from datetime import timedelta
from pathlib import Path

import pytest

from tests.web.test_timeline_api import Rig


def test_overview_subagents_are_safe_and_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path, overview_snapshot_cache_enabled=True)
    try:
        rig.log_in()
        first = rig.client.get("/api/overview")
        assert first.status_code == 200
        assert "subagents" not in first.json()

        started_at = rig.clock.now()
        rig.clock.advance(timedelta(seconds=1))
        snapshot = {
            "active_count": 1,
            "recent": [
                {
                    "task_id": "sa-1",
                    "status": "running",
                    "started_at": started_at,
                    "finished_at": None,
                    "duration_ms": 1_000,
                    "tool_calls": 0,
                    "rounds": 0,
                    "task_summary": "隐藏任务描述",
                    "result_summary": "隐藏后台摘要",
                }
            ],
        }
        monkeypatch.setattr(rig.heartbeat, "subagents_snapshot", lambda: snapshot, raising=False)
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        body = second.json()
        assert body["stale"] is True
        assert body["subagents"]["active_count"] == 1
        [task] = body["subagents"]["recent"]
        assert task["task_id"] == "sa-1"
        assert task["status"] == "running"
        assert task["duration_ms"] == 1_000
        assert "task_summary" not in task and "result_summary" not in task
    finally:
        rig.close()
