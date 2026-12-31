"""Planner 工具循环的有界行为（D158）。"""

import asyncio
import logging
import sqlite3
from dataclasses import replace
from functools import partial
from typing import Never
from unittest.mock import ANY, AsyncMock

import pytest

from aureus.heartbeat import round_timing
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.conversation_round import _RoundRecall
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.meme_lookup import MemeObservation, MemeQuery, MemeReceipt, read_meme
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_navigation import LeaveConversation, LobbyAction
from aureus.heartbeat.planner_tool_catalog import navigation_tools
from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_history import HistoryQuery
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.qq_native_tools import QQNativeRequest
from aureus.heartbeat.tool_result_store import HistoryToolText
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_chat_capabilities import GROUP_KEY, received
from tests.heartbeat.test_image_prefetch import _job
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env


def _query(call_id: str, word: str = "木卫二") -> ToolCall:
    return ToolCall("query_memory", call_id, {"keywords": [word]})


_REPLY = ToolCall("reply", "reply", {"monologue": "我想回应"})
_STOP = ToolCall("stop", "done", {})
_WAIT = ToolCall("wait", "pause", {"seconds": 5})
_MEME = ToolCall("query_meme", "meme", {"keyword": "私有查询字串"})
_MEME_OPTIONS = PlannerToolOptions(
    query_meme=True, chat_operations=("meme",), target_record_ids=(73,)
)


@pytest.mark.asyncio
@pytest.mark.parametrize("failed", [True, False])
async def test_meme_receipt_status_and_reuse(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, failed: bool
) -> None:
    store = InboxStore(env.database, env.clock)
    received(store)
    row = store.find_platform_message(GROUP_KEY, "11")
    assert row
    job = replace(_job(row), history_route=GROUP_KEY, history_visibility=row.perception.visibility)
    heart = env.build(inbox_store=store)
    heart.set_inbox_route_filter(lambda key: key == GROUP_KEY)
    chat = heart._conversation.chat_plugins
    assert chat
    resolver = AsyncMock(
        return_value=None, side_effect=sqlite3.OperationalError("内部错误") if failed else None
    )
    monkeypatch.setattr(chat, "lookup_meme_entry", resolver)
    recall = _RoundRecall()
    read = partial(
        read_meme,
        job=job,
        chat=chat,
        context=heart._conversation.context,
        settings=None,
        recall=recall,
    )
    requests: list[OrganRequest] = []
    timing = round_timing.RoundTiming(0)
    used: list[str] = []

    async def planner(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        call = ToolCall("query_meme", str(len(requests)), _MEME.arguments)
        return OrganResponse("planner", "", tool_calls=(call,))

    assert await dispatch_planner_tools(
        OrganRequest("planner", "当前输入"),
        planner_tools(replace(_MEME_OPTIONS, target_record_ids=tuple(job.reply_targets))),
        planner,
        PlannerOperations(retrieve=AsyncMock(), query_meme=read),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(duplicate_call_limit=2)),
        tool_timing=timing,
        subagent_dispatch=SubagentDispatch(history_used=lambda: used.append("used")),
    ) == (None, None)
    assert len(requests) == 3 and len(used) == 2
    resolver.assert_awaited_once_with("私有查询字串")
    assert len(recall.memes) == 1
    assert [item.status for item in timing.tools] == ["failed" if failed else "completed"] * 2 + [
        "rejected"
    ]
    for index, exchange in enumerate(requests[-1].tool_history, 1):
        [result] = exchange.results
        assert result.call_id == exchange.calls[0].call_id == str(index)
        assert isinstance(result.content, HistoryToolText)
        assert result.content.startswith("查询失败" if failed else "未命中")
        assert "内部错误" not in result.content


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["revoked", "cancelled", "error", "timeout"])
async def test_unadopted_meme_read_never_becomes_a_miss(case: str) -> None:
    authorized = True
    events: list[tuple[str, ...]] = []
    timing = round_timing.RoundTiming(0)
    requests: list[OrganRequest] = []

    async def record(*event: str) -> None:
        events.append(event)

    async def read(query: MemeQuery) -> MemeReceipt:
        nonlocal authorized
        if case == "cancelled":
            raise asyncio.CancelledError
        if case == "error":
            raise RuntimeError("内部错误文本")
        if case == "timeout":
            await asyncio.Event().wait()
        authorized = False
        return MemeReceipt("不可见", MemeObservation(query, "miss"), lambda: pytest.fail("adopted"))

    async def planner(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(_MEME, _REPLY))

    run = dispatch_planner_tools(
        OrganRequest("planner", "当前输入"),
        planner_tools(_MEME_OPTIONS),
        planner,
        PlannerOperations(retrieve=AsyncMock(), query_meme=read),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(budget_seconds=0.01 if case == "timeout" else 0)
        ),
        tool_timing=timing,
        still_authorized=lambda: authorized,
        subagent_dispatch=SubagentDispatch(
            record_activity=record, history_used=lambda: pytest.fail("history")
        ),
    )
    if case == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await run
    elif case == "error":
        with pytest.raises(RuntimeError, match="内部错误文本"):
            await run
    elif case == "timeout":
        decision, _ = await run
        assert decision and decision.should_reply
        assert len(requests) == 2
        assert {tool.name for tool in requests[-1].tools} == {"reply", "stop"}
        assert not requests[-1].tool_history
    else:
        assert await run == (None, None)
    expected = {"revoked": "rejected", "cancelled": "cancelled"}.get(case, "failed")
    assert events[0][:2] == ("query_meme", expected)
    assert timing.tools[0].status == expected
    assert all(
        value not in repr(events) for value in ("内部错误文本", "私有查询字串", "未命中", "不可见")
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", [_REPLY, ToolCall("stop", "done", {})])
@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("legacy", [True, False])
async def test_meme_order_around_decision(decision: ToolCall, first: bool, legacy: bool) -> None:
    accepted: list[str] = []
    term = "星轨饼"
    query = MemeQuery(term, 73)
    lookup = (
        ToolCall("chat_lookup", "legacy", {"operation": " meme ", "text": term})
        if legacy
        else ToolCall("query_meme", "direct", {"keyword": term})
    )
    receipt = MemeReceipt(
        "当前可见", MemeObservation(query, "miss"), lambda: accepted.append("accepted")
    )
    read = AsyncMock(return_value=receipt)
    calls = (decision, lookup) if first else (lookup, decision)
    plan, recalled = await dispatch_planner_tools(
        OrganRequest("planner", "当前输入"),
        planner_tools(_MEME_OPTIONS),
        AsyncMock(return_value=OrganResponse("planner", "", tool_calls=calls)),
        PlannerOperations(retrieve=AsyncMock(), query_meme=read, chat_lookup=read),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        subagent_dispatch=SubagentDispatch(history_used=lambda: accepted.append("used")),
    )
    assert plan and plan.should_reply == (decision.name == "reply") and recalled is None
    assert read.await_count == (0 if first else 1)
    assert accepted == ([] if first else ["accepted", "used"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {"allow_sticker_followup": 0},
        {"select_emoji": {}, "mention_target": False},
        {"mention_user_id": "123"},
    ],
)
async def test_sticker_veto_needs_only_the_existing_correction_round(
    invalid: dict[str, object] | None,
) -> None:
    requests: list[OrganRequest] = []
    veto = {
        "monologue": "这次解释清楚",
        "select_emoji": None,
        "allow_sticker_followup": False,
        "mention_target": True,
        "quote_source": "always",
        "followup_seconds": 5,
    }

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        data = {**veto, **invalid} if invalid and len(requests) == 1 else veto
        choice = ToolCall("reply", str(len(requests)), data)
        return OrganResponse("planner", "", tool_calls=(choice,))

    options = PlannerToolOptions(
        emoji=True,
        qq_conversation="group",
        target_record_ids=(7,),
        quote_source=True,
        chat_rechecks=True,
    )
    activity = AsyncMock()
    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(options),
        call,
        PlannerOperations(retrieve=AsyncMock()),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(max_error_retries=1)),
        actions=actions,
        subagent_dispatch=SubagentDispatch(record_activity=activity),
    )
    assert len(requests) == (2 if invalid else 1)
    assert sum(action.status == "rejected" for action in actions) == int(invalid is not None)
    assert plan and plan.should_reply and not plan.allow_sticker_followup and plan.emoji is None
    assert plan.mention_target and plan.target_record_id == 7 and plan.quote_source
    assert plan.followup_seconds == 5 and plan.to_metadata()["allow_sticker_followup"] is False
    activity.assert_awaited_once()
    assert activity.await_args is not None
    _, _, audit, projection = activity.await_args.args
    assert "allow_sticker_followup=false" in audit
    assert "allow_sticker_followup" not in projection and "target_record_id=7" in projection


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "enabled", "expired", "outcome"),
    [
        ({}, True, False, "continue"),
        ({"after_reply": "stop"}, True, False, "continue"),
        ({"after_reply": "continue"}, True, False, "continue"),
        ({"after_reply": "continue", "allow_sticker_followup": False}, True, False, "continue"),
        ({"after_reply": "continue"}, True, True, "continue"),
        ({"after_reply": "continue"}, False, False, "rejected"),
        ({"after_reply": "unknown"}, True, False, "rejected"),
        ({"after_reply": "continue", "followup_seconds": 5}, True, False, "continue"),
        ({"followup_seconds": 5}, True, False, "continue"),
        ({"reply_mode": "sticker"}, True, False, "stop"),
        ({}, False, False, "stop"),
    ],
)
async def test_after_reply_decision(
    arguments: dict[str, object], enabled: bool, expired: bool, outcome: str
) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        reply = next(tool for tool in request.tools if tool.name == "reply")
        assert "after_reply" not in reply.parameters["properties"]
        choice = ToolCall("reply", "ack", {**_REPLY.arguments, **arguments})
        return OrganResponse("planner", "", tool_calls=(choice,))

    actions: list[PlannerAction] = []
    activity = AsyncMock()
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(viewport_enabled=enabled, chat_rechecks=True, emoji=True)),
        call,
        PlannerOperations(retrieve=AsyncMock()),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(max_error_retries=0, budget_seconds=1)
        ),
        actions=actions,
        subagent_dispatch=SubagentDispatch(
            continuation=PlannerContinuation(tool_seconds=1 if expired else 0) if enabled else None,
            record_activity=activity,
        ),
    )
    if outcome == "rejected":
        assert plan is None and actions[-1].status == "rejected"
        return
    assert plan and plan.should_reply and plan.after_reply == outcome
    assert plan.allow_sticker_followup is arguments.get("allow_sticker_followup", True)
    assert plan.followup_seconds == arguments.get("followup_seconds", 0)
    assert (plan.continuation is not None) == (outcome == "continue")
    assert plan.to_metadata().get("after_reply", "stop") == outcome
    if plan.continuation:
        assert not plan.continuation.reply_delivered
        assert "已送达" not in plan.continuation.at_screen("画面")[-1].results[-1].content
    if "after_reply" in arguments:
        assert activity.await_args is not None
        assert f"after_reply={arguments['after_reply']}" in activity.await_args.args[-1]


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["rounds", "calls", "time", "lowered"])
async def test_last_reply_keeps_history_until_an_explicit_stop(limit: str) -> None:
    options = PlannerToolOptions(recall=True, conversation_wait=True, chat_rechecks=True)
    config = PlannerToolLoopConfig(
        max_rounds=1 if limit == "rounds" else 4,
        max_total_calls=1 if limit == "calls" else 4,
        max_calls_per_round=1,
        budget_seconds=1 if limit == "time" else 0,
    )
    previous = PlannerContinuation(
        rounds=1 if limit == "lowered" else 0, tool_seconds=1 if limit == "time" else 0
    )
    actions: list[PlannerAction] = []
    requests: list[OrganRequest] = []
    reply = replace(_REPLY, arguments={"followup_seconds": 7})

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        calls = (_WAIT, _STOP, reply) if len(requests) == 1 else (_STOP,)
        return OrganResponse("planner", "", tool_calls=calls)

    async def run(carry: PlannerContinuation) -> Plan | None:
        plan, _ = await dispatch_planner_tools(
            OrganRequest("planner", "当前消息"),
            planner_tools(options),
            call,
            PlannerOperations(retrieve=AsyncMock()),
            policy=PlannerExecutionPolicy(loop_config=config),
            actions=actions,
            subagent_dispatch=SubagentDispatch(continuation=carry, screen="最新画面"),
        )
        return plan

    decision = await run(previous)
    assert decision and decision.should_reply and decision.after_reply == "continue"
    assert decision.wait_seconds == 0 and decision.followup_seconds == 7
    carry = decision.continuation
    assert carry and carry.used_ids == {"reply"} and carry.terminal_wait is None
    assert (carry.rounds, carry.calls, carry.retries) == (previous.rounds + 1, 1, 0)
    assert carry.tool_seconds == previous.tool_seconds
    assert [entry.action for entry in actions if entry.status == "completed"] == ["reply"]
    assert {entry.action for entry in actions if entry.status == "not_run"} >= {"wait", "stop"}
    if limit == "lowered":
        config = replace(config, max_rounds=1)
    end = await run(replace(carry, reply_delivered=True, reviewing_reply=True))
    assert end and not end.should_reply and end.continuation is None
    assert len(requests) == 2 and [tool.name for tool in requests[-1].tools] == ["stop"]
    [exchange] = requests[-1].tool_history
    assert exchange.calls == (reply,)
    assert "回复已送达" in exchange.results[0].content and "最新画面" in exchange.results[0].content
    assert [entry.action for entry in actions if entry.status == "completed"] == ["reply", "stop"]


@pytest.mark.asyncio
async def test_query_during_review_leaves_only_explicit_stop_at_the_limit() -> None:
    requests: list[OrganRequest] = []
    lookup = _query("check")

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        action = lookup if len(requests) == 1 else _STOP
        return OrganResponse("planner", "", tool_calls=(action,))

    retrieve = AsyncMock(return_value=("合成查询结果", None))
    carry = PlannerContinuation(rounds=1, calls=1, reply_delivered=True, reviewing_reply=True)
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "复查"),
        planner_tools(PlannerToolOptions(recall=True, conversation_wait=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(max_total_calls=2)),
        subagent_dispatch=SubagentDispatch(continuation=carry),
    )
    assert plan and not plan.should_reply and not plan.wait_seconds
    retrieve.assert_awaited_once()
    first, last = requests
    assert {"reply", "query_memory", "wait"} <= {tool.name for tool in first.tools}
    assert [tool.name for tool in last.tools] == ["stop"]
    assert last.tool_history[-1].calls == (lookup,)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "calls",
    [
        (),
        (_query("blocked"),),
        (_WAIT,),
        (_REPLY,),
        (_REPLY, _STOP),
        (_STOP, _query("blocked")),
        (ToolCall("stop", "bad", {"unexpected": 1}),),
    ],
)
async def test_exhausted_review_never_retries_or_fakes_a_stop(calls: tuple[ToolCall, ...]) -> None:
    planner = AsyncMock(return_value=OrganResponse("planner", "", tool_calls=calls))
    retrieve = AsyncMock()
    actions: list[PlannerAction] = []
    carry = PlannerContinuation(calls=1, reply_delivered=True, reviewing_reply=True)
    result = await dispatch_planner_tools(
        OrganRequest("planner", "复查"),
        planner_tools(PlannerToolOptions(recall=True, conversation_wait=True)),
        planner,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(max_total_calls=1)),
        subagent_dispatch=SubagentDispatch(continuation=carry),
        actions=actions,
    )
    assert result == (None, None)
    planner.assert_awaited_once()
    retrieve.assert_not_awaited()
    assert not any(entry.status == "completed" for entry in actions)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "choice",
    [_STOP, _WAIT, ToolCall("robot_mark", "mark", {"is_robot": True, "reason": "自称机器人"})],
)
async def test_forced_reply_carries_real_decision_and_budget(choice: ToolCall) -> None:
    tools = planner_tools(PlannerToolOptions(inbox=True, robot_marks=True, conversation_wait=True))
    policy = PlannerExecutionPolicy(
        loop_config=PlannerToolLoopConfig(max_rounds=1), must_reply=True
    )

    planner = AsyncMock(return_value=OrganResponse("planner", "", tool_calls=(choice,)))
    actions: list[PlannerAction] = []

    async def run(carry: PlannerContinuation) -> Plan | None:
        plan, _ = await dispatch_planner_tools(
            OrganRequest("planner", "当前消息"),
            tools,
            planner,
            PlannerOperations(retrieve=AsyncMock()),
            policy=policy,
            actions=actions,
            subagent_dispatch=SubagentDispatch(continuation=carry),
        )
        return plan

    decision = await run(PlannerContinuation(reply_delivered=True, reviewing_reply=True))
    assert decision and not decision.should_reply and decision.continuation
    carry = decision.continuation
    assert carry.calls == carry.rounds == 1
    assert carry.history[-1].calls == (choice,)
    assert not carry.reviewing_reply
    assert await run(replace(carry, reply_delivered=True, reviewing_reply=True)) is None
    planner.assert_awaited_once()
    assert actions[-1] == PlannerAction("planner", "not_run", "规划工具循环达到轮数上限")


@pytest.mark.asyncio
@pytest.mark.parametrize("next_step", ["leave", "wait", "qzone", "reply"])
async def test_only_live_navigation_preserves_confirmed_reply(next_step: str) -> None:
    calls = (ToolCall("leave_conversation", "back", {}),)
    decision = Plan(False, "", None, "", navigation=LeaveConversation())
    if next_step == "wait":
        calls += (ToolCall("wait", "later", {"seconds": 5}),)
    elif next_step == "qzone":
        calls = (ToolCall("visit_qzone", "visit", {}),)
        decision = Plan(False, "", None, "", lobby_action=LobbyAction("qzone"))
    elif next_step == "reply":
        calls = (ToolCall("reply", "ack", {**_REPLY.arguments, "after_reply": "continue"}),)
    options = PlannerToolOptions(viewport_enabled=True, conversation_wait=True, lobby_qzone=True)
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(options) + navigation_tools((), lobby=False),
        AsyncMock(return_value=OrganResponse("planner", "", tool_calls=calls)),
        PlannerOperations(retrieve=AsyncMock()),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        subagent_dispatch=SubagentDispatch(
            continuation=PlannerContinuation(reply_delivered=True),
            navigate=AsyncMock(return_value=decision),
        ),
    )
    assert plan and plan.continuation
    assert plan.continuation.reply_delivered == (next_step == "leave")


@pytest.mark.asyncio
async def test_tool_budget_interrupts_single_slow_tool(monkeypatch) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []
    actions: list[PlannerAction] = []
    timing = round_timing.RoundTiming(queued_at=now)
    activity = AsyncMock()

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        calls = (_query("slow"), _query("later"), _REPLY) if len(requests) == 1 else ()
        return OrganResponse("planner", "", tool_calls=calls)

    async def retrieve(_words, _limit):
        nonlocal now
        now += 1
        await asyncio.sleep(1)
        pytest.fail("超时工具的结果不应被采用")

    plan, recalled = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=0.01)),
        actions=actions,
        tool_timing=timing,
        subagent_dispatch=SubagentDispatch(record_activity=activity),
    )
    assert plan is None and recalled is None
    assert len(requests) == 2
    assert {tool.name for tool in requests[1].tools} == {"reply", "stop"}
    assert not requests[1].tool_history
    assert any(
        item.action == "query_memory"
        and item.status == "failed"
        and item.reason == "工具时间预算已用完"
        for item in actions
    )
    assert timing.tools_snapshot()[0]["status"] == "failed"
    assert timing.tools_snapshot()[0]["reason"] == "工具时间预算已用完"
    assert [(a.action, a.status) for a in actions if a.action != "planner"] == [
        ("query_memory", "requested"),
        ("query_memory", "failed"),
        ("query_memory", "not_run"),
        ("reply", "not_run"),
    ]
    assert [(s["action"], s["status"], s["reason"]) for s in timing.tools_snapshot()[1:]] == [
        ("query_memory", "not_run", "工具时间预算已用完"),
        ("reply", "not_run", "工具时间预算已用完"),
    ]
    activity.assert_awaited_once_with("query_memory", "failed", ANY, ANY)


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [20.0, 0.0])
async def test_tool_seconds_survive_window_transitions(monkeypatch, budget: float) -> None:
    now = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timeouts = []
    timeout = asyncio.timeout

    def track_timeout(seconds):
        timeouts.append(seconds)
        return timeout(seconds)

    monkeypatch.setattr(asyncio, "timeout", track_timeout)
    calls = iter(
        (
            ToolCall(
                "enter_conversation",
                "open",
                {"platform": "web", "kind": "private", "recipient_id": "local"},
            ),
            _query("first"),
            ToolCall("leave_conversation", "leave", {}),
            ToolCall("stop", "stop", {}),
        )
    )
    requests = []

    async def call(request):
        nonlocal now
        now += 60
        requests.append({tool.name for tool in request.tools})
        return OrganResponse("planner", "", tool_calls=(next(calls),))

    async def navigate(_request):
        nonlocal now
        now += 15
        return Plan(False, "", None, "切换")

    async def retrieve(_words, _limit):
        nonlocal now
        now += 10
        return "查询", None

    async def run(lobby, carry):
        return await dispatch_planner_tools(
            OrganRequest("planner", "测试"),
            planner_tools(PlannerToolOptions(recall=True))
            + navigation_tools(("web",), lobby=lobby),
            call,
            PlannerOperations(retrieve=retrieve),
            policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=budget)),
            subagent_dispatch=SubagentDispatch(continuation=carry, navigate=navigate),
        )

    enter, _ = await run(True, PlannerContinuation())
    assert enter and enter.continuation
    assert enter.continuation.tool_seconds == (15 if budget else 0)
    if budget:
        # Expiry restricts the next model call to a terminal action.
        calls = iter((_query("first"), ToolCall("stop", "stop", {})))
    leave, _ = await run(False, enter.continuation)
    assert leave
    if budget:
        assert timeouts == [20, 5]
        assert "query_memory" not in requests[-1]
        calls = iter((ToolCall("stop", "new", {}),))
        await run(True, PlannerContinuation())
        assert timeouts[-1] == 20 and "query_memory" in requests[-1]
    else:
        assert leave.continuation
        await run(True, leave.continuation)
        assert not timeouts and "query_memory" in requests[-1]


@pytest.mark.asyncio
async def test_settled_transition_timeout_does_not_replay_or_omit_siblings() -> None:
    calls = (ToolCall("scroll_page", "page", {"direction": "older"}), _query("next"), _REPLY)
    activity = asyncio.Event()
    actions = []
    navigate = AsyncMock(return_value="旧页")

    async def hold(*args):
        await activity.wait()

    recorder = AsyncMock(side_effect=hold)
    result = await dispatch_planner_tools(
        OrganRequest("planner", "测试"),
        planner_tools(PlannerToolOptions(recall=True)) + navigation_tools((), lobby=False),
        AsyncMock(return_value=OrganResponse("planner", "", tool_calls=calls)),
        PlannerOperations(retrieve=AsyncMock()),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=0.01)),
        actions=actions,
        subagent_dispatch=SubagentDispatch(navigate=navigate, record_activity=recorder),
    )
    assert result == (None, None)
    navigate.assert_awaited_once()
    recorder.assert_awaited_once()
    assert [(a.action, a.status) for a in actions if a.status != "requested"] == [
        ("scroll_page", "completed"),
        ("query_memory", "not_run"),
        ("reply", "not_run"),
        ("planner", "failed"),
    ]


@pytest.mark.asyncio
async def test_tool_own_timeout_is_not_budget_expiry() -> None:
    async def call(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=(_query("query"),))

    async def retrieve(_words, _limit):
        raise TimeoutError("合成工具自身超时")

    actions: list[PlannerAction] = []
    activity = AsyncMock()
    timing = round_timing.RoundTiming(queued_at=round_timing.timing_now())
    with pytest.raises(TimeoutError, match="合成工具自身超时"):
        await dispatch_planner_tools(
            OrganRequest("planner", "合成来信"),
            planner_tools(PlannerToolOptions(recall=True)),
            call,
            PlannerOperations(retrieve=retrieve),
            policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=20)),
            actions=actions,
            subagent_dispatch=SubagentDispatch(record_activity=activity),
            tool_timing=timing,
        )
    assert actions[-1].reason == "查询失败"
    assert [action.status for action in actions] == ["requested", "failed"]
    [tool] = timing.tools_snapshot()
    assert tool["status"] == "failed"
    activity.assert_awaited_once_with("query_memory", "failed", ANY, ANY)


@pytest.mark.asyncio
async def test_tool_budget_makes_one_final_terminal_call(monkeypatch) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []
    responses = iter((_query("query"), _REPLY))

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(next(responses),))

    async def retrieve(_words, _limit):
        nonlocal now
        now += 2.0
        return "合成查询结果", None

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=1.0)),
    )
    assert plan is not None and plan.should_reply
    assert len(requests) == 2
    assert {tool.name for tool in requests[1].tools} == {"reply", "stop"}
    assert "工具时间预算已用完" in requests[1].prompt


@pytest.mark.asyncio
async def test_tool_budget_ignores_planner_model_time(monkeypatch) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        nonlocal now
        requests.append(request)
        if len(requests) == 1:
            now += 100.0
            return OrganResponse("planner", "", tool_calls=(_query("query"),))
        return OrganResponse("planner", "", tool_calls=(_REPLY,))

    async def retrieve(_words, _limit):
        nonlocal now
        now += 0.2
        return "合成查询结果", None

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=1.0)),
    )
    assert plan is not None and plan.should_reply
    assert len(requests) == 2
    assert "query_memory" in {tool.name for tool in requests[1].tools}
    assert "工具时间预算已用完" not in requests[1].prompt


@pytest.mark.asyncio
async def test_tool_budget_accumulates_only_tool_time(monkeypatch) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []
    responses = iter(((_query("first"), _query("second")), (_REPLY,)))

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    calls = 0

    async def retrieve(_words, _limit):
        nonlocal now, calls
        calls += 1
        now += 0.6
        if calls == 2:
            await asyncio.sleep(0.5)
        return "合成查询结果", None

    actions: list[PlannerAction] = []
    await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(max_calls_per_round=2, budget_seconds=1.0)
        ),
        actions=actions,
    )
    assert len(requests) == 2
    assert any(
        item.action == "query_memory"
        and item.status == "failed"
        and item.reason == "工具时间预算已用完"
        for item in actions
    )
    assert {tool.name for tool in requests[1].tools} == {"reply", "stop"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extra", "wait"),
    [(ToolCall("wait", "wait", {"seconds": 5}), 5), (ToolCall("stop", "stop", {}), 0)],
)
async def test_final_call_accepts_reply_with_extra_tools(monkeypatch, extra, wait) -> None:
    now = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    query = _query("query")
    reply_wait = (
        _REPLY,
        extra,
        query,
    )
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(
            "planner", "", tool_calls=(query,) if len(requests) == 1 else reply_wait
        )

    async def retrieve(_words, _limit):
        nonlocal now
        now += 2.0
        return "合成查询结果", None

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True, conversation_wait=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(budget_seconds=1.0, max_calls_per_round=4)
        ),
        actions=actions,
    )
    assert plan is not None and plan.should_reply
    assert plan.wait_seconds == wait
    assert any(item.action == extra.name and item.status == "completed" for item in actions)
    assert any(item.action == "query_memory" and item.status == "not_run" for item in actions)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "final_calls", [(), (ToolCall("wait", "wait", {"seconds": 5}), ToolCall("stop", "stop", {}))]
)
async def test_final_call_without_reply_stays_none(monkeypatch, final_calls, caplog) -> None:
    now = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        calls = (_query("query"),) if len(requests) == 1 else final_calls
        return OrganResponse("planner", "", tool_calls=calls)

    async def retrieve(_words, _limit):
        nonlocal now
        now += 2.0
        return "合成查询结果", None

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=1.0)),
        actions=actions,
    )
    assert plan is None
    assert actions[-1].reason == "工具请求无效或不止一个，未执行"
    assert ("返回了 2 个工具" if final_calls else "没有选择工具（可能只回了文字）") in caplog.text


@pytest.mark.asyncio
async def test_tool_budget_expiry_stops_remaining_queries_in_same_response(monkeypatch) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []
    responses = iter(
        (
            (_query("first", "first"), _query("second", "second")),
            (ToolCall("stop", "stop", {}),),
        )
    )
    retrieved: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(words, _limit):
        nonlocal now
        retrieved.extend(words)
        now += 2.0
        return "合成查询结果", None

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(max_calls_per_round=2, budget_seconds=1.0)
        ),
    )
    assert plan is not None and not plan.should_reply
    assert retrieved == ["first"]
    assert len(requests) == 2
    assert {tool.name for tool in requests[1].tools} == {"reply", "stop"}


@pytest.mark.asyncio
async def test_tool_budget_without_terminal_decision_returns_none(monkeypatch) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    requests: list[OrganRequest] = []
    responses = iter((_query("query"), _query("final-query")))

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(next(responses),))

    async def retrieve(_words, _limit):
        nonlocal now
        now += 2.0
        return "合成查询结果", None

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=1.0)),
    )
    assert plan is None
    assert len(requests) == 2
    assert {tool.name for tool in requests[1].tools} == {"reply", "stop"}


@pytest.mark.asyncio
async def test_bounded_tool_measurements_keep_queries_before_terminal_tool(monkeypatch):
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)
    responses = iter(
        (
            (_query("1", "木卫二"), _query("2", "土卫六")),
            (_REPLY, _query("3", "木星")),
        )
    )

    async def call(_request):
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(words, _limit):
        nonlocal now
        now += 0.375 if words == ("土卫六",) else 0.125
        assert timing.tools_snapshot()[-1]["status"] == "requested"
        return "不进调用清单的合成查询结果", words

    actions = []
    await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(2, 2, 4, 1)),
        actions=actions,
        tool_timing=timing,
    )
    snapshot = timing.tools_snapshot()
    assert [(item["action"], item["status"], item["duration_ms"]) for item in snapshot] == [
        ("query_memory", "completed", 125),
        ("query_memory", "completed", 375),
        ("query_memory", "completed", 125),
        ("reply", "completed", 0),
    ]
    completed = [item.to_metadata() for item in actions if item.status == "completed"]
    assert [item.get("duration_ms") for item in completed] == [125, 375, 125, 0]
    assert all(set(item) == {"action", "status", "reason", "duration_ms"} for item in snapshot)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invocation",
    [
        _query("query"),
        ToolCall("scroll_page", "scroll", {"direction": "older"}),
        ToolCall("qq_send_face", "face", {"face_id": 14}),
        _REPLY,
    ],
    ids=["recall", "navigation", "native", "monologue"],
)
async def test_cancelled_query_does_not_remain_requested(
    monkeypatch: pytest.MonkeyPatch, invocation: ToolCall
) -> None:
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)
    actions: list[PlannerAction] = []
    activity = AsyncMock()

    async def call(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=(invocation,))

    async def interrupt(*_args: object) -> Never:
        nonlocal now
        now += 0.5
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await dispatch_planner_tools(
            OrganRequest("planner", "合成来信"),
            planner_tools(PlannerToolOptions(recall=True, qq_conversation="private"))
            + navigation_tools((), lobby=False),
            call,
            PlannerOperations(retrieve=interrupt),
            policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=20)),
            actions=actions,
            subagent_dispatch=SubagentDispatch(
                navigate=interrupt, native=interrupt, record_activity=activity
            ),
            record_monologue=interrupt,
            tool_timing=timing,
        )
    [tool] = timing.tools_snapshot()
    assert (tool["action"], tool["status"], tool["duration_ms"]) == (
        invocation.name,
        "cancelled",
        500,
    )
    assert [(a.action, a.status) for a in actions] == [
        (invocation.name, "requested"),
        (invocation.name, "cancelled"),
    ]
    activity.assert_awaited_once_with(invocation.name, "cancelled", ANY, ANY)


@pytest.mark.asyncio
async def test_cancelled_activity_write_keeps_the_completed_tool() -> None:
    actions: list[PlannerAction] = []
    timing = round_timing.RoundTiming(queued_at=round_timing.timing_now())
    activity = AsyncMock(side_effect=asyncio.CancelledError)

    async def call(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=(_REPLY,))

    with pytest.raises(asyncio.CancelledError):
        await dispatch_planner_tools(
            OrganRequest("planner", "合成来信"),
            planner_tools(PlannerToolOptions()),
            call,
            PlannerOperations(retrieve=AsyncMock()),
            actions=actions,
            subagent_dispatch=SubagentDispatch(record_activity=activity),
            tool_timing=timing,
        )
    [tool] = timing.tools_snapshot()
    assert tool["status"] == "completed"
    assert [action.status for action in actions] == ["requested", "completed"]
    activity.assert_awaited_once_with("reply", "completed", ANY, ANY)


def test_planner_tool_loop_config_defaults_match_d158() -> None:
    assert PlannerToolLoopConfig() == PlannerToolLoopConfig(8, 4, 12, 2)


@pytest.mark.asyncio
async def test_revoked_during_first_query_discards_result_and_skips_write_and_reply() -> None:
    authorized = True
    requests: list[OrganRequest] = []
    writes: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(
            "planner",
            "",
            tool_calls=(
                _query("lookup"),
                ToolCall(
                    "chat_lookup", "write", {"operation": "create_reminder", "text": "合成提醒"}
                ),
                _REPLY,
            ),
        )

    async def retrieve(words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        nonlocal authorized
        authorized = False
        return "失权后不能回填的合成结果", words

    async def write(request: ChatRequest) -> str:
        writes.append(request.operation)
        return "已登记"

    actions = []
    plan, recalled = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True, chat_operations=("create_reminder",))),
        call,
        PlannerOperations(retrieve=retrieve, chat_lookup=write),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        still_authorized=lambda: authorized,
        actions=actions,
    )
    assert len(requests) == 1 and writes == []
    assert plan is None and recalled is None
    assert [(entry.action, entry.status) for entry in actions] == [
        ("query_memory", "requested"),
        ("query_memory", "rejected"),
    ]


def test_planner_tool_loop_config_accepts_explicit_limits() -> None:
    assert PlannerToolLoopConfig(3, 2, 5, 1) == PlannerToolLoopConfig(
        max_rounds=3,
        max_calls_per_round=2,
        max_total_calls=5,
        duplicate_call_limit=1,
    )


@pytest.mark.asyncio
async def test_multiple_query_tools_execute_in_order_and_share_one_exchange() -> None:
    requests: list[OrganRequest] = []
    results = iter(
        (
            (_query("first", "木卫二"), _query("second", "土卫六")),
            (_REPLY,),
        )
    )
    calls: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(results))

    async def retrieve(words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        calls.append(words[0])
        return f"结果:{words[0]}", words

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(4, 2, 4, 2)),
    )

    assert plan is not None and plan.should_reply
    assert calls == ["木卫二", "土卫六"]
    assert requests[1].tool_history[0].calls[0].call_id == "first"
    assert requests[1].tool_history[0].results[0].content == "结果:木卫二"
    assert requests[1].tool_history[0].calls[1].call_id == "second"
    assert requests[1].tool_history[0].results[1].content == "结果:土卫六"


@pytest.mark.asyncio
async def test_multiple_terminal_tools_only_first_terminal_wins() -> None:
    calls = 0

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse("planner", "", tool_calls=(_REPLY, ToolCall("stop", "stop", {})))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("终止工具后不应查询")

    actions = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(2, 4, 4, 2)),
        actions=actions,
    )

    assert calls == 1 and plan is not None and plan.should_reply
    assert [(item.action, item.status) for item in actions[-2:]] == [
        ("reply", "completed"),
        ("stop", "not_run"),
    ]


@pytest.mark.asyncio
async def test_total_call_limit_stops_without_fabricating_reply() -> None:
    async def call(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=(_query("only"),))

    async def retrieve(words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        return "结果", words

    actions = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(4, 1, 1, 2)),
        actions=actions,
    )

    assert plan is None
    assert actions[-1].reason == "规划工具循环达到调用上限"


@pytest.mark.asyncio
async def test_duplicate_call_limit_stops_repeated_query() -> None:
    calls = 0
    retrieved = 0

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse("planner", "", tool_calls=(_query(f"query-{calls}"),))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        nonlocal retrieved
        retrieved += 1
        return "结果", ("木卫二",)

    actions = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(4, 1, 4, 1)),
        actions=actions,
    )

    assert plan is None and calls == 2 and retrieved == 1
    assert actions[-1].status == "rejected"
    assert actions[-1].reason == "重复工具调用超过上限"


@pytest.mark.asyncio
async def test_tool_budget_zero_keeps_existing_loop() -> None:
    calls = 0

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse("planner", "", tool_calls=(_query(str(calls)),))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        return "结果", ("木卫二",)

    actions = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(2, 1, 8, 2, budget_seconds=0)
        ),
        actions=actions,
    )

    assert plan is None and calls == 2
    assert actions[-1].reason == "规划工具循环达到轮数上限"


@pytest.mark.asyncio
async def test_normalized_arguments_keep_order_and_termination() -> None:
    responses = iter(
        (
            (ToolCall("query_memory", "first", {"keywords": "木卫二"}),),
            (
                ToolCall(
                    "reply",
                    "reply",
                    {
                        "monologue": "我想回应",
                        "length": "short",
                        "thought": "内部草稿",
                    },
                ),
            ),
        )
    )
    calls: list[tuple[str, ...]] = []

    async def call(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        calls.append(words)
        return "结果", words

    actions = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(2, 1, 2, 2)),
        actions=actions,
    )
    assert calls == [("木卫二",)]
    assert plan is not None and plan.length is not None and plan.length.value == "短"
    assert [(item.action, item.status) for item in actions] == [
        ("query_memory", "requested"),
        ("query_memory", "completed"),
        ("reply", "requested"),
        ("reply", "completed"),
    ]


@pytest.mark.asyncio
async def test_duplicate_detection_uses_normalized_arguments() -> None:
    calls = 0
    retrieved = 0

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        arguments = {"keywords": ["木卫二"]} if calls == 1 else {"keywords": "木卫二"}
        return OrganResponse(
            "planner", "", tool_calls=(ToolCall("query_memory", f"query-{calls}", arguments),)
        )

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        nonlocal retrieved
        retrieved += 1
        return "结果", ("木卫二",)

    actions = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(4, 1, 4, 1)),
        actions=actions,
    )

    assert plan is None and calls == 2 and retrieved == 1
    assert actions[-1].reason == "重复工具调用超过上限"


@pytest.mark.asyncio
async def test_reply_after_platform_history_keeps_monologue_in_plan() -> None:
    responses = iter(
        (
            (ToolCall("read_platform_history", "history", {"limit": 2}),),
            (_REPLY,),
        )
    )
    history_queries: list[HistoryQuery] = []

    async def call(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("读取平台历史时不应查询记忆")

    async def read_history(query: HistoryQuery) -> str:
        history_queries.append(query)
        return "合成历史材料"

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(platform_history=True)),
        call,
        PlannerOperations(retrieve=retrieve, read_history=read_history),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(2, 1, 2, 2)),
        actions=actions,
    )

    assert len(history_queries) == 1
    assert plan is not None and plan.should_reply
    assert [(item.action, item.status) for item in actions] == [
        ("read_platform_history", "requested"),
        ("read_platform_history", "completed"),
        ("reply", "requested"),
        ("reply", "completed"),
    ]
    assert actions[-1].reason == "已选择回复"
    assert plan.monologue == "我想回应"
    assert plan.monologue not in str(actions[-1].to_metadata())


@pytest.mark.asyncio
async def test_validation_error_retries_without_leaking_input_and_succeeds() -> None:
    secret_text = "绝密私聊原文_不应出现"
    requests: list[OrganRequest] = []
    responses = iter(
        (
            (ToolCall("reply", "c1", {"length": "中等", "monologue": secret_text}),),
            (_REPLY,),
        )
    )

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("不应查询记忆")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
    )
    assert plan is not None and plan.should_reply
    assert len(requests) == 2
    feedback = requests[1].tool_history[0].results[0].content
    assert "length" in feedback
    assert secret_text not in feedback


@pytest.mark.asyncio
async def test_two_error_retries_succeed_on_third_attempt_and_three_fail() -> None:
    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("不应查询记忆")

    bad_1 = ToolCall("reply", "e1", {"length": "中等", "monologue": "秘密"})
    bad_2 = ToolCall("reply", "e2", {"length": "中等", "monologue": "我想回应"})
    ok_responses = iter(((bad_1,), (bad_2,), (_REPLY,)))

    async def call_ok(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=next(ok_responses))

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call_ok,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
    )
    assert plan is not None and plan.should_reply

    bad_3 = ToolCall(
        "reply",
        "f3",
        {"length": "invalid", "monologue": "我想回应"},
    )
    fail_responses = iter(((bad_1,), (bad_2,), (bad_3,)))

    async def call_fail(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", tool_calls=next(fail_responses))

    actions: list[PlannerAction] = []
    failed_plan, failed_recalled = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call_fail,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        actions=actions,
    )
    assert failed_plan is None and failed_recalled is None
    assert actions[-1].status == "rejected"
    assert actions[-1].reason.startswith("工具参数无效：")


async def _check_duplicate_budget(invalid, corrected, rejection, success):
    calls = 0
    actions: list[PlannerAction] = []

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        arguments = corrected if calls == 3 and success else invalid
        return OrganResponse("planner", "", tool_calls=(ToolCall("reply", str(calls), arguments),))

    async def retrieve(_words, _limit):
        pytest.fail("回复无需查询记忆")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(target_record_ids=(1,))),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(duplicate_call_limit=2)),
        actions=actions,
    )
    assert calls == 3
    if success:
        assert plan is not None and plan.should_reply
    else:
        assert plan is None and actions[-1].reason == rejection


@pytest.mark.asyncio
@pytest.mark.parametrize("success", [False, True])
async def test_validation_failures_do_not_consume_duplicate_budget(success: bool) -> None:
    valid = {"target_record_id": 1, "monologue": "方向"}
    await _check_duplicate_budget(
        {**valid, "length": "中等"}, valid, "工具参数无效：length", success
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("success", [False, True])
async def test_semantic_failures_do_not_consume_duplicate_budget(success: bool) -> None:
    valid = {"target_record_id": 1, "monologue": "方向"}
    await _check_duplicate_budget(
        {**valid, "target_record_id": 999}, valid, "工具参数不能形成有效建议", success
    )


@pytest.mark.asyncio
async def test_semantic_failure_retries_and_succeeds() -> None:
    requests: list[OrganRequest] = []
    responses = iter(
        (
            (
                ToolCall(
                    "reply",
                    "bad-target",
                    {"monologue": "我想回应", "target_record_id": 999},
                ),
            ),
            (
                ToolCall(
                    "reply",
                    "good-target",
                    {"monologue": "我想回应", "target_record_id": 1},
                ),
            ),
        )
    )

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("不应查询记忆")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(target_record_ids=(1,))),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
    )
    assert plan is not None and plan.target_record_id == 1
    assert len(requests) == 2
    assert "参数组合不合法" in requests[1].tool_history[0].results[0].content


@pytest.mark.asyncio
async def test_planner_logs_invalid_context(caplog) -> None:
    async def invalid(_request):
        return OrganResponse("planner", "", metadata={"tool_calls_invalid": True})

    async def retrieve(_words, _limit):
        pytest.fail("未执行查询")

    with caplog.at_level(logging.WARNING, logger="aureus.heartbeat.planner_tools"):
        plan, _ = await dispatch_planner_tools(
            OrganRequest("planner", "合成来信"),
            planner_tools(),
            invalid,
            PlannerOperations(retrieve=retrieve),
            policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        )
    assert plan is None
    assert "轮次=0 最终调用=False 已重试=0" in caplog.text


@pytest.mark.asyncio
async def test_tool_calls_invalid_retries_within_budget_and_terminates_when_exhausted() -> None:
    requests: list[OrganRequest] = []
    ok_responses = iter(
        (
            OrganResponse("planner", "", metadata={"tool_calls_invalid": True}, tool_calls=()),
            OrganResponse("planner", "", tool_calls=(_REPLY,)),
        )
    )

    async def call_ok(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return next(ok_responses)

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("不应查询记忆")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call_ok,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
    )
    assert plan is not None and plan.should_reply
    assert "工具调用格式无效" in requests[1].prompt

    actions: list[PlannerAction] = []

    async def call_always_invalid(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("planner", "", metadata={"tool_calls_invalid": True}, tool_calls=())

    failed_plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call_always_invalid,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        actions=actions,
    )
    assert failed_plan is None
    assert actions[-1].reason == "工具请求无效或不止一个，未执行"


@pytest.mark.asyncio
async def test_disabled_tool_with_valid_call_id_retries_then_succeeds() -> None:
    requests: list[OrganRequest] = []
    responses = iter(
        (
            (ToolCall("query_memory", "disabled-1", {"keywords": ["木卫二"]}),),
            (_REPLY,),
        )
    )

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("未启用工具不应执行")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=False)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
    )
    assert plan is not None and plan.should_reply
    assert "未启用" in requests[1].tool_history[0].results[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize("with_continuation", [False, True])
async def test_batch_with_invalid_then_valid_query_keeps_paired_exchange(
    with_continuation: bool,
) -> None:
    requests: list[OrganRequest] = []
    reply = ToolCall("reply", "reply", {**_REPLY.arguments, "after_reply": "continue"})
    responses = iter(
        (
            (
                ToolCall("query_memory", "bad-q", {"keywords": ["短"]}),
                _query("good-q", "木卫二"),
            ),
            (reply if with_continuation else _REPLY,),
        )
    )

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(words: tuple[str, ...], _limit: int | None) -> tuple[str, tuple[str, ...]]:
        return "记忆结果", words

    plan, recalled = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True, viewport_enabled=with_continuation)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        subagent_dispatch=SubagentDispatch(continuation=PlannerContinuation())
        if with_continuation
        else None,
    )
    assert plan is not None and plan.should_reply
    assert recalled == (("木卫二",),)
    exchange = requests[1].tool_history[0]
    assert [c.call_id for c in exchange.calls] == ["bad-q", "good-q"]
    assert [r.call_id for r in exchange.results] == ["bad-q", "good-q"]
    assert exchange.results[1].content == "记忆结果"
    if with_continuation:
        continuation = plan.continuation
        assert continuation is not None
        assert (continuation.rounds, continuation.calls, continuation.retries) == (2, 3, 1)
        assert continuation.used_ids == {"bad-q", "good-q", "reply"}
        assert continuation.history[0] == exchange
        assert continuation.history[1].calls == (reply,)
    else:
        assert plan.continuation is None


_FACE = ToolCall("qq_send_face", "face", {"face_id": 14})


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [False, True])
async def test_dispatched_action_is_not_replayed_after_late_cancellation(timeout: bool) -> None:
    actions: list[PlannerAction] = []
    timing = round_timing.RoundTiming(queued_at=round_timing.timing_now())
    recording = asyncio.Event()
    native = AsyncMock(return_value=QQNativeResult("completed", "已发送"))
    call = AsyncMock(return_value=OrganResponse("planner", "", tool_calls=(_FACE, _REPLY)))

    async def hold(*_args: str) -> None:
        recording.set()
        await asyncio.Event().wait()

    activity = AsyncMock(side_effect=hold)
    task = asyncio.create_task(
        dispatch_planner_tools(
            OrganRequest("planner", "新窗口"),
            planner_tools(PlannerToolOptions(qq_conversation="private")),
            call,
            PlannerOperations(retrieve=AsyncMock()),
            policy=PlannerExecutionPolicy(
                loop_config=PlannerToolLoopConfig(budget_seconds=0.05 if timeout else 10)
            ),
            actions=actions,
            tool_timing=timing,
            subagent_dispatch=SubagentDispatch(native=native, record_activity=activity),
        )
    )
    await asyncio.wait_for(recording.wait(), timeout=2)
    if timeout:
        assert await task == (None, None)
        assert [(a.action, a.status) for a in actions[2:]] == [
            ("reply", "not_run"),
            ("planner", "failed"),
        ]
    else:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    call.assert_awaited_once()
    native.assert_awaited_once()
    activity.assert_awaited_once_with("qq_send_face", "completed", ANY, ANY)
    assert [a.status for a in actions if a.action == "qq_send_face"] == ["requested", "completed"]
    assert [
        row["status"] for row in timing.tools_snapshot() if row["action"] == "qq_send_face"
    ] == ["completed"]


@pytest.mark.asyncio
async def test_native_effect_and_cost_survive_screen_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    effects: list[QQNativeRequest] = []
    requests: list[OrganRequest] = []
    actions: list[PlannerAction] = []
    responses = iter(((_FACE, ToolCall("leave_conversation", "leave", {})), (_FACE,)))

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def native(request: QQNativeRequest) -> QQNativeResult:
        nonlocal now
        now += 2
        effects.append(request)
        return QQNativeResult("completed", "已发送")

    async def run(carry: PlannerContinuation) -> tuple[Plan | None, tuple[object, ...] | None]:
        return await dispatch_planner_tools(
            OrganRequest("planner", "会话"),
            planner_tools(PlannerToolOptions(qq_conversation="private"))
            + navigation_tools((), lobby=False),
            call,
            PlannerOperations(retrieve=AsyncMock()),
            policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(budget_seconds=20)),
            actions=actions,
            subagent_dispatch=SubagentDispatch(
                native=native,
                navigate=AsyncMock(return_value=Plan(False, "", None, "切换")),
                continuation=carry,
                screen="下一页",
            ),
        )

    plan, _ = await run(PlannerContinuation(rounds=1, calls=1, retries=1, tool_seconds=3))
    assert plan and plan.continuation
    carry = plan.continuation
    assert (carry.rounds, carry.calls, carry.retries, carry.tool_seconds) == (2, 3, 1, 5)
    assert carry.used_ids == {"face", "leave"} and sum(dict(carry.call_counts).values()) == 2
    assert await run(carry) == (None, None)
    [exchange] = requests[1].tool_history
    assert (
        [c.call_id for c in exchange.calls]
        == [r.call_id for r in exchange.results]
        == ["face", "leave"]
    )
    assert exchange.results[0].content == "已发送" and exchange.results[1].content.endswith(
        "下一页"
    )
    assert len(effects) == 1 and len(requests) == 2
    assert actions[-1].status == "rejected" and "编号无效" in actions[-1].reason
