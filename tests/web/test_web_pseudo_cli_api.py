"""观察页伪 CLI 快照只读接口。"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot
from aureus.heartbeat.pseudo_cli_context import RequestOrigin
from tests.web.test_timeline_api import Rig


@pytest.mark.parametrize(
    "path", ["/api/monitor/pseudo-cli", "/api/monitor/pseudo-cli?include_memory=false"]
)
def test_pseudo_cli_requires_login_and_returns_idle_snapshot(tmp_path: Path, path: str) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get(path).status_code == 401
        rig.log_in()
        response = rig.client.get(path)
        assert response.status_code == 200
        assert response.json()["mode"] == "idle"
        assert response.json()["layers"] == ["待机"]
        assert "等待新来信" in response.json()["full_screen_text"]
        assert response.json()["model_context_text"] == ""
        assert response.json()["working_memory"] == rig.heartbeat.pseudo_memory
    finally:
        rig.close()


def test_pseudo_cli_returns_model_screen_and_focus_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path)
    try:
        rig.log_in()
        rig.heartbeat.pseudo_snapshot = PseudoCliSnapshot(
            mode="in_conversation",
            updated_at=datetime(2026, 12, 8, tzinfo=UTC),
            title_bar="【当前界面】测试群",
            body_text="一条消息",
            status_bar="第 1 页",
            tools_by_category={
                "communicate": [{"name": "reply", "description": "回复会话"}],
                "navigation": [{"name": "scroll_page", "description": "翻页"}],
                "memory": [],
                "lobby": [],
            },
            full_screen_text="【当前界面】测试群\n一条消息\n第 1 页",
            active_scope="测试群",
            page_index=0,
            has_older=True,
            has_newer=False,
            pending_newer_count=0,
            model_context_text="完整 Planner 上下文\n状态与视野",
            layers=("大厅", "QQ", "测试群"),
            request=RequestOrigin("earlier", datetime(2026, 12, 7, tzinfo=UTC), "failed", None),
        )
        rig.heartbeat.pseudo_memory = {
            "summary": "记住了约定",
            "items": [
                {
                    "record_id": 17,
                    "source_kind": "inbox",
                    "scope": "测试群",
                    "source": "focus",
                    "why": "約定",
                    "content": "周五见面",
                }
            ],
            "activities": [
                {
                    "timestamp": datetime(2026, 12, 8, tzinfo=UTC).isoformat(),
                    "kind": "navigation",
                    "summary": "进入测试群",
                }
            ],
            "monologues": ["先读最新一页。"],
        }

        response = rig.client.get("/api/monitor/pseudo-cli")

        assert response.status_code == 200
        payload = response.json()
        assert payload["full_screen_text"] == rig.heartbeat.pseudo_snapshot.full_screen_text
        assert payload["model_context_text"] == rig.heartbeat.pseudo_snapshot.model_context_text
        assert payload["layers"] == ["大厅", "QQ", "测试群"]
        assert payload["request_source"] == "earlier"
        assert payload["request_started_at"].startswith("2026-12-07")
        assert payload["updated_at"].startswith("2026-12-08")
        assert payload["request_status"] == "failed"
        assert payload["tools_by_category"]["窗口与翻页"] == [
            {"name": "scroll_page", "brief": "翻页"}
        ]
        assert payload["working_memory"]["items"][0]["source_kind"] == "inbox"
        assert payload["working_memory"]["items"][0]["content"] == "周五见面"
        assert payload["working_memory"]["monologues"] == ["先读最新一页。"]

        async def fail_live_read() -> dict[str, object]:
            raise AssertionError("The monitor must not rebuild live working memory.")

        monkeypatch.setattr(rig.heartbeat, "pseudo_cli_memory_snapshot", fail_live_read)
        fast = rig.client.get("/api/monitor/pseudo-cli?include_memory=false")
        assert fast.status_code == 200
        assert fast.json() == {
            **payload,
            "working_memory": {"summary": "", "items": [], "activities": [], "monologues": []},
        }
    finally:
        rig.close()
