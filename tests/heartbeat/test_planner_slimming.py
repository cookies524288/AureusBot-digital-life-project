"""D297 工具上下文按轮次瘦身。"""

import json
from datetime import UTC
from itertools import pairwise

import pytest

from aureus.heartbeat.context import build_plan_prompt
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig, estimate_tokens
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.organs.llm_tools import encode_tool_history
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_judging_flow import NOW


async def _dispatch(calls, *, options, settings=None, result="结果"):
    requests = []
    steps = iter(calls)

    async def planner(request):
        requests.append(request)
        args = next(steps)
        return OrganResponse("planner", "", tool_calls=(ToolCall(*args),))

    async def retrieve(words, _limit):
        return result, words

    async def read_history(_query):
        return result

    await dispatch_planner_tools(
        OrganRequest("planner", "输入"),
        planner_tools(options, slimming=True),
        planner,
        PlannerOperations(retrieve=retrieve, read_history=read_history),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(max_rounds=12),
            slimming=settings or PlannerSlimmingConfig(),
        ),
    )
    return requests


@pytest.mark.asyncio
@pytest.mark.parametrize("subagent", [False, True])
async def test_large_tool_output_spills_to_store_and_reads_via_handle(subagent: bool) -> None:
    options = PlannerToolOptions(recall=True, subagent=subagent)
    content = "短文" * 700
    requests = await _dispatch(
        [
            ("query_memory", "query", {"keywords": ["测试"]}),
            ("read_tool_result", "page", {"result_id": "result-1", "offset": 990, "limit": 20}),
            ("read_tool_result", "invalid", {"result_id": "result-1", "offset": 1800}),
            ("stop", "stop", {}),
        ],
        options=options,
        result=content,
    )
    [preview] = requests[1].tool_history[0].results
    value = json.loads(preview.content)
    assert value == {"result_id": "result-1", "total_chars": 1400, "preview": content[:1000]}
    [page] = requests[2].tool_history[-1].results
    assert json.loads(page.content)["content"] == content[990:1010]
    assert "超出结果范围" in requests[3].tool_history[-1].results[0].content
    next_round = await _dispatch(
        [
            ("read_tool_result", "invalid", {"result_id": "result-1"}),
            ("stop", "stop", {}),
        ],
        options=options,
    )
    assert "找不到本轮工具结果句柄" in next_round[1].tool_history[0].results[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize("subagent", [False, True])
async def test_meme_read_is_visible_without_search_or_memory_recall(subagent: bool) -> None:
    [request] = await _dispatch(
        [("stop", "done", {})],
        options=PlannerToolOptions(
            query_meme=True, target_record_ids=(1,), subagent=subagent, chat_operations=("meme",)
        ),
    )
    names = {tool.name for tool in request.tools}
    assert {"query_meme", "read_tool_result"} <= names
    assert not {"query_memory", "chat_lookup"} & names


@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("recall", [False, True])
def test_delegate_catalog_exposes_paging_only_for_parent_queries(
    background: bool, recall: bool
) -> None:
    options = PlannerToolOptions(subagent=True, subagent_async=background, recall=recall)
    names = {tool.name for tool in planner_tools(options, slimming=True)}
    assert ("read_tool_result" in names) is (background or recall)
    assert "tool_search" not in names
    assert "read_tool_result" not in {tool.name for tool in planner_tools(options)}


@pytest.mark.asyncio
async def test_micro_compaction_preserves_prefix_before_threshold_and_folds_batch_at_threshold():
    requests = await _dispatch(
        [
            *(("query_memory", str(index), {"keywords": [f"词项{index}"]}) for index in range(6)),
            ("stop", "stop", {}),
        ],
        options=PlannerToolOptions(recall=True),
        result="长" * 1300,
    )
    encoded = [json.dumps(encode_tool_history(request.tool_history)) for request in requests]
    for earlier, later in pairwise(encoded[1:5]):
        assert later.startswith(earlier[:-1])
    compacted = requests[5].tool_history
    assert len(compacted) == 5
    assert all("已归档" in exchange.results[0].content for exchange in compacted[:2])
    assert compacted[2:4] == requests[4].tool_history[2:4]
    assert requests[6].tool_history[:5] == compacted


@pytest.mark.asyncio
@pytest.mark.parametrize("page_limit", [100, 2500])
async def test_micro_compaction_counts_only_visible_results_at_fourth_step(page_limit: int) -> None:
    content = "预览" * 6000 + "归档后仍能读到这一段。"
    threshold = 5000
    assert len(content) > threshold
    calls = [
        *(("query_memory", f"query-{step}", {"keywords": [f"词项{step}"]}) for step in (1, 2, 3)),
        (
            "read_tool_result",
            "page",
            {"result_id": "result-1", "offset": 1000, "limit": page_limit},
        ),
        ("read_tool_result", "tail", {"result_id": "result-1", "offset": 12000, "limit": 20}),
        ("query_memory", "query-6", {"keywords": ["词项六"]}),
        ("stop", "stop", {}),
    ]
    options = PlannerToolOptions(recall=True)
    unchanged = await _dispatch(
        calls, options=options, result=content, settings=PlannerSlimmingConfig(compact=False)
    )
    requests = await _dispatch(calls, options=options, result=content)

    def wire(history):
        return json.dumps(encode_tool_history(history), ensure_ascii=False).encode("utf-8")

    for earlier, later in pairwise(requests[:4]):
        size = len(earlier.tool_history)
        assert wire(later.tool_history[:size]) == wire(earlier.tool_history)
    assert wire(requests[3].tool_history) == wire(unchanged[3].tool_history)

    original = unchanged[4].tool_history
    compacted = requests[4].tool_history
    visible_chars = sum(len(result.content) for exchange in original for result in exchange.results)
    if page_limit == 100:
        assert visible_chars < threshold
        assert wire(compacted) == wire(original)
        return

    assert visible_chars >= threshold
    assert len(compacted) == 4
    assert "已归档；result_id=result-1" in compacted[0].results[0].content
    assert wire(compacted[1:]) == wire(original[1:])
    return_page = json.loads(requests[5].tool_history[-1].results[0].content)
    assert return_page["content"] == content[12000:]
    for request in requests[5:]:
        assert wire(request.tool_history[:4]) == wire(compacted)
    assert wire(requests[6].tool_history[4:]) == wire(unchanged[6].tool_history[4:])


@pytest.mark.asyncio
async def test_deferred_tools_hidden_until_tool_search_and_retracted_after_turn():
    options = PlannerToolOptions(platform_history=True)
    requests = await _dispatch(
        [
            ("tool_search", "find", {"query": "旧消息"}),
            ("read_platform_history", "read", {}),
            ("stop", "stop", {}),
        ],
        options=options,
    )
    names = [{tool.name for tool in request.tools} for request in requests]
    assert "read_platform_history" not in names[0]
    assert "read_platform_history" in names[1]
    assert requests[2].tool_history[-1].results[0].content == "结果"
    [fresh] = await _dispatch([("stop", "stop", {})], options=options)
    assert {tool.name for tool in fresh.tools} == names[0]


@pytest.mark.asyncio
async def test_calling_deferred_tool_with_bad_args_prompts_tool_search():
    requests = await _dispatch(
        [
            ("read_platform_history", "bad", {"limit": "不合法"}),
            ("read_platform_history", "known", {}),
            ("stop", "stop", {}),
        ],
        options=PlannerToolOptions(platform_history=True),
    )
    assert "请先调用 tool_search" in requests[1].tool_history[-1].results[0].content
    assert requests[2].tool_history[-1].results[0].content == "结果"


def test_context_token_budget_trims_oldest_while_keeping_trigger_messages():
    def record(number, content):
        return TimelineRecord(
            id=number,
            timestamp=NOW,
            actor_type=ActorType.USER,
            event_type="message",
            content=content,
            visibility=VisibilityScope.USER_ONLY,
        )

    history = [record(1, "很旧" * 1000), record(2, "最近第一"), record(3, "最近第二")]
    message = [record(4, "本次触发")]
    prompt = build_plan_prompt(history, message, "用户", UTC, context_max_tokens=120)
    assert "很旧" not in prompt
    assert all(text in prompt for text in ("最近第一", "最近第二", "本次触发"))
    assert estimate_tokens("abcd四字") == 4
