"""D293 表达选词的实际调用链。"""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.body import EnergyTier
from aureus.common import LanguageConfig
from aureus.heartbeat.events import EVENT_INNER_MONOLOGUE
from aureus.organs import (
    LOCAL_EXPRESSION_EMBEDDING,
    CallPurpose,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankResponse,
    RerankScore,
    ToolCall,
)
from aureus.safety import EnergyDepletedError
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_expression_recall import PLAN, _candidate_styles, build_recall
from tests.heartbeat.test_main_loop import Factory, ScriptedOrgans

pytestmark = pytest.mark.asyncio


async def test_heartbeat_monologue_reaches_normal_expression_query_without_chat_leak(
    tmp_path: Path,
) -> None:
    monologue = "我想用一句短短的问候拉近距离。"
    ignored = "合成模型普通输出，不是角色自白。"
    recall, legacy = build_recall(tmp_path, 65, selected=[1])
    recall.has_reranker = True
    expression_calls: list[OrganRequest] = []

    async def expression_call(request: OrganRequest) -> OrganResponse:
        expression_calls.append(request)
        if request.rerank is None:
            return await legacy(request)
        scores = tuple(RerankScore(index, float(15 - index)) for index in range(15))
        return OrganResponse(request.organ_id, "", ranking=RerankResponse(scores, "fake"))

    class DialogueOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                self.requests.append(request)
                return OrganResponse(
                    "planner",
                    ignored,
                    tool_calls=(
                        ToolCall(
                            "reply",
                            "synthetic-monologue",
                            {"addressed_to_me": "yes", "monologue": monologue},
                        ),
                    ),
                )
            return await super().call(request)

    recall._call = expression_call
    factory = Factory(tmp_path / "timeline.sqlite")
    harness = factory.make(DialogueOrgans("你好呀。"))
    flow = harness.heartbeat._conversation
    flow.expression_recall = recall
    flow._capabilities._language = recall._language
    harness.heartbeat.wake_up()
    try:
        await harness.exchange("你好！")
        embedded, reranked, selected = expression_calls
        assert [request.organ_id for request in expression_calls] == [
            LOCAL_EXPRESSION_EMBEDDING,
            "reranker",
            "fast_model",
        ]
        assert reranked.rerank is not None
        (phrase,) = embedded.embedding_inputs
        assert isinstance(phrase, str) and monologue in phrase and ignored not in phrase
        assert reranked.rerank.query == phrase
        assert selected.context["task"] == "expression_selection" and phrase in selected.prompt

        [reply] = [
            request for request in harness.organs.requests if request.context.get("task") == "reply"
        ]
        assert monologue in reply.system_context
        assert any("可用「说法" in text for _, text in reply.preceding_messages)
        assert all(monologue not in text for _, text in reply.preceding_messages)
        [entry] = harness.records(EVENT_INNER_MONOLOGUE)
        assert entry.content == monologue and entry.visibility is VisibilityScope.PRIVATE
        assert await flow.chat_history.project(entry) is None
        visible = [
            row
            for record in harness.records("message")
            if (row := await flow.chat_history.project(record)) is not None
        ]
        assert visible and all(monologue not in record.content for record in visible)
        assert [sent.content for sent in harness.sent] == ["你好呀"]
    finally:
        await harness.heartbeat.shut_down()
        factory.close()


@pytest.mark.parametrize("selected,pool_size", [([], 50), ([1, 15], 50), ([1, 15], 60)])
async def test_scheme_c_50_to_15_to_fast_model(
    tmp_path: Path, selected: list[int], pool_size: int
) -> None:
    recall, legacy = build_recall(tmp_path, 65, selected=list(selected))
    recall.has_reranker = True
    recall._config = LanguageConfig(expression_rerank_pool_size=pool_size)
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        ranking = request.rerank
        if ranking is None:
            return await legacy(request)
        assert len(ranking.documents) == pool_size
        assert ranking.top_n == 15
        assert request.purpose is CallPurpose.OPTIONAL
        assert "合成独白" in ranking.query
        scores = tuple(RerankScore(index, float(index)) for index in range(49, 34, -1))
        return OrganResponse(request.organ_id, "", ranking=RerankResponse(scores, "fake"))

    recall._call = call
    chosen: list[str] = []
    try:
        reference = await recall.reference(
            PLAN, None, context_hint="合成独白", selected_keys=chosen
        )
        assert [request.organ_id for request in calls] == [
            "local_expression_embedding",
            "reranker",
            "fast_model",
        ]
        assert len(chosen) == len(selected)
        assert len(_candidate_styles(calls[-1].prompt)) == 15
        assert "合成独白" in calls[-1].prompt
        if not selected:
            assert reference == ""
    finally:
        await recall.close()


@pytest.mark.parametrize(
    "error", [OrganCallError("reranker", ["超时"]), EnergyDepletedError("reranker", "没有额度")]
)
async def test_failed_reranking_uses_original_vector_candidates(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    original, original_call = build_recall(tmp_path / "old", 65, selected=[1])
    candidate, candidate_call = build_recall(tmp_path / "new", 65, selected=[1])
    candidate.has_reranker = True

    async def call(request: OrganRequest) -> OrganResponse:
        if request.rerank is not None:
            raise error
        return await candidate_call(request)

    candidate._call = call
    try:
        assert await original.reference(PLAN, None) == await candidate.reference(PLAN, None)
        assert len(candidate_call.selection_requests) == 1
        assert _candidate_styles(candidate_call.selection_requests[0].prompt) == _candidate_styles(
            original_call.selection_requests[0].prompt
        )
        assert len(_candidate_styles(candidate_call.selection_requests[0].prompt)) == 20
        assert f"表达重排序未采用（{type(error).__name__}" in caplog.text
    finally:
        await original.close()
        await candidate.close()


@pytest.mark.parametrize(
    "enabled,available,tier,warning",
    [
        (False, True, None, ""),
        (True, False, None, "未配置"),
        (True, True, EnergyTier.LOW, "精力偏低"),
        (True, True, EnergyTier.OVERDRAFT, "精力偏低"),
    ],
)
async def test_skipped_reranking_preserves_ordinary_selection(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    enabled: bool,
    available: bool,
    tier: EnergyTier | None,
    warning: str,
) -> None:
    recall, call = build_recall(tmp_path, 65, selected=[1])
    recall._config = LanguageConfig(expression_rerank_enabled=enabled)
    recall.has_reranker = available
    try:
        assert await recall.reference(PLAN, None, energy_tier=tier)
        assert [request.organ_id for request in call.requests] == ["fast_model"]
        assert len(_candidate_styles(call.selection_requests[0].prompt)) == 20
        if warning:
            assert warning in caplog.text
    finally:
        await recall.close()


@pytest.mark.parametrize("outcome", ["space_change", "cancel"])
async def test_rerank_await_does_not_send_stale_selection(tmp_path: Path, outcome: str) -> None:
    recall, legacy = build_recall(tmp_path, 20, selected=[1])
    recall.has_reranker = True
    rechecks = 0

    async def recheck() -> None:
        nonlocal rechecks
        rechecks += 1

    async def call(request: OrganRequest) -> OrganResponse:
        if request.rerank is None:
            return await legacy(request)
        if outcome == "cancel":
            raise asyncio.CancelledError
        recall.space = "changed"
        return OrganResponse(
            request.organ_id, "", ranking=RerankResponse((RerankScore(0, 1),), "fake")
        )

    recall._call = call
    try:
        if outcome == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await recall.reference(PLAN, None, recheck=recheck)
            assert rechecks == 2
        else:
            assert await recall.reference(PLAN, None, recheck=recheck) is None
            assert rechecks == 3
        assert not legacy.selection_requests
    finally:
        await recall.close()


async def test_rerank_pool_limits_are_validated() -> None:
    with pytest.raises(ValidationError, match="不能超过粗召回条数"):
        LanguageConfig(expression_rerank_pool_size=10, expression_rerank_top_k=15)
