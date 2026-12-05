"""Planner 工具循环的有界行为（D158）。"""

import asyncio

import pytest

from aureus.heartbeat import round_timing
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.platform_history import HistoryQuery
from aureus.organs import OrganRequest, OrganResponse, ToolCall


def _query(call_id: str, word: str = "木卫二") -> ToolCall:
    return ToolCall("query_memory", call_id, {"keywords": [word]})


_REPLY = ToolCall("reply", "reply", {"addressed_to_me": "yes", "monologue": "我想回应"})


@pytest.mark.asyncio
async def test_bounded_tool_measurements_keep_each_query_and_no_time_for_skipped(monkeypatch):
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)
    responses = iter(((_query("1", "木卫二"), _query("2", "土卫六")), (_REPLY, _query("3"))))

    async def call(_request):
        return OrganResponse("planner", "", tool_calls=next(responses))

    async def retrieve(words, _limit):
        nonlocal now
        now += 0.125 if words == ("木卫二",) else 0.375
        assert timing.tools_snapshot()[-1]["status"] == "requested"
        return "不进调用清单的合成查询结果", words

    actions = []
    await dispatch_planner_tools(
        OrganRequest("planner", "合成来信"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        retrieve,
        loop_config=PlannerToolLoopConfig(2, 2, 4, 1),
        actions=actions,
        tool_timing=timing,
    )
    snapshot = timing.tools_snapshot()
    assert [(item["action"], item["status"], item["duration_ms"]) for item in snapshot] == [
        ("query_memory", "completed", 125),
        ("query_memory", "completed", 375),
        ("reply", "completed", 0),
        ("query_memory", "not_run", None),
    ]
    completed = [item.to_metadata() for item in actions if item.status == "completed"]
    assert [item.get("duration_ms") for item in completed] == [125, 375, 0]
    assert all(set(item) == {"action", "status", "reason", "duration_ms"} for item in snapshot)


@pytest.mark.asyncio
async def test_cancelled_query_does_not_remain_requested(monkeypatch):
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)

    async def call(_request):
        return OrganResponse("planner", "", tool_calls=(_query("query"),))

    async def retrieve(_words, _limit):
        nonlocal now
        now += 0.5
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await dispatch_planner_tools(
            OrganRequest("planner", "合成来信"),
            planner_tools(PlannerToolOptions(recall=True)),
            call,
            retrieve,
            loop_config=PlannerToolLoopConfig(),
            tool_timing=timing,
        )
    [tool] = timing.tools_snapshot()
    assert (tool["status"], tool["duration_ms"]) == ("failed", 500)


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
        retrieve,
        chat_lookup=write,
        still_authorized=lambda: authorized,
        loop_config=PlannerToolLoopConfig(),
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
        retrieve,
        loop_config=PlannerToolLoopConfig(4, 2, 4, 2),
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
        retrieve,
        actions=actions,
        loop_config=PlannerToolLoopConfig(2, 4, 4, 2),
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
        retrieve,
        actions=actions,
        loop_config=PlannerToolLoopConfig(4, 1, 1, 2),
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
        retrieve,
        actions=actions,
        loop_config=PlannerToolLoopConfig(4, 1, 4, 1),
    )

    assert plan is None and calls == 2 and retrieved == 1
    assert actions[-1].status == "rejected"
    assert actions[-1].reason == "重复工具调用超过上限"


@pytest.mark.asyncio
async def test_max_rounds_exhausted_stops_without_reply() -> None:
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
        retrieve,
        actions=actions,
        loop_config=PlannerToolLoopConfig(2, 1, 8, 2),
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
                        "addressed_to_me": "是",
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
        retrieve,
        actions=actions,
        loop_config=PlannerToolLoopConfig(2, 1, 2, 2),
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
        retrieve,
        actions=actions,
        loop_config=PlannerToolLoopConfig(4, 1, 4, 1),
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
        retrieve,
        read_history=read_history,
        actions=actions,
        loop_config=PlannerToolLoopConfig(2, 1, 2, 2),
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
