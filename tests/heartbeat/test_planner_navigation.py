"""大厅工具通过实际心跳打开零未读会话并返回。"""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig


@pytest.mark.asyncio
async def test_wait_enter_empty_web_and_leave(tmp_path: Path) -> None:
    stages: list[str] = []

    class NavigationOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            names = {tool.name for tool in request.tools}
            if request.context.get("task") == "lobby":
                assert {"wait", "enter_conversation", "web_list_conversations"} <= names
                assert "reply" not in names
                if not stages:
                    action = ToolCall("wait", "pause", {"seconds": 10})
                elif len(stages) == 1 and not request.tool_history:
                    action = ToolCall("web_list_conversations", "list", {})
                elif len(stages) == 1:
                    assert '"unread_count": 0' in request.tool_history[-1].results[0].content
                    action = ToolCall(
                        "enter_conversation",
                        "open",
                        {
                            "platform": "web",
                            "kind": "private",
                            "recipient_id": WEB_KEY.recipient_id,
                        },
                    )
                else:
                    action = ToolCall("stop", "stop", {})
                if action.name != "web_list_conversations":
                    stages.append(action.name)
            else:
                assert "leave_conversation" in names
                assert "你刚打开了这个聊天窗口" in request.prompt
                action = ToolCall("leave_conversation", "leave", {})
                stages.append(action.name)
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig([], tmp_path, None, organs=NavigationOrgans(None))
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        heart._navigation.open_lobby("测试导航")
        await heart.beat()
        assert (await heart.planner_ui_snapshot())["mode"] == "lobby"
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["wait"]
        assert await heart.seconds_until_next_beat() == 10
        clock = heart._clock
        assert isinstance(clock, ManualClock)
        clock.advance(timedelta(seconds=10))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        state = await heart.planner_ui_snapshot()
        assert state["mode"] == "in_conversation" and state["unread_total"] == 0
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["wait", "enter_conversation", "leave_conversation", "stop"]
        assert (await heart.planner_ui_snapshot())["mode"] == "idle"
        assert not rig.sent
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_empty_web_can_wait_inside_same_conversation(tmp_path: Path) -> None:
    planned: list[str] = []

    class WaitingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            tools = {tool.name for tool in request.tools}
            assert {"reply", "wait", "stop", "leave_conversation"} <= tools
            assert not any(name.startswith("qq_") for name in tools)
            action = ToolCall("wait", "pause", {"seconds": 5}) if not planned else (
                ToolCall("stop", "done", {})
            )
            planned.append(action.name)
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig([], tmp_path, None, organs=WaitingOrgans(None))
    heart = rig.heartbeat
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    heart.attach_channel("web", rig.sent.append)
    try:
        heart._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(WEB_KEY, "网页"), 12,
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert await heart.seconds_until_next_beat() == 5
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert planned == ["wait", "stop"]
        assert not rig.sent
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
