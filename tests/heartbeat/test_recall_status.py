"""Only anonymous counts from the active planning turn may reach the state text."""

import pytest

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        (MemoryConfig(enabled=False), "记忆索引已关闭"),
        (MemoryConfig(recall_enabled=False), "回复记忆检索已关闭"),
        (MemoryConfig(heuristic_recall_enabled=False), "自动召回已关闭"),
        (MemoryConfig(), "没有匹配"),
    ],
)
async def test_recall_reason_for_empty_turn(
    env: MemoryEnv, config: MemoryConfig, reason: str
) -> None:
    env.organs.keywords = None
    heart = env.build(config)
    await env.exchange(heart)
    assert reason in heart._conversation.recall.describe_recall()


@pytest.mark.parametrize("automatic", [False, True])
async def test_recall_failure_is_not_an_empty_match(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, automatic: bool
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("synthetic private detail")

    monkeypatch.setattr(env.index, "search", broken)
    if automatic:
        env.organs.keywords = None
    heart = env.build(MemoryConfig(heuristic_recall_enabled=automatic))
    await env.exchange(heart)
    status = heart._conversation.recall.describe_recall()
    assert "查询失败" in status and "没有匹配" not in status
    assert "synthetic" not in status and "木卫二" not in status


async def test_partial_automatic_lookup_failure_keeps_the_material_that_was_sent(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    search = env.index.search

    def partial(*args, **kwargs):
        if kwargs.get("fact_only"):
            raise OSError("synthetic private detail")
        return search(*args, **kwargs)

    env.organs.keywords = None
    heart = env.build(MemoryConfig(heuristic_fact_max_results=2))
    env.index.publish(
        [HistoricalMemory(MemorySource("test", "memory", "paragraphs", (3,)), "木卫二观测")]
    )
    monkeypatch.setattr(env.index, "search", partial)
    await env.exchange(heart)
    status = heart._conversation.recall.describe_recall()
    assert "自动召回候选 1 条，已送入规划器 1 条" in status
    assert "部分查询失败" in status and "没有匹配" not in status
    assert "synthetic" not in status and "木卫二" not in status


@pytest.mark.parametrize("page", [False, True])
async def test_overlapping_queries_distinguish_repeated_hits_from_unseen_sources(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, page: bool
) -> None:
    heart = env.build(
        MemoryConfig(heuristic_recall_enabled=False),
        HeartbeatConfig(tool_result_preview_chars=300),
    )
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "paragraphs", (n,)),
                "木卫二土卫六" + "乙" * 174,
                "Synthetic display name",
            )
            for n in range(2)
        ]
    )
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if len(request.tool_history) == 1:
            action = ToolCall("query_memory", "second", {"keywords": ["土卫六"]})
        elif page and len(request.tool_history) == 2:
            action = ToolCall(
                "read_tool_result", "more", {"result_id": "result-1", "offset": 300, "limit": 800}
            )
        else:
            return await answer(request)
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart)
    status = heart._conversation.recall.describe_recall()
    assert f"主动查询 2 次，候选共 4 条，当前去重可见 {2 if page else 1} 条" in status
    assert "空间不足" not in status
    assert ("工具预览" in status) is not page


async def test_same_batch_result_not_yet_submitted_is_not_a_preview(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = env.build()
    env.index.publish(
        [HistoricalMemory(MemorySource("test", "memory", "paragraphs", (3,)), "木卫二观测")]
    )
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") != "plan":
            return await answer(request)
        return OrganResponse(
            "planner",
            "",
            tool_calls=(
                ToolCall("query_memory", "query", {"keywords": ["木卫二"]}),
                ToolCall("reply", "reply", {"monologue": "回应"}),
            ),
        )

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart)
    status = heart._conversation.recall.describe_recall()
    assert "主动查询 1 次，候选 1 条，可见 0 条" in status
    assert "未送入规划器" in status and "工具预览" not in status


async def test_new_turn_clears_query_status_without_new_reads(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = env.build(MemoryConfig(reinforcement_enabled=False))
    recall = heart._conversation.recall
    env.index.publish(
        [HistoricalMemory(MemorySource("test", "memory", "paragraphs", (3,)), "木卫二观测")]
    )
    await env.exchange(heart)
    assert "主动查询 1 次，候选 1 条，可见 1 条" in recall.describe_recall()
    env.organs.keywords = None
    await env.exchange(heart, content="早上好。")

    def no_read(*args: object, **kwargs: object) -> None:
        pytest.fail("State rendering must not run another search")

    monkeypatch.setattr(env.index, "search", no_read)
    status = recall.describe_recall()
    assert "本轮未触发" in status and "主动查询" not in status
    assert "木卫二" not in status and "早上好" not in status
    assert status in heart.describe_state()
    assert status in await heart.async_describe_state()


@pytest.mark.parametrize("page", [False, True])
async def test_explicit_count_tracks_visible_previews_without_reinforcement(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, page: bool
) -> None:
    heart = env.build(
        MemoryConfig(heuristic_recall_enabled=False, reinforcement_enabled=False),
        HeartbeatConfig(tool_result_preview_chars=300),
    )
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "paragraphs", (n,)),
                "木卫二" + "乙" * 177,
                "Synthetic display name",
            )
            for n in range(2)
        ]
    )
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if page and len(request.tool_history) == 1:
            action = ToolCall(
                "read_tool_result", "more", {"result_id": "result-1", "offset": 300, "limit": 800}
            )
            return OrganResponse(request.organ_id, "", tool_calls=(action,))
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart)
    status = heart._conversation.recall.describe_recall()
    assert f"主动查询 1 次，候选 2 条，可见 {2 if page else 1} 条" in status
    assert ("工具预览" in status) is not page
    assert "木卫二" not in status and "Synthetic" not in status
