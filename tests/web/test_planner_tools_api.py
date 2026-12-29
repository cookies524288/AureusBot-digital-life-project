"""器官配置目录只读；实际会话规划的同源工具受启动能力限制（D103）。"""

from dataclasses import asdict
from pathlib import Path
from typing import ClassVar

import pytest

from aureus.common import HeartbeatConfig, MemoryConfig, RuntimeConfig
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.heartbeat_channels import PlannerToolMode
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools
from aureus.identity import Identity
from aureus.memory import MemoryIndex
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from tests.web.config_rig import ConfigRig


class _CustomPlannerConfig(HeartbeatConfig):
    plan_organ: ClassVar[str] = "custom-planner"


class _UnusedOrganCaller:
    async def call(self, request: OrganRequest) -> OrganResponse:
        raise AssertionError(f"不应调用器官：{request.organ_id}")


@pytest.mark.parametrize(
    ("memory_enabled", "recall_enabled", "has_memory", "inbox_enabled", "roleplay"),
    [
        (True, True, True, True, False),
        (True, False, True, False, False),
        (False, True, False, True, True),
        (True, True, False, True, False),
    ],
)
@pytest.mark.parametrize("subagent_enabled", [False, True])
@pytest.mark.parametrize("async_enabled", [False, True])
def test_planner_tool_catalog_uses_active_binding_and_runtime_capabilities(
    tmp_path: Path,
    memory_enabled: bool,
    recall_enabled: bool,
    has_memory: bool,
    inbox_enabled: bool,
    roleplay: bool,
    subagent_enabled: bool,
    async_enabled: bool,
) -> None:
    heartbeat_config = _CustomPlannerConfig(
        inbox_attention_enabled=inbox_enabled,
        roleplay_mode=roleplay,
        planner_subagent_enabled=subagent_enabled,
        planner_subagent_async_enabled=async_enabled,
    )
    memory_config = MemoryConfig(enabled=memory_enabled, recall_enabled=recall_enabled)
    rig = ConfigRig(
        tmp_path,
        runtime=RuntimeConfig(heartbeat=heartbeat_config, memory=memory_config),
        planner_tool_definitions=lambda mode: heartbeat.planner_tool_definitions(mode),
    )
    database = rig.paths.database_file
    stop = EmergencyStop(rig.paths.halt_file, rig.clock)
    memory = MemoryIndex(database, rig.timeline, rig.clock) if has_memory else None
    if memory is not None:
        memory.open()
    try:
        heartbeat = Heartbeat(
            clock=rig.clock,
            timeline=rig.timeline,
            organs=_UnusedOrganCaller(),
            identity=Identity.model_validate(
                {
                    "facts": {"name": "测试助手", "birthday": "2026-11-23"},
                    "user": {"name": "测试用户"},
                    "persona": {"immutable": "友善。"},
                }
            ),
            config=heartbeat_config,
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            memory=memory,
            memory_config=memory_config,
            inbox_store=InboxStore(database, rig.clock),
        )
        path = "/api/organs/custom-planner/planner-tools"
        assert rig.client.get(path).status_code == 401
        rig.log_in()
        assert rig.client.get("/api/models").json()["planner_organ"] == heartbeat_config.plan_organ
        assert rig.client.get("/api/organs/planner/planner-tools").status_code == 404
        assert rig.client.get("/api/organs/replyer/planner-tools").status_code == 404
        assert rig.client.get(path).json() == {
            "tools": [],
            "planner_tool_groups": [
                {"mode": mode, "tools": []}
                for mode in ("lobby", "in_conversation", "qq_group", "qq_private", "subagent")
            ],
        }
        heartbeat.update_available_organs(frozenset({heartbeat_config.plan_organ}))
        expected = planner_tools(
            PlannerToolOptions(
                recall=has_memory and memory_enabled and recall_enabled,
                inbox=inbox_enabled and not roleplay,
                stay_in_conversation=True,
                subagent=subagent_enabled,
                subagent_async=subagent_enabled and async_enabled,
            ),
            slimming=True,
        )
        catalog = rig.client.get(path).json()
        displayed = catalog["tools"]
        lobby, conversation, qq_group, qq_private, subagent = catalog["planner_tool_groups"]
        assert lobby == {"mode": "lobby", "tools": []}
        assert conversation == {"mode": "in_conversation", "tools": displayed}
        assert qq_group == {"mode": "qq_group", "tools": []}
        assert qq_private == {"mode": "qq_private", "tools": []}
        assert bool(subagent["tools"]) == subagent_enabled
        assert displayed == [asdict(tool.definition()) for tool in expected]
        names = {tool["name"] for tool in displayed}
        assert ("subagent" in names) == subagent_enabled
        direct_recall = has_memory and memory_enabled and recall_enabled
        paged = not subagent_enabled or direct_recall or async_enabled
        assert ("read_tool_result" in names) == paged
        if subagent_enabled:
            base = {"subagent", "reply", "stop", "wait", "query_memory", "tool_search"}
            if paged:
                base.add("read_tool_result")
            management = {"subagent_status", "subagent_cancel"}
            assert names - base == (management if async_enabled else set())
        heartbeat.attach_channel("qq", lambda _message: None, can_quote=lambda _route: False)
        heartbeat.attach_channel("web", lambda _message: None)
        catalog = rig.client.get(path).json()
        lobby, conversation, qq_group, qq_private, subagent = catalog["planner_tool_groups"]
        lobby_names = {tool["name"] for tool in lobby["tools"]}
        assert {
            "enter_conversation",
            "qq_list_conversations",
            "web_list_conversations",
            "wait",
            "stop",
        } <= lobby_names
        assert "reply" not in lobby_names
        assert "leave_conversation" in {tool["name"] for tool in conversation["tools"]}
        assert all(not tool["name"].startswith("qq_") for tool in conversation["tools"])
        assert not qq_group["tools"] and not qq_private["tools"]
        reply = next(tool for tool in catalog["tools"] if tool["name"] == "reply")
        reply_options = reply["parameters"]["properties"]
        assert reply_options["after_reply"]["default"] == "stop"
        assert reply_options["after_reply"]["enum"] == ["stop", "continue"]
        assert reply_options["quote_source"]["default"] == "auto"
        assert reply_options["quote_source"]["enum"] == ["auto", "always", "never"]
        assert {"qq_action", "stay_in_conversation", "read_inbox", "mention_target"}.isdisjoint(
            reply_options
        )
        heartbeat.enable_qq_actions(True)
        catalog = rig.client.get(path).json()
        modes: tuple[PlannerToolMode, ...] = (
            "lobby",
            "in_conversation",
            "qq_group",
            "qq_private",
            "subagent",
        )
        assert catalog["planner_tool_groups"] == [
            {
                "mode": mode,
                "tools": [asdict(tool) for tool in heartbeat.planner_tool_definitions(mode)],
            }
            for mode in modes
        ]
        groups = {item["mode"]: item["tools"] for item in catalog["planner_tool_groups"]}
        assert all("motive" not in tool["parameters"]["properties"] for tool in groups["subagent"])
        group_tools = {tool["name"]: tool for tool in groups["qq_group"]}
        assert set(group_tools) == {
            "reply",
            "qq_react",
            "qq_open_private_chat",
        }
        assert "mention_target" in group_tools["reply"]["parameters"]["properties"]
        assert (
            group_tools["reply"]["parameters"]["properties"]["after_reply"]
            == reply_options["after_reply"]
        )
        assert {tool["name"] for tool in groups["qq_private"]} == {
            "qq_poke",
            "qq_recall",
            "qq_send_face",
            "qq_send_asset",
            "qq_resend_image",
            "qq_plus_one",
        }
        assert "qq_send_like" not in {tool["name"] for tool in groups["subagent"]}
        assert rig.client.put(path, json={}).status_code == 405
    finally:
        if memory is not None:
            memory.close()
        rig.close()
