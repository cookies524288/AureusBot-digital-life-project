"""总览的规划器界面快照随核心状态更新（D340）。"""

from pathlib import Path

import pytest

from tests.web.test_timeline_api import Rig


def test_overview_planner_view_stays_fresh_and_omits_message_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path, overview_snapshot_cache_enabled=True)
    snapshot = {
        "mode": "lobby",
        "platform": None,
        "kind": None,
        "conversation_name": None,
        "unread_total": 9,
    }

    async def read_snapshot() -> dict[str, str | int | None]:
        return {**snapshot, "last_message_preview": "合成私聊正文"}

    try:
        rig.log_in()
        monkeypatch.setattr(rig.heartbeat, "planner_ui_snapshot", read_snapshot, raising=False)
        first = rig.client.get("/api/overview")
        assert first.status_code == 200
        assert first.json()["planner_ui_state"] == snapshot
        snapshot.update(
            mode="in_conversation", platform="qq", kind="group", conversation_name="合成群聊",
            unread_total=4,
        )
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        assert second.json()["stale"] is True
        assert second.json()["planner_ui_state"] == snapshot
        assert "last_message_preview" not in second.json()["planner_ui_state"]
    finally:
        rig.close()
