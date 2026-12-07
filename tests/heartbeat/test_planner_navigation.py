"""大厅工具通过实际心跳打开零未读会话并返回。"""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import (
    EnterConversation,
    EnterPlatformConversation,
    LeaveConversation,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import VisibilityScope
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
async def test_navigation_limit_closes_lobby_and_rests(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None, config=HeartbeatConfig(planner_max_lobby_hops=1))
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    navigation = heart._navigation
    try:
        request = EnterConversation(
            platform="web", kind="private", recipient_id=WEB_KEY.recipient_id,
        )
        proposed = await navigation.tool(request)
        assert isinstance(proposed, Plan) and proposed.navigation is not None
        await navigation.apply(proposed.navigation)
        assert navigation.hops == 1
        blocked = await navigation.tool(request)
        assert isinstance(blocked, Plan) and blocked.navigation is None and not blocked.should_reply
        leave = await navigation.tool(LeaveConversation(open_lobby=True))
        assert isinstance(leave, Plan) and isinstance(leave.navigation, LeaveConversation)
        assert not leave.navigation.open_lobby
        await navigation.apply(leave.navigation)
        assert navigation.hops == 0 and navigation.pending_lobby is None
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_same_qq_account_requires_exact_temporary_group(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None)
    heart = rig.heartbeat
    heart.attach_channel("qq", rig.sent.append)
    navigation = heart._navigation
    store = InboxStore(tmp_path / "aureus.db", heart._clock)
    navigation.directory._inbox = store

    async def friends() -> list[tuple[str, str]]:
        return [("42", "好友")]

    async def no_groups() -> list[tuple[str, str]]:
        return []

    navigation.register_qq("bot", no_groups, friends)
    assert store.add(Perception(
        "qq", "42", "合成群临时私聊", VisibilityScope.PRIVATE, TrustLevel.VERIFIED_CONTACT,
        MessageRoute("bot", "private", "42", "1", temporary_group_id="99"),
    ))
    try:
        request = {"platform": "qq", "kind": "private", "recipient_id": "42"}
        ambiguous = await navigation.tool(EnterConversation.model_validate(request))
        assert isinstance(ambiguous, str) and '"99"' in ambiguous and "null" in ambiguous
        assert navigation.pending_entry is None
        for temporary_group in ("99", None):
            precise = await navigation.tool(EnterConversation.model_validate({
                **request, "temporary_group_id": temporary_group,
            }))
            assert isinstance(precise, Plan)
            assert isinstance(precise.navigation, EnterPlatformConversation)
            assert precise.navigation.entry.key == ConversationKey(
                "qq", "bot", "private", "42", temporary_group,
            )
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_reply", [False, True], ids=["wait", "reply-and-wait"])
async def test_empty_web_can_wait_inside_same_conversation(
    tmp_path: Path, with_reply: bool,
) -> None:
    planned: list[str] = []

    class WaitingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id != "planner":
                return await super().call(request)
            tools = {tool.name for tool in request.tools}
            assert {"reply", "stop", "leave_conversation"} <= tools
            assert not any(name.startswith("qq_") for name in tools)
            if not planned:
                assert "wait" in tools
                assert "你刚打开了这个聊天窗口" in request.prompt
                planned.append("wait")
                wait = ToolCall("wait", "pause", {"seconds": 5})
                if with_reply:
                    reply = ToolCall(
                        "reply", "reply", {"addressed_to_me": "no", "monologue": "我先打个招呼。"},
                    )
                    return OrganResponse("planner", "", tool_calls=(reply, wait))
                return OrganResponse("planner", "", tool_calls=(wait,))
            else:
                assert "wait" not in tools
                assert "定时回看，并非新来信" in request.prompt
                assert "不重复上次答复" in request.prompt
                assert "你刚打开了这个聊天窗口" not in request.prompt
                if not request.tool_history:
                    action = ToolCall("wait", "forbidden-rewait", {"seconds": 5})
                else:
                    assert "该工具当前未启用" in request.tool_history[-1].results[0].content
                    action = ToolCall("stop", "done", {})
            planned.append(action.name)
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig([], tmp_path, None, organs=WaitingOrgans(None))
    heart = rig.heartbeat
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    heart.attach_channel("web", rig.sent.append, confirms_delivery=True)
    try:
        heart._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(WEB_KEY, "网页"), 12,
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        if with_reply:
            assert heart._navigation.conversation_wait is None
            assert len(rig.sent) == 1 and rig.sent[0].confirm_delivery is not None
            rig.sent[0].confirm_delivery()
            await heart.beat()
        assert await heart.seconds_until_next_beat() == 5
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert planned == ["wait", "wait", "stop"]
        assert heart._navigation.conversation_wait is None
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        assert planned == ["wait", "wait", "stop"]
        assert len(rig.sent) == int(with_reply)
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
