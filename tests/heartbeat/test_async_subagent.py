"""高级子代理与终止工具共享同一轮规划。"""

import json

import pytest

from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    SubagentRequest,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.round_timing import RoundTiming
from aureus.organs import OrganRequest, OrganResponse, ToolCall

_FIRST = ToolCall("subagent", "first", {"task": "查A"})
_SECOND = ToolCall("subagent", "second", {"task": "查B"})
_REPLY = ToolCall(
    "reply",
    "reply",
    {
        "monologue": "我先说一声。",
        "followup_seconds": 20,
    },
)
_WAIT = ToolCall("wait", "wait", {"seconds": 60})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("calls", "tasks", "reply", "wait"),
    [
        ((_FIRST, _SECOND, _REPLY, _WAIT), ["查A", "查B"], True, 60),
        ((_REPLY, _FIRST), ["查A"], True, 0),
        ((_WAIT, _FIRST, _REPLY), ["查A"], True, 60),
        ((_WAIT, _FIRST), ["查A"], False, 60),
    ],
)
async def test_dispatch_subagents_and_reply_wait_in_one_round(
    calls: tuple[ToolCall, ...], tasks: list[str], reply: bool, wait: int
) -> None:
    spawned: list[str] = []
    actions: list[PlannerAction] = []
    timing = RoundTiming(queued_at=0)

    async def call(request: OrganRequest) -> OrganResponse:
        assert not request.tool_history
        return OrganResponse("planner", "", tool_calls=calls)

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("不应调用记忆检索")

    def spawn(task: SubagentRequest) -> str:
        spawned.append(task.task)
        return json.dumps({"task_id": f"sa-{len(spawned)}", "status": "running"})

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "测试消息"),
        planner_tools(PlannerToolOptions(subagent=True, subagent_async=True, chat_rechecks=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(stay_in_conversation=True)),
        actions=actions,
        tool_timing=timing,
        subagent_dispatch=SubagentDispatch(spawn=spawn),
    )

    assert spawned == tasks
    assert plan is not None and plan.should_reply == reply and plan.wait_seconds == wait
    assert plan.followup_seconds == (20 if reply and not wait else 0)
    if reply and wait:
        assert plan.stay_in_conversation is True
    terminal_names = [name for name, used in (("reply", reply), ("wait", wait)) if used]
    names = ["subagent"] * len(tasks) + terminal_names
    assert [item.action for item in actions if item.status == "completed"] == names
    assert [item["status"] for item in timing.tools_snapshot()] == ["completed"] * len(calls)
