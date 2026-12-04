"""D293 表达选词的实际调用链。"""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.body import EnergyTier
from aureus.common import LanguageConfig
from aureus.organs import (
    CallPurpose,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankResponse,
    RerankScore,
)
from aureus.safety import EnergyDepletedError
from tests.heartbeat.test_expression_recall import PLAN, _candidate_styles, build_recall

pytestmark = pytest.mark.asyncio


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
