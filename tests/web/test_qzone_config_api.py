"""D300 QQ 空间控制台使用登录态、有效配置和可核对的平台回执。"""

from datetime import UTC, timedelta
from pathlib import Path

import pytest

from aureus.channels.onebot_transport import OneBotError
from aureus.common import BudgetCalendar, QQConfig, RuntimeConfig
from aureus.common.config import QzoneConfig, load_runtime_config
from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerOperations,
    PlannerToolOptions,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.qzone_operations import QzoneOperations
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, PermissionChecker
from tests.web.config_rig import ConfigRig


def test_qzone_configuration_is_authenticated_validated_and_persisted(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        changes = {
            "enabled": False,
            "post_enabled": False,
            "comment_enabled": False,
            "browse_cooldown_seconds": 1800,
            "max_browses_per_day": 0,
            "bot_work_directory": str(tmp_path / "我的工作目录"),
            "allowed_friend_account_ids": ["20000"],
        }
        assert rig.client.get("/api/qzone/status").status_code == 401
        assert rig.client.get("/api/config").status_code == 401
        assert (
            rig.client.put("/api/config", json={"changes": {"qzone": changes}}).status_code == 401
        )
        rig.log_in()
        data = rig.client.get("/api/config").json()
        assert data["config"]["qzone"] == QzoneConfig().model_dump(mode="json")
        fields = data["schema"]["$defs"]["QzoneConfig"]["properties"]
        assert fields["enabled"]["default"] is True
        assert fields["browse_enabled"]["default"] is True
        assert fields["browse_cooldown_seconds"]["default"] == 0
        assert fields["max_browses_per_day"]["default"] == -1
        assert fields["like_enabled"]["default"] is True
        assert fields["post_enabled"]["default"] is True
        assert fields["comment_enabled"]["default"] is True
        assert "删帖" in fields["post_enabled"]["x-aureus-meta"]["title"]
        assert "回复" in fields["comment_enabled"]["x-aureus-meta"]["title"]
        response = rig.client.put("/api/config", json={"changes": {"qzone": changes}})
        assert response.status_code == 200 and response.json()["restart_required"] is True
        stored = load_runtime_config(rig.paths).qzone.model_dump(mode="json")
        assert rig.client.get("/api/config").json()["config"]["qzone"] == stored
        assert changes.items() <= stored.items()
        for path in ("relative/Gallery", r"\\server\share", "bad\0path"):
            response = rig.client.put(
                "/api/config", json={"changes": {"qzone": {"bot_work_directory": path}}}
            )
            assert response.status_code == 422
            assert (
                load_runtime_config(rig.paths).qzone.bot_work_directory
                == stored["bot_work_directory"]
            )
        invalid = rig.client.put(
            "/api/config", json={"changes": {"qzone": {"allowed_friend_account_ids": ["not-qq"]}}}
        )
        assert invalid.status_code == 422
        assert load_runtime_config(rig.paths).qzone.model_dump(mode="json") == stored
        for forbidden in ({"max_browses_per_day": -2}, {"browse_cooldown_seconds": -1}):
            rejected = rig.client.put("/api/config", json={"changes": {"qzone": forbidden}})
            assert rejected.status_code == 422
        assert load_runtime_config(rig.paths).qzone.model_dump(mode="json") == stored
        assert rig.client.get("/api/qzone/status").json()["enabled"] is False
        assert rig.client.get("/api/config").json()["pending_runtime"] == {
            "qzone.bot_work_directory": ""
        }
        cleared = rig.client.put(
            "/api/config", json={"changes": {"qzone": {"bot_work_directory": ""}}}
        )
        assert cleared.status_code == 200 and not cleared.json()["restart_required"]
        assert not rig.service.restart_required
        assert load_runtime_config(rig.paths).qzone.bot_work_directory == ""
    finally:
        rig.close()


def test_qzone_status_distinguishes_enabled_and_unavailable(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path, runtime=RuntimeConfig(qzone=QzoneConfig()))
    try:
        rig.log_in()
        response = rig.client.get("/api/qzone/status")
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "available": False,
            "enabled": True,
            "connected": False,
            "post_enabled": True,
            "comment_enabled": True,
            "browse_cooldown_seconds": 0,
            "feeds": [],
            "actions": [],
        }
    finally:
        rig.close()


@pytest.mark.asyncio
async def test_qzone_status_uses_committed_receipts_and_disabled_writes_stay_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parsed = QzoneConfig(enabled=True, post_enabled=False, comment_enabled=False)
    rig = ConfigRig(tmp_path, runtime=RuntimeConfig(qzone=parsed))
    people = PeopleDirectory(rig.paths.database_file, rig.clock)
    people.open()
    calls: list[str] = []
    published = rig.clock.now().astimezone(UTC) - timedelta(hours=1)

    async def transport(action, _params):
        calls.append(action)
        if action == "get_qzone_feeds":
            return [
                {
                    "tid": "feed-1",
                    "uin": 20000,
                    "nickname": "合成好友",
                    "content": "离线动态",
                    "time": published.timestamp(),
                }
            ]
        if action == "like_qzone":
            raise OneBotError("合成拒绝")
        pytest.fail(f"未授权的公开动作 {action}")

    async def no_profile_like(_target, _times):
        pytest.fail("本场景只用 QQ 空间动作")

    stop = EmergencyStop(tmp_path / "halt.json", rig.clock)
    platform = QzonePlatform(
        rig.paths.database_file,
        parsed,
        QQConfig(account_id="10000"),
        rig.timeline,
        rig.clock,
        BudgetCalendar(),
        PermissionChecker(stop),
        people,
        QzoneOperations(
            connected=lambda: True,
            space=transport,
            profile_like=no_profile_like,
            platform_errors=(OneBotError,),
        ),
    )
    monkeypatch.setattr(rig.heartbeat, "qzone_status", platform.snapshot, raising=False)
    try:
        await platform.browse(2)
        await platform.like("feed-1", False)
        rig.log_in()
        state = rig.client.get("/api/qzone/status").json()
        assert (
            state["enabled"]
            and state["connected"]
            and not state["post_enabled"]
            and not state["comment_enabled"]
        )
        [feed] = state["feeds"]
        assert (
            feed["feed_id"] == "feed-1"
            and feed["content"] == "离线动态"
            and feed["liked_by_me"] == 0
            and feed["published_at"] == published.isoformat()
            and feed["first_seen_at"] == rig.clock.now().isoformat()
        )
        assert all(
            action["recorded_at"] == rig.clock.now().isoformat() for action in state["actions"]
        )
        assert [(action["action_kind"], action["outcome"]) for action in state["actions"]] == [
            ("like", "failed"),
            ("browse", "success"),
        ]
        assert rig.client.post("/api/qzone/status", json={}).status_code == 405
        tools = planner_tools(
            PlannerToolOptions(
                qzone_only=True,
                qzone_browse=True,
                qzone_like=True,
                qzone_post=parsed.post_enabled,
                qzone_comment=parsed.comment_enabled,
            ),
            slimming=True,
        )
        assert {tool.name for tool in tools} == {
            "stop",
            "qzone_browse_feeds",
            "qzone_like",
            "tool_search",
            "read_tool_result",
        }

        async def unapproved(_request):
            return OrganResponse(
                "planner",
                "",
                tool_calls=(
                    ToolCall("qzone_post", "forced-public-post", {"content": "未经批准的合成正文"}),
                ),
            )

        async def unexpected_tool(*_args):
            pytest.fail("未批准的公开动作不能调用业务处理器")

        actions: list[PlannerAction] = []
        await dispatch_planner_tools(
            OrganRequest("planner", "合成空间决策"),
            tools,
            unapproved,
            PlannerOperations(retrieve=unexpected_tool, platform_call=unexpected_tool),
            actions=actions,
        )
        assert [(action.action, action.status) for action in actions] == [
            ("qzone_post", "requested"),
            ("qzone_post", "rejected"),
        ]
        assert calls == ["get_qzone_feeds", "like_qzone"]
    finally:
        people.close()
        rig.close()
