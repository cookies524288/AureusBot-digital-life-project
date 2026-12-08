"""观察页伪 CLI 快照只读接口。"""

from datetime import UTC, datetime

from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot
from tests.web.test_timeline_api import Rig


def test_pseudo_cli_requires_login_and_returns_idle_snapshot(tmp_path) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get("/api/monitor/pseudo-cli").status_code == 401
        rig.log_in()
        response = rig.client.get("/api/monitor/pseudo-cli")
        assert response.status_code == 200
        assert response.json()["mode"] == "idle"
        assert "等待新来信" in response.json()["full_screen_text"]
    finally:
        rig.close()


def test_pseudo_cli_returns_model_screen_and_focus_memory(tmp_path) -> None:
    rig = Rig(tmp_path)
    try:
        rig.log_in()
        rig.heartbeat.pseudo_snapshot = PseudoCliSnapshot(
            "in_conversation",
            datetime(2026, 12, 8, tzinfo=UTC),
            "【当前界面】测试群",
            "一条消息",
            "第 1 页",
            {
                "communicate": [{"name": "reply", "description": "回复会话"}],
                "navigation": [{"name": "scroll_page", "description": "翻页"}],
                "memory": [],
                "lobby": [],
            },
            "【当前界面】测试群\n一条消息\n第 1 页",
            "测试群",
            0,
            True,
            False,
            0,
        )
        rig.heartbeat.pseudo_memory = {
            "summary": "记住了约定",
            "items": [
                {
                    "record_id": 17,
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
        assert payload["tools_by_category"]["窗口与翻页"] == [
            {"name": "scroll_page", "brief": "翻页"}
        ]
        assert payload["working_memory"]["items"][0]["content"] == "周五见面"
        assert payload["working_memory"]["monologues"] == ["先读最新一页。"]
    finally:
        rig.close()
