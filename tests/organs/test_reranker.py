"""D293 通过假 HTTP 验证重排序协议、失败记账、熔断及测速。"""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from aureus.common import SafetyConfig
from aureus.core.model_runtime import ModelRuntime
from aureus.organs import KeyResolver, OrganCallError, RerankRequest, RerankScore
from aureus.organs.llm_adapter import RerankerOrgan, probe_model
from aureus.organs.model_breaker import ModelCircuitBreaker
from aureus.organs.model_config import (
    CircuitBreakerConfig,
    ModelConfig,
    ModelRoute,
    ModelsConfig,
    ProviderConfig,
)
from aureus.safety import BudgetExceededError
from tests.safety.test_gateway import Harness
from tests.safety.test_gateway import harness as harness

pytestmark = pytest.mark.asyncio

PROVIDER = ProviderConfig(name="test", protocol="openai", base_url="http://127.0.0.1:8888/v1")
MODEL = ModelConfig(
    name="ranking",
    provider="test",
    identifier="test-rerank",
    kind="reranker",
    temperature=0.7,
    max_tokens=300,
    price_in=10,
    price_out=0,
)
ROUTE = ModelRoute(MODEL, PROVIDER, None, None)
REQUEST = RerankRequest("果树", ("苹果树", "苹果姜", "桃树"), 2)


async def test_reranker_model_config_validation(tmp_path: Path, harness: Harness) -> None:
    config = ModelsConfig.model_validate(
        {
            "providers": [PROVIDER],
            "models": [MODEL],
            "organs": {"reranker": {"models": ["ranking"]}},
        }
    )
    models = ModelRuntime(
        harness.bus, KeyResolver(tmp_path / "missing", environ={}), fake_organs=True
    )
    models.apply(models.prepare(config))
    assert "reranker" in models.available_organs
    result = await harness.bus.rerank(REQUEST)
    assert [score.index for score in result.scores] == [0, 1]
    for value in (
        {
            "providers": [PROVIDER],
            "models": [MODEL],
            "organs": {"replyer": {"models": ["ranking"]}},
        },
        {
            "providers": [PROVIDER],
            "models": [MODEL.model_copy(update={"kind": "llm"})],
            "organs": config.organs,
        },
        {"providers": [PROVIDER.model_copy(update={"base_url": None})], "models": [MODEL]},
    ):
        with pytest.raises(ValidationError, match="重排序"):
            ModelsConfig.model_validate(value)


@pytest.mark.parametrize("list_key,score_key", [("results", "relevance_score"), ("data", "score")])
async def test_reranker_http_transport_and_parsing(
    tmp_path: Path,
    harness: Harness,
    list_key: str,
    score_key: str,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/rerank"
        assert json.loads(request.content) == {
            "model": "test-rerank",
            "query": "果树",
            "documents": ["苹果树", "苹果姜", "桃树"],
            "top_n": 2,
        }
        return httpx.Response(
            200,
            json={
                list_key: [
                    {"index": 2, score_key: 0.8},
                    {"index": 1, score_key: 0.2},
                    {"index": 0, score_key: 0.8},
                ],
                "usage": {"prompt_tokens": 16},
            },
        )

    harness.bus.register(
        RerankerOrgan(
            "reranker",
            (ROUTE,),
            KeyResolver(tmp_path / "missing", environ={}),
            transport=httpx.MockTransport(respond),
            clock=harness.clock,
        )
    )
    result = await harness.build().rerank(REQUEST)
    assert result.scores == (RerankScore(0, 0.8), RerankScore(2, 0.8))
    assert result.model_name == "ranking"
    assert result.input_tokens == 16
    entry = harness.ledger.latest_entries(1)[0]
    assert entry.cost == pytest.approx(0.00016)
    assert not entry.estimated


@pytest.mark.parametrize(
    "raw",
    [
        '{"results":[{"index":3,"score":1}]}',
        '{"results":[{"index":1,"score":1},{"index":1,"score":0}]}',
        '{"results":[{"index":0,"score":NaN}]}',
        '{"results":[{"index":0,"score":Infinity}]}',
        '{"results":[{"index":0,"score":true}]}',
    ],
)
async def test_invalid_rerank_scores_are_failed_calls(
    tmp_path: Path, harness: Harness, raw: str
) -> None:
    harness.bus.register(
        RerankerOrgan(
            "reranker",
            (ROUTE,),
            KeyResolver(tmp_path / "missing", environ={}),
            transport=httpx.MockTransport(lambda _: httpx.Response(200, text=raw)),
            clock=harness.clock,
        )
    )
    with pytest.raises(OrganCallError, match="重排序响应含"):
        await harness.build().rerank(REQUEST)
    entry = harness.ledger.latest_entries(1)[0]
    assert not entry.succeeded
    assert entry.estimated


async def test_reranker_gateway_budget_breaker_and_model_test(
    tmp_path: Path, harness: Harness
) -> None:
    requests: list[httpx.Request] = []
    fail = True

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if fail:
            return httpx.Response(429)
        return httpx.Response(
            200, json={"results": [{"index": 0, "score": 0.25}], "usage": {"prompt_tokens": 16}}
        )

    transport = httpx.MockTransport(respond)
    resolver = KeyResolver(tmp_path / "missing", environ={})
    breaker = ModelCircuitBreaker(CircuitBreakerConfig(failure_threshold=1), harness.clock)
    harness.bus.register(
        RerankerOrgan(
            "reranker",
            (ROUTE,),
            resolver,
            transport=transport,
            clock=harness.clock,
            circuit_breaker=breaker,
        )
    )
    gateway = harness.build(SafetyConfig(monthly_token_limit=16))
    with pytest.raises(OrganCallError, match="被限流"):
        await gateway.rerank(REQUEST)
    with pytest.raises(OrganCallError, match="熔断冷却"):
        await gateway.rerank(REQUEST)
    assert len(requests) == 1
    fail = False
    probe = await gateway.test_model(
        lambda: probe_model(MODEL, PROVIDER, resolver, transport=transport, clock=harness.clock)
    )
    assert probe.metadata["kind"] == "reranker"
    assert probe.metadata["latency_ms"] >= 0
    assert json.loads(probe.suggestion) == [{"index": 0, "score": 0.25}]
    assert len(requests) == 2
    with pytest.raises(BudgetExceededError):
        await gateway.rerank(REQUEST)
    assert len(requests) == 2


async def test_cancelled_rerank_preserves_attempt_accounting(
    tmp_path: Path, harness: Harness
) -> None:
    started = asyncio.Event()
    blocked = asyncio.Event()

    async def respond(_: httpx.Request) -> httpx.Response:
        started.set()
        await blocked.wait()
        return httpx.Response(500)

    harness.bus.register(
        RerankerOrgan(
            "reranker",
            (ROUTE,),
            KeyResolver(tmp_path / "missing", environ={}),
            transport=httpx.MockTransport(respond),
            clock=harness.clock,
        )
    )
    task = asyncio.create_task(harness.build().rerank(REQUEST))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    [entry] = harness.ledger.latest_entries(1)
    assert entry.estimated and entry.succeeded
    assert entry.failure_reason == "本轮生成已取消"
