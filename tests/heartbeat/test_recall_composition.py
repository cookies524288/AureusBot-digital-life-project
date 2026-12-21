"""D172 explicit recall, D402 natural recall and D454 packing in the same turn."""

from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.safety import CallRejectedError
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    "mode",
    [
        "empty",
        "mixed",
        "overlap",
        "withdraw",
        "unavailable",
        "expired",
        "denied",
        "error",
        "disabled",
    ],
)
async def test_empty_query_preserves_memory(
    env: MemoryEnv, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    natural = "蓝湾的日出记录"
    other = "红岩旧地图"
    both = "蓝湾和红岩的行程"
    automatic, explicit, common = [
        MemorySource("test", "memory", "paragraphs", (i,)) for i in range(3)
    ]
    env.index.publish(
        [
            HistoricalMemory(automatic, natural, valid_to=env.clock.now() + timedelta(seconds=1)),
            HistoricalMemory(explicit, other),
            *([HistoricalMemory(common, both)] if mode == "overlap" else []),
        ]
    )
    rig = env.build(MemoryConfig(knowledge_vector_enabled=False, recall_enabled=mode != "disabled"))
    env.organs.keywords = ["红岩"] if mode in {"overlap", "mixed", "unavailable"} else ["星图"]
    if mode == "unavailable":
        service = rig._conversation.recall
        retrieve = service._retrieve

        async def revoke(*args: Any, **kwargs: Any) -> list[MemoryHit] | None:
            hits = await retrieve(*args, **kwargs)
            if kwargs.get("explicit"):
                assert env.index.set_resources_removed([("history", 2)], True)
            return hits

        monkeypatch.setattr(service, "_retrieve", revoke)
    search = env.index.search

    def lookup(*args: Any, **kwargs: Any) -> list[MemoryHit]:
        if mode == "error" and args[0] == ("星图",):
            raise OSError("synthetic transport error")
        return search(*args, **kwargs)

    monkeypatch.setattr(env.index, "search", lookup)
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if mode == "denied" and request.tool_history:
            raise CallRejectedError(request.organ_id, "synthetic denial")
        result = await answer(request)
        if request.tool_history:
            if mode == "withdraw":
                assert env.index.set_resources_removed([("history", 1)], True)
            elif mode == "expired":
                env.clock.advance(timedelta(seconds=1))
        return result

    env.organs.call = call
    await env.exchange(rig, content="还记得蓝湾吗？")
    first = env.organs.requests[0]
    assert (natural in dialogue_text(first)) is (mode != "disabled")
    if mode == "disabled":
        assert "query_memory" not in {tool.name for tool in first.tools}
        assert not env.index.searches
        return
    if mode in {"withdraw", "expired", "denied", "error"}:
        assert all(r.context["task"] != "reply" for r in env.organs.requests)
        assert ("来源已变化" in rig._conversation.recall.describe_recall()) is (
            mode in {"withdraw", "expired"}
        )
        assert rig._conversation.recall.status.query_failed is (mode == "error")
        return
    _, continued, reply = env.organs.requests
    query = continued.tool_history[0].results[0].content
    text = dialogue_text(reply)
    assert text.count(natural) == 1
    if mode == "unavailable":
        assert "来源已变化" in query and "没有找到" not in query
        assert other not in text and "来源已变化" in rig._conversation.recall.describe_recall()
    elif mode == "empty":
        assert "命中：0 条" in query and other not in text
    else:
        assert other in query and text.index(other) < text.index(natural)
        assert text.count(both) == int(mode == "overlap")
    record = env.records("message")[-1]
    assert record.metadata["recall_source_keys"][-1] == automatic.encode()
    assert (
        len(record.metadata["recall_source_keys"])
        == {"empty": 1, "unavailable": 1, "mixed": 2, "overlap": 3}[mode]
    )


@pytest.mark.parametrize("budget", [100, 4000, 20000])
@pytest.mark.parametrize("ceiling", [None, 5800])
async def test_one_explicit_character_budget(
    env: MemoryEnv, budget: int, ceiling: int | None
) -> None:
    batches = [
        [f"{term}条目{i:02}" + chr(0x4E00 + i) * 154 + f"{term}末尾{i:02}" for i in range(12)]
        for term in ("紫荆", "银杏")
    ]
    records = [
        HistoricalMemory(
            MemorySource("fixture", "memory", "paragraphs", (i,)),
            text,
            recorded_at=env.clock.now() - timedelta(seconds=i),
        )
        for i, text in enumerate(batches[0] + batches[1])
    ]
    env.index.publish(records)
    natural = [f"蓝湾约定{i}" + "风" * 160 for i in range(6)]
    env.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "episodes", (i,)), text)
            for i, text in enumerate(natural)
        ]
    )
    rig = env.build(
        MemoryConfig(max_recall_chars=budget, knowledge_vector_enabled=False),
        HeartbeatConfig(planner_input_limit_tokens=ceiling, tool_result_preview_chars=4000),
    )

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] != "plan":
            return OrganResponse(request.organ_id, "收到。")
        i = len(request.tool_history)
        action = (
            ToolCall("query_memory", f"query{i}", {"keywords": [("紫荆", "银杏")[i]], "limit": 12})
            if i < 2
            else ToolCall("reply", "reply", {"monologue": "回答"})
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(rig, content="还记得蓝湾吗？")
    first, second, last, reply = env.organs.requests
    assert (
        len(first.tool_history) == 0
        and len(second.tool_history) == 1
        and len(last.tool_history) == 2
    )
    if ceiling is not None:
        for request in (first, second, last):
            assert PlannerBudget(12000, ceiling).estimate(request) <= ceiling
    else:
        tools = [step.results[0].content for step in last.tool_history]
        assert len("\n\n".join(t for t in tools if t)) <= budget
        assert (len(tools[0]) > 900) is (budget > 100)
        assert (batches[1][-1] in tools[1]) is (budget == 20000)
        if budget == 100:
            assert "空间不足" in tools[0] and "没有找到" not in tools[0]
    rendered = dialogue_text(reply)
    if budget == 100:
        assert "空间不足" in rendered and "没有找到" not in rendered
    else:
        explicit = rendered[
            rendered.index("【长期记忆检索结果") : rendered.index("【启发式记忆")
        ].rstrip()
        assert 900 < len(explicit) <= budget
    for item in batches[0] + batches[1]:
        assert (item[:6] in rendered) == (item in rendered)
    assert sum(item in rendered for item in natural) in ({0} if budget == 100 else {3, 4})
    assert (batches[0][-1] in rendered) is (budget > 100)
    assert (batches[1][-1] in rendered) is (budget == 20000)
    assert (batches[1][0] in rendered) is (budget > 100)
    if budget > 100:
        assert rendered.index("紫荆条目") < rendered.index("银杏条目") < rendered.index("蓝湾约定")


@pytest.mark.parametrize("mode", ["hidden", "read", "read_stale", "first", "reply"])
async def test_unseen_page_is_not_a_dependency(
    env: MemoryEnv, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = ["蓝湾甲" + "甲" * 174, "蓝湾乙" + "乙" * 174]
    sources = [MemorySource("fixture", "memory", "paragraphs", (i,)) for i in range(2)]
    env.index.publish(
        [
            HistoricalMemory(source, text, "Synthetic paragraph author")
            for source, text in zip(sources, texts, strict=True)
        ]
    )
    rig = env.build(
        MemoryConfig(heuristic_recall_enabled=False), HeartbeatConfig(tool_result_preview_chars=300)
    )
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] != "plan":
            return OrganResponse(request.organ_id, "收到。")
        i = len(request.tool_history)
        if i == 0:
            action = ToolCall("query_memory", "search", {"keywords": ["蓝湾"]})
        else:
            if i == 1 and mode in {"hidden", "read_stale", "first"}:
                assert env.index.set_resources_removed(
                    [("history", 1 if mode == "first" else 2)], True
                )
            if i == 1 and mode in {"read", "read_stale"}:
                action = ToolCall(
                    "read_tool_result",
                    "page",
                    {"result_id": "result-1", "offset": 300, "limit": 400},
                )
            else:
                action = ToolCall("reply", "reply", {"monologue": "回应"})
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(rig, content="请查询。")
    preview = env.organs.requests[1].tool_history[0].results[0].content
    assert texts[0] in preview and texts[1][:3] not in preview
    credits = {k for args in reinforce.await_args_list for k in args.args[0]}
    assert credits == {s.encode() for s in sources[: 2 if mode == "read" else 1]}
    assert bool(env.sent) is (mode in {"hidden", "read", "reply"})
    if env.sent:
        reply = dialogue_text(env.organs.requests[-1])
        assert texts[0] in reply and (texts[1] in reply) is (mode != "hidden")
    else:
        assert (
            len(env.organs.requests) == 2
            and "来源已变化" in rig._conversation.recall.describe_recall()
        )


@pytest.mark.parametrize("sent", [False, True])
async def test_rejected_child_depends_only_on_dispatched_sources(
    env: MemoryEnv, sent: bool
) -> None:
    source = MemorySource("fixture", "memory", "paragraphs", (0,))
    env.index.publish([HistoricalMemory(source, "蓝湾当年的行程")])
    rig = env.build(
        MemoryConfig(heuristic_recall_enabled=False),
        HeartbeatConfig(planner_subagent_async_enabled=False),
        subagent=True,
    )

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] == "subagent":
            if request.tool_history:
                assert "蓝湾当年的行程" in request.tool_history[0].results[0].content
                assert env.index.set_resources_removed([("history", 1)], True)
                raise CallRejectedError(request.organ_id, "synthetic", sent=sent)
            action = ToolCall("query_memory", "search", {"keywords": ["蓝湾"]})
        elif request.context["task"] == "reply":
            return OrganResponse(request.organ_id, "暂时没查到。")
        elif not request.tool_history:
            action = ToolCall("subagent", "delegate", {"task": "检索记忆"})
        else:
            action = ToolCall("reply", "reply", {"monologue": "回应"})
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(rig, content="请查询。")
    assert [r.context["task"] for r in env.organs.requests] == (
        ["plan", "subagent", "subagent"] + ([] if sent else ["plan", "reply"])
    )
    assert bool(env.sent) is not sent
