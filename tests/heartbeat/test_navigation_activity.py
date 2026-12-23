"""Ensure that authorized screen reads cannot restore cleared chat through self-behavior."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from aureus.channels.web import WebChannel
from aureus.heartbeat import navigation_enter, thought_slot
from aureus.heartbeat.conversation_round import _ThoughtOutcome
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.heartbeat_outcomes import _collect_finished_thought
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.planner_navigation import (
    ListConversations,
    ListPlatformConversations,
    LobbyAction,
    NavigationRequest,
)
from aureus.heartbeat.planner_tool_catalog import navigation_tools
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.pseudo_cli import ViewportPage
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_main_loop import Factory, Harness, ScriptedOrgans
from tests.heartbeat.test_main_loop import factory as factory
from tests.heartbeat.test_proactive_entry_identity import _enter_entry
from tests.heartbeat.test_recall_continuation import _LEAVE, _history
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
            assert "内容见当前页面信息" in result
            assert _MARKER in second.prompt
            name, arguments = "web_list_conversations", "limit=1"
        else:
            limited, reply = later
            assert "内容见当前页面信息" in result
            assert _MARKER in second.prompt and _MARKER in dialogue_text(reply)
            assert reply.context["task"] == "reply"
            diagnostic = limited.tool_history[-1].results[0].content
            assert diagnostic == "本轮翻页次数已到上限。"
            assert any(diagnostic in event.content for event in rig.records(EVENT_TOOL_CALLED))
            name, arguments = "scroll_page", "direction=older"

        assert web.send_from_user(command)
        await heart.beat()
        assert "已清除共享短期记忆" in rig.sent[-1].content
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
            assert _CONTROL in text and "请勿将私聊" in request.system_context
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
        view = "已查看会话目录" if directory else "已查看会话页面"
        projection = f"{name}({arguments}) -> 成功：{view}"
        if not directory:
            assert any("已拒绝：本轮翻页次数已到上限。" in row["summary"] for row in rows)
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
        [incoming] = [row for row in reopened.records("message") if row.content == "新消息"]

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert _MARKER not in request.prompt
            assert _CONTROL in json.loads(request.prompt)["自我轨迹"]
            assert [row["id"] for row in json.loads(request.prompt)["经历"]] == [
                control.id,
                incoming.id,
            ]
            return OrganResponse(request.organ_id, "fresh summary")

        assert await focus.compact(
            2, 1, reopened.clock.now(), summarize, ModelPreference.PREFERRED
        ) == (control, incoming)
        assert [item["record_id"] for item in current.focus_memory_store.items()] == [fresh.id]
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
            PlannerOperations(retrieve=retrieve),
            policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
            still_authorized=lambda: authorized,
            subagent_dispatch=SubagentDispatch(navigate=navigate, record_activity=record),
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
            result = await navigation.pages.scroll("older")
            assert "已到最早消息" in result
        assert isinstance(result, str) and _MARKER not in result


@pytest.mark.parametrize("mode", ["off", "empty", "enabled"])
@pytest.mark.parametrize("stage", ["before", "entered", "after", "stable"])
async def test_cl05_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, stage: str
) -> None:
    config = immediate_config(
        working_memory_enabled=mode != "off", focus_working_memory_enabled=mode == "enabled"
    )
    organs = Organs()
    async with running_heart(tmp_path, config, organs) as (heart, store, _, sent):
        nav = heart._navigation
        nav.register_qq("bot", _no_names, _no_names)
        old = save(store, "room", _MARKER)
        store.mark_read([old.id])
        read = nav.pages.conversation_page
        captured = False

        async def page(key: ConversationKey) -> ViewportPage:
            nonlocal captured
            result = await read(key)
            if not captured and any(row.content == _MARKER for row in result.messages):
                captured = True
                if stage in ("before", "entered"):
                    await asyncio.to_thread(store.mark_recalled, key, _MARKER)
            return result

        monkeypatch.setattr(nav.pages, "conversation_page", page)
        if stage == "entered":
            await navigation_enter.enter(nav, _enter_entry(old.conversation))
        else:
            if stage == "after":
                organs.wait = asyncio.Event()
            heart.on_inbox_message(save(store, "room", "fresh", mentioned=True))
            await heart.beat()
        if stage == "after":
            await asyncio.wait_for(organs.entered.wait(), 3)
            store.mark_recalled(old.conversation, _MARKER)
            assert organs.wait
            organs.wait.set()
        await heart.wait_for_thought()
        await heart.beat()
        assert captured
        if stage in ("before", "entered"):
            if stage == "before":
                await heart.wait_for_thought()
                await heart.beat()
                assert len(organs.plans) == 1 and "fresh" in dialogue_text(organs.plans[0])
            assert all(_MARKER not in dialogue_text(r) for r in organs.plans)
        else:
            assert len(organs.plans) == 1 and _MARKER in dialogue_text(organs.plans[0])
        assert bool(sent) == (stage in ("before", "stable"))


@pytest.mark.parametrize("clear", [None, False, True])
async def test_cl09_lifecycle(
    factory: Factory, clear: bool | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = NavigationOrgans(_OLDER, _LEAVE, _STOP)
    rig = factory.make(organs, viewport_page_size=10, working_memory_enabled=False)
    heart, web = rig.heartbeat, _attach_web(rig)
    try:
        rows = [
            rig.timeline.append(
                "message",
                _MARKER if i == 0 else str(i),
                ActorType.USER,
                "local",
                VisibilityScope.USER_ONLY,
                metadata={"channel": "web"},
            )
            for i in range(10)
        ]
        assert web.send_from_user("scroll")
        await heart.beat()
        await heart.wait_for_thought()
        assert heart._thought is not None
        await _collect_finished_thought(heart)
        nav = heart._navigation
        carry = nav.continuation
        assert carry is not None and _MARKER in organs.requests[-1].prompt
        assert carry.local_ids.issuperset(row.id for row in rows)
        release = asyncio.Event()

        async def visit() -> _ThoughtOutcome:
            await release.wait()
            return _ThoughtOutcome(declined=True)

        async def start() -> None:
            thought_slot.start(
                heart, visit(), name="aureus-qzone-visit", strategy=heart._current_strategy()
            )

        monkeypatch.setattr(
            heart._conversation,
            "qzone",
            SimpleNamespace(config=SimpleNamespace(browse_enabled=True, max_browses_per_day=-1)),
        )
        monkeypatch.setattr(heart, "_maybe_visit_qzone", start)
        await nav.run_lobby_action(LobbyAction("qzone"))
        monkeypatch.setattr(heart._conversation, "qzone", None)
        assert heart._thought is not None and heart._thought.lobby_action_continuation is carry
        if clear is not None:
            source = Perception(
                "web", "local", "clear", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
            ids = await clear_working_memory(heart, source, before_id=None, hard=clear)
            assert rows[0].id in ids
        release.set()
        await heart.wait_for_thought()
        await _collect_finished_thought(heart)
        assert nav.continuation is carry
        organs.requests.clear()
        organs.actions = [_STOP]
        await heart.beat()
        await heart.wait_for_thought()
        if clear is None:
            assert len(organs.requests) == 1 and _MARKER in _history(organs.requests[0])
        else:
            assert not any(_MARKER in _history(r) for r in organs.requests)
    finally:
        await heart.shut_down()


@pytest.mark.parametrize("withdraw", ["older", "latest", "none"])
async def test_cl09_qq_uses_one_batch_for_both_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, withdraw: str
) -> None:
    organs = Organs()
    script = NavigationOrgans(_OLDER, _LEAVE, _STOP)
    monkeypatch.setattr(organs, "call", script.call)
    config = immediate_config(working_memory_enabled=False, viewport_page_size=10)
    async with running_heart(tmp_path, config, organs) as (heart, store, _, _):
        nav = heart._navigation
        nav.register_qq("bot", _no_names, _no_names)
        first = save(store, "room", _MARKER)
        for i in range(9):
            save(store, "room", str(i))
        store.read_latest_and_clear(first.conversation, limit=10)
        latest = save(store, "room", "latest", mentioned=True)
        heart.on_inbox_message(latest)
        await heart.beat()
        await heart.wait_for_thought()
        await _collect_finished_thought(heart)
        assert _MARKER in script.requests[-1].prompt
        carry = nav.continuation
        assert carry and carry.history_ids == set(range(first.id, latest.id + 1))
        if withdraw != "none":
            store.mark_recalled(first.conversation, _MARKER if withdraw == "older" else "latest")
        reads = Mock(wraps=store.get_messages_by_ids)
        monkeypatch.setattr(store, "get_messages_by_ids", reads)
        script.requests.clear()
        await heart.beat()
        await heart.wait_for_thought()
        batches = [
            entry.args[0]
            for entry in reads.call_args_list
            if entry.args and entry.args[0] == carry.history_ids
        ]
        assert len(batches) == (2 if withdraw == "none" else 1)
        if withdraw == "none":
            assert len(script.requests) == 1 and _MARKER in _history(script.requests[0])
        else:
            assert not script.requests


@pytest.mark.parametrize("withdraw", [False, True])
async def test_d454_original_fragment_in_lobby_requires_current_qq_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    organs = Organs()
    read = ToolCall(
        "read_tool_result", "more", {"result_id": "result-1", "offset": 8000, "limit": 500}
    )
    script = NavigationOrgans(_LEAVE, read, _STOP)
    monkeypatch.setattr(organs, "call", script.call)
    config = immediate_config(working_memory_enabled=False, planner_input_limit_tokens=12000)
    async with running_heart(tmp_path, config, organs) as (heart, store, _, _):
        nav = heart._navigation
        nav.register_qq("bot", _no_names, _no_names)
        text = "前" * 8100 + _MARKER + "后" * 9900
        latest = save(store, "room", text, mentioned=True)
        heart.on_inbox_message(latest)
        await heart.beat()
        await heart.wait_for_thought()
        await _collect_finished_thought(heart)
        carry = nav.continuation
        assert carry and carry.result_store and carry.result_store.has_results
        assert carry.history_ids == {latest.id}
        assert _MARKER not in script.requests[0].prompt
        script.requests.clear()
        if withdraw:
            store.mark_recalled(latest.conversation, text)
        await heart.beat()
        await heart.wait_for_thought()
        if withdraw:
            assert not script.requests
        else:
            assert len(script.requests) == 2 and _MARKER in _history(script.requests[1])
