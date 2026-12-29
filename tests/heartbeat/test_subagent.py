"""子代理和主规划器使用不同工具历史。"""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pytest

from aureus.actions.search import SearchResult
from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    SubagentRequest,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.subagent import SubagentConfig, SubagentRunner, SubagentWeb
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.organs.context_window import ContextAllowance
from aureus.safety import EmergencyStop, PermissionChecker


@pytest.mark.asyncio
async def test_subagent_only_returns_summary_to_parent(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 7, tzinfo=UTC))
    child_requests = []
    main_requests = []

    class Search:
        async def search(self, query: str, limit: int) -> list[SearchResult]:
            assert (query, limit) == ("公开资料", 5)
            return [SearchResult("查证资料", "https://example.com", "原始网页摘要")]

    web = SubagentWeb(PermissionChecker(EmergencyStop(tmp_path / "halt", clock)), Search(), None)

    async def lookup(words: tuple[str, ...], limit: int | None) -> tuple[str, str]:
        assert words == ("草稿",)
        return "只在子代理可见的原始材料" + "x" * 1400, "记忆编号"

    async def child(request: OrganRequest) -> OrganResponse:
        child_requests.append(request)
        assert request.organ_id == "summarizer"
        assert not {"reply", "wait", "subagent"} & {tool.name for tool in request.tools}
        if not request.tool_history:
            return OrganResponse(
                "summarizer",
                "",
                tool_calls=(ToolCall("query_memory", "query", {"keywords": ["草稿"]}),),
            )
        assert "只在子代理可见的原始材料" in request.tool_history[0].results[0].content
        assert "result-1" in request.tool_history[0].results[0].content
        if len(request.tool_history) == 1:
            return OrganResponse(
                "summarizer", "", tool_calls=(ToolCall("web_search", "web", {"query": "公开资料"}),)
            )
        assert "原始网页摘要" in request.tool_history[1].results[0].content
        return OrganResponse(
            "summarizer",
            "",
            tool_calls=(ToolCall("finish_subagent", "finish", {"summary": "精简结论"}),),
        )

    async def main(request: OrganRequest) -> OrganResponse:
        main_requests.append(request)
        assert {tool.name for tool in request.tools} == {
            "reply",
            "stop",
            "query_memory",
            "subagent",
            "read_tool_result",
        }
        if not request.tool_history:
            return OrganResponse(
                "planner", "", tool_calls=(ToolCall("subagent", "delegate", {"task": "查询草稿"}),)
            )
        exchange = request.tool_history[0]
        assert [call.name for call in exchange.calls] == ["subagent"]
        assert "精简结论" in exchange.results[0].content
        assert "只在子代理可见的原始材料" not in exchange.results[0].content
        assert "原始网页摘要" not in exchange.results[0].content
        if len(request.tool_history) == 1:
            page = ToolCall("read_tool_result", "page", {"result_id": "result-1"})
            return OrganResponse("planner", "", tool_calls=(page,))
        assert "找不到本轮工具结果句柄" in request.tool_history[-1].results[0].content
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "stop", {}),))

    runner = SubagentRunner[str](
        SubagentConfig.from_planner(HeartbeatConfig(planner_subagent_organ="summarizer")),
        clock,
        child,
        web,
    )
    parent = OrganRequest("planner", "当前来信")
    old_tools = planner_tools(PlannerToolOptions(recall=True, memos=True), slimming=True)
    assert {"query_memory", "manage_memos"} <= {tool.name for tool in old_tools}
    child_tools = runner.describe_tools(old_tools)
    assert {"query_memory", "manage_memos"} <= {
        tool.name for tool in child_tools if tool.category == "memory"
    }
    assert "manage_open_loops" not in {tool.name for tool in child_tools}
    new_tools = planner_tools(PlannerToolOptions(recall=True, subagent=True), slimming=True)

    async def run_subagent(task):
        return await runner.run(
            task,
            parent,
            old_tools,
            partial(dispatch_planner_tools, operations=PlannerOperations(retrieve=lookup)),
            lambda: True,
        )

    plan, recalled = await dispatch_planner_tools(
        parent,
        new_tools,
        main,
        PlannerOperations(retrieve=lookup),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(),
            slimming=PlannerSlimmingConfig(),
            with_monologue=False,
        ),
        subagent_dispatch=SubagentDispatch(run=run_subagent),
    )
    assert plan is not None and not plan.should_reply
    assert recalled == ("记忆编号",)
    assert len(main_requests) == 3
    assert len(child_requests) == 3
    assert child_requests[0].preceding_messages == ()
    assert child_requests[0].prompt != parent.prompt


@pytest.mark.asyncio
async def test_delegate_uses_new_route_limits_between_tools_and_keeps_evidence() -> None:
    allowances = {"delegate": ContextAllowance(32000, 32000)}
    config = HeartbeatConfig(planner_subagent_organ="delegate", tool_result_preview_chars=4000)
    clock = ManualClock(datetime(2026, 12, 7, tzinfo=UTC))
    requests: list[OrganRequest] = []

    async def lookup(_words: tuple[str, ...], _limit: int | None) -> tuple[str, None]:
        allowances["delegate"] = ContextAllowance(2500, 2500)
        return "原" * 3500, None

    async def child(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        if not request.tool_history:
            tool = ToolCall("query_memory", "q", {"keywords": ["约定"]})
        elif len(request.tool_history) == 1:
            preview = json.loads(request.tool_history[0].results[0].content)
            allowances["delegate"] = ContextAllowance(32000, 32000)
            tool = ToolCall(
                "read_tool_result",
                "read",
                {
                    "result_id": preview["result_id"],
                    "offset": preview["next_offset"],
                    "limit": 200,
                },
            )
        else:
            return OrganResponse("delegate", "已读")
        return OrganResponse("delegate", "", tool_calls=(tool,))

    runner = SubagentRunner[None](SubagentConfig.from_planner(config, allowances), clock, child)
    result = await runner.run(
        SubagentRequest("核实约定"),
        OrganRequest("planner", "父级"),
        planner_tools(PlannerToolOptions(recall=True), slimming=True),
        partial(dispatch_planner_tools, operations=PlannerOperations(retrieve=lookup)),
        lambda: True,
    )
    assert result.status == "completed" and len(requests) == 3
    assert PlannerBudget(2500, None).estimate(requests[1]) <= 2500
    assert requests[2].tool_history[0].results[0].content == "原" * 3500
    assert "原" * 200 in requests[2].tool_history[1].results[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize("revoked", [False, True])
async def test_subagent_reports_timeout_or_revoked_scope(revoked: bool) -> None:
    clock = ManualClock(datetime(2026, 12, 7, tzinfo=UTC))
    config = SubagentConfig.from_planner(HeartbeatConfig())
    assert config.organ_id == "planner"
    authorized = True

    async def child(request: OrganRequest) -> OrganResponse:
        nonlocal authorized
        assert not {"web_search", "web_read"} & {tool.name for tool in request.tools}
        if revoked:
            authorized = False
        else:
            await asyncio.Event().wait()
        return OrganResponse("planner", "撤权后的材料")

    async def lookup(words: tuple[str, ...], limit: int | None) -> None:
        return None

    runner = SubagentRunner[str](replace(config, timeout_seconds=0.01), clock, child)
    result = await runner.run(
        SubagentRequest("整理资料"),
        OrganRequest("planner", "独立请求"),
        (),
        partial(dispatch_planner_tools, operations=PlannerOperations(retrieve=lookup)),
        lambda: authorized,
    )
    assert result.status == ("cancelled" if revoked else "timeout")
    assert "撤权后的材料" not in result.summary
    assert result.tool_calls == 0
