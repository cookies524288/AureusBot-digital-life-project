"""Ensure that authorized screen reads cannot restore cleared chat through self-behavior."""

import json
from pathlib import Path

import pytest

from aureus.channels.web import WebChannel
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.planner_navigation import (
    ListConversations,
    ListPlatformConversations,
    NavigationRequest,
)
from aureus.heartbeat.planner_tool_catalog import navigation_tools
from aureus.heartbeat.planner_tools import (
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_main_loop import Factory, Harness, ScriptedOrgans
from tests.heartbeat.test_main_loop import factory as factory
from tests.heartbeat.test_residence import (
    Organs,
    finish_round,
    immediate_config,
    running_heart,
    save,
)
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio

_MARKER = "HiddenOriginalMarker"
_CONTROL = "IndependentAction"
_OLDER = ToolCall("scroll_page", "old", {"direction": "older"})
_STOP = ToolCall("stop", "rest", {})


class NavigationOrgans(ScriptedOrgans):
    def __init__(self, *actions: ToolCall) -> None:
        super().__init__()
        self.actions = list(actions)

    async def call(self, request: OrganRequest) -> OrganResponse:
        if self.actions and request.context.get("task") in ("lobby", "plan"):
            self.requests.append(request)
            return OrganResponse(request.organ_id, "", tool_calls=(self.actions.pop(0),))
        return await super().call(request)


def _attach_web(rig: Harness) -> WebChannel:
    web = WebChannel(rig.heartbeat)
    web.subscribe(rig.sent.append)
    rig.heartbeat.attach_channel("web", web.show)
    rig.heartbeat.wake_up()
    return web


@pytest.mark.parametrize("command", ["/clear_soft", "/clear_hard"])
@pytest.mark.parametrize("directory", [False, True], ids=["scroll", "directory"])
async def test_web_screen_read_stays_in_its_exchange_after_clear(
    factory: Factory, command: str, directory: bool
) -> None:
    organs = (
        NavigationOrgans(ToolCall("web_list_conversations", "list", {"limit": 1}), _STOP)
        if directory
        else NavigationOrgans(_OLDER, ToolCall("scroll_page", "limit", {"direction": "newer"}))
    )
    rig = factory.make(
        organs, viewport_page_size=10, viewport_max_page_hops=1, focus_working_memory_enabled=True
    )
    heart, web = rig.heartbeat, _attach_web(rig)
    try:
        control = rig.timeline.append(
            "message", "unrelated", ActorType.USER, metadata={"channel": "terminal"}
        )
        await heart._focus_memory.record_activity(
            "action", _CONTROL, scope_label="terminal", now=rig.clock.now()
        )
        records = [
            rig.timeline.append(
                "message",
                _MARKER if index == (9 if directory else 0) else f"row-{index}",
                ActorType.USER,
                "local",
                VisibilityScope.USER_ONLY,
                metadata={"channel": "web"},
            )
            for index in range(10)
        ]
        if directory:
            heart._navigation.open_lobby("目录")
        else:
            assert web.send_from_user("翻页")
        await finish_round(heart)
        first, second, *later = organs.requests
        assert _MARKER not in dialogue_text(first)
        [exchange] = second.tool_history
        result = exchange.results[0].content
        if directory:
            [entry] = json.loads(result)["conversations"]
            assert entry["last_message_preview"] == _MARKER
            name, arguments = "web_list_conversations", "limit=1"
        else:
            limited, reply = later
            assert _MARKER in result and _MARKER in dialogue_text(reply)
            assert reply.context["task"] == "reply"
            diagnostic = limited.tool_history[-1].results[0].content
            assert diagnostic == "本轮翻页次数已到上限。"
            assert any(diagnostic in event.content for event in rig.records(EVENT_TOOL_CALLED))
            name, arguments = "scroll_page", "direction=older"

        assert web.send_from_user(command)
        await heart.beat()
        assert "已清除工作记忆" in rig.sent[-1].content
        assert await heart._conversation.chat_history.project_many(records) == []
        assert await heart._conversation.chat_history.project(control) == control
        after = await heart._navigation.tool(ListPlatformConversations("web", ListConversations()))
        assert isinstance(after, str)
        assert json.loads(after)["conversations"][0]["last_message_preview"] is None
        organs.requests.clear()
        assert web.send_from_user("新消息")
        await finish_round(heart)
        plan, reply = organs.requests
        assert plan.context["task"] == "plan" and not plan.tool_history
        assert reply.context["task"] == "reply"
        for request in (plan, reply):
            text = dialogue_text(request)
            assert _CONTROL in text and "请勿将私聊" in text
            assert _MARKER not in text

        [event] = [
            event
            for event in rig.records(EVENT_TOOL_CALLED)
            if event.metadata["tool"] == name and arguments in event.content
        ]
        assert event.metadata["status"] == "completed"
        assert event.visibility is VisibilityScope.PRIVATE
        assert _MARKER not in event.content and "\n" not in event.content
        assert ("已查看会话目录" if directory else "已查看会话页面") in event.content
        rows = heart.focus_memory_store.activities(50)
        projection = f"{name}({arguments}) -> 成功"
        assert [row["summary"] for row in rows].count(projection) == 1
        assert _MARKER not in str(rows)
    finally:
        await heart.shut_down()
        rig.timeline.close()

    reopened = factory.make()
    current = reopened.heartbeat
    _attach_web(reopened)
    try:
        assert reopened.timeline.get_many([row.id for row in records]) == records
        assert await current._conversation.chat_history.project_many(records) == []
        focus = current._focus_memory
        _, context = await focus.context()
        assert _CONTROL in context and projection in context and _MARKER not in context
        fresh = reopened.timeline.append(
            "message", "recent", ActorType.USER, metadata={"channel": "terminal"}
        )
        await focus.record_rule_items(
            (control, fresh), reason="test", scope_label="terminal", now=reopened.clock.now()
        )

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert _MARKER not in request.prompt
            assert _CONTROL in json.loads(request.prompt)["自我轨迹"]
            return OrganResponse(request.organ_id, "fresh summary")

        assert await focus.compact(
            2, 1, reopened.clock.now(), summarize, ModelPreference.PREFERRED
        ) == (control,)
    finally:
        await current.shut_down()


@pytest.mark.parametrize("directory", [False, True], ids=["scroll", "directory"])
@pytest.mark.parametrize("revoke", [False, True], ids=["authorized", "revoked"])
async def test_qq_navigation_preserves_live_results_and_withdrawal(
    tmp_path: Path, directory: bool, revoke: bool
) -> None:
    async def roster() -> list[tuple[str, str]]:
        return []

    config = immediate_config(viewport_page_size=10)
    async with running_heart(tmp_path, config, Organs()) as (heart, store, _, _):
        navigation = heart._navigation
        navigation.register_qq("bot", roster, roster)
        messages = [
            save(store, "room", _MARKER if index == (10 if directory else 0) else f"row-{index}")
            for index in range(11)
        ]
        key = messages[0].conversation
        store.read_latest_and_clear(key, limit=11)
        if not directory:
            navigation.current = PlatformConversationEntry(key, "room")
        action = ToolCall("qq_list_conversations", "list", {}) if directory else _OLDER
        calls: list[OrganRequest] = []
        records: list[tuple[str, str, str]] = []
        authorized = True

        async def navigate(request: NavigationRequest) -> str:
            nonlocal authorized
            result = await navigation.tool(request)
            assert isinstance(result, str) and _MARKER in result
            authorized = not revoke
            return result

        async def call(request: OrganRequest) -> OrganResponse:
            calls.append(request)
            return OrganResponse(
                request.organ_id, "", tool_calls=(_STOP if request.tool_history else action,)
            )

        async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
            pytest.fail("Unexpected memory query")

        async def record(name: str, status: str, detail: str, projection: str) -> None:
            records.append((name, status, detail))

        await dispatch_planner_tools(
            OrganRequest("planner", "查看"),
            planner_tools(PlannerToolOptions()) + navigation_tools(("qq",), lobby=directory),
            call,
            retrieve,
            still_authorized=lambda: authorized,
            subagent_dispatch=SubagentDispatch(navigate=navigate, record_activity=record),
            loop_config=PlannerToolLoopConfig(),
        )
        assert _MARKER not in str(records)
        if revoke:
            assert len(calls) == 1
            [rejected] = records
            assert rejected[:2] == (action.name, "rejected")
            assert "会话权限已变化" in rejected[2] and "已查看" not in rejected[2]
            return
        first, second = calls
        assert not first.tool_history
        assert _MARKER in second.tool_history[-1].results[0].content
        assert records[0][:2] == (action.name, "completed")
        assert ("已查看会话目录" if directory else "已查看会话页面") in records[0][2]
        store.mark_recalled(key, _MARKER)
        if directory:
            result = await navigation.tool(ListPlatformConversations("qq", ListConversations()))
            assert isinstance(result, str) and "conversations" in json.loads(result)
        else:
            result = await navigation.scroll("older")
            assert "已到最早消息" in result
        assert isinstance(result, str) and _MARKER not in result
