"""总览的规划器界面快照随核心状态更新（D340）。"""

from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path

import pytest

from aureus.heartbeat.platform_directory import UnreadPlatform
from aureus.web import server
from aureus.web.core_bridge import CoreTimeout
from aureus.web.request_timing import RequestTimingMiddleware
from tests.heartbeat.test_judging_flow import make_rig
from tests.web.test_request_timing import FakeMonotonic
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

    async def read_snapshot(
        unread_stage: AbstractContextManager[None],
    ) -> dict[str, str | int | None]:
        return {**snapshot, "last_message_preview": "合成私聊正文"}

    try:
        rig.log_in()
        monkeypatch.setattr(rig.heartbeat, "planner_ui_snapshot", read_snapshot, raising=False)
        first = rig.client.get("/api/overview")
        assert first.status_code == 200
        assert first.json()["planner_ui_state"] == snapshot
        snapshot.update(
            mode="in_conversation",
            platform="qq",
            kind="group",
            conversation_name="合成群聊",
            unread_total=4,
        )
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        assert second.json()["stale"] is True
        assert second.json()["planner_ui_state"] == snapshot
        assert "last_message_preview" not in second.json()["planner_ui_state"]
    finally:
        rig.close()


@pytest.mark.parametrize("status", [200, 504])
def test_overview_logs_unread_stage_on_success_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    clock = FakeMonotonic(0.25)
    monkeypatch.setattr(
        server, "RequestTimingMiddleware", partial(RequestTimingMiddleware, clock=clock)
    )
    rig = Rig(tmp_path)
    core_path = tmp_path / "core"
    core_path.mkdir()
    core = make_rig([], core_path, None)

    async def unread() -> tuple[UnreadPlatform, ...]:
        clock()
        if status == 504:
            raise CoreTimeout("合成目录内容")
        return (UnreadPlatform("qq", 7, 1, 0, ("合成目录内容",)),)

    try:
        rig.log_in()
        monkeypatch.setattr(core.heartbeat._navigation.directory, "unread_overview", unread)
        monkeypatch.setattr(
            rig.heartbeat, "planner_ui_snapshot", core.heartbeat.planner_ui_snapshot, raising=False
        )
        response = rig.client.get("/api/overview")
        assert response.status_code == status
        if status == 200:
            assert response.json()["planner_ui_state"]["unread_total"] == 7
        assert f"route=/api/overview status={status}" in caplog.text
        assert "planner_unread_ms=500.0" in caplog.text
        assert "planner_ms=1000.0" in caplog.text
        assert "合成目录内容" not in caplog.text
    finally:
        core.timeline.close()
        core.ledger.close()
        rig.close()
