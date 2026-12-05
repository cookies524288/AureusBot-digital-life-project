"""重排序器官及回执验证。"""

import asyncio
from collections.abc import Sequence
from datetime import datetime
from math import isfinite
from types import SimpleNamespace
from typing import Any

import httpx

from aureus.common.clock import Clock, SystemClock
from aureus.organs.api_keys import KeyResolver
from aureus.organs.http_transport import (
    CALL_CANCELLED_REASON,
    _chat_headers,
    _failure_reason,
    _loopback_endpoint,
    _provider_arguments,
    _rejected_before_processing,
    _request_time,
    _RouteFailureError,
    _shared_client,
    _usage_object,
    order_routes,
)
from aureus.organs.interface import (
    CallAttempt,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankRequest,
    RerankResponse,
    RerankScore,
)
from aureus.organs.llm_usage import TokenUsage, compute_cost, extract_usage
from aureus.organs.model_config import (
    CircuitBreakerConfig,
    ModelRoute,
)
from aureus.organs.provider_breaker import ProviderCircuitBreaker, ProviderCircuitOpenError


def _rerank_inputs(request: RerankRequest) -> dict[str, Any]:
    return {"query": request.query, "documents": list(request.documents), "top_n": request.top_n}


def _read_rerank_scores(result: Any, request: RerankRequest) -> tuple[RerankScore, ...]:
    rows = result.get("results", result.get("data")) if isinstance(result, dict) else None
    if not isinstance(rows, list) or not rows:
        raise _RouteFailureError("重排序响应缺少分数列表")
    scores: dict[int, RerankScore] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise _RouteFailureError("重排序响应的分数条目无效")
        index = row.get("index")
        score = row.get("relevance_score", row.get("score"))
        if type(index) is not int or not 0 <= index < len(request.documents) or index in scores:
            raise _RouteFailureError("重排序响应含重复或无效下标")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not isfinite(score):
            raise _RouteFailureError("重排序响应含无效分数")
        scores[index] = RerankScore(index, float(score))
    ordered = sorted(scores.values(), key=lambda item: (-item.score, item.index))
    return tuple(ordered[: request.top_n])


class RerankerOrgan:
    """调用兼容 `/rerank` 接口，复用连接、认证、用量和服务商熔断。"""

    def __init__(
        self,
        organ_id: str,
        routes: Sequence[ModelRoute],
        resolver: KeyResolver,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        circuit_breaker: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.organ_id = organ_id
        self._routes = routes
        self._resolver = resolver
        self._transport = transport
        self._clock = clock or SystemClock()
        self._breaker = circuit_breaker or ProviderCircuitBreaker(
            CircuitBreakerConfig(), self._clock
        )

    async def process(self, request: OrganRequest) -> OrganResponse:
        """返回原下标对应的有效分数，报告实际发出的请求。"""
        ranking = request.rerank
        if (
            ranking is None
            or not ranking.query.strip()
            or not ranking.documents
            or ranking.top_n < 1
        ):
            raise OrganCallError(self.organ_id, ["缺少重排序查询或候选，或 top_n 无效"])
        attempts: list[CallAttempt] = []
        failures: list[str] = []
        skipped = 0
        estimate = TokenUsage(
            prompt_tokens=sum(len(text.encode()) for text in (ranking.query, *ranking.documents)),
            known=False,
        )
        for route in order_routes(self._routes, request.model_preference):
            try:
                params = _provider_arguments(route.provider, self._resolver)
                base = (route.provider.base_url or "").rstrip("/")
                if not base:
                    raise _RouteFailureError("未配置重排序服务地址")
                with self._breaker.attempt(self.organ_id, route) as permit:
                    started = _request_time()
                    requested_at = self._clock.now()
                    usage = estimate
                    try:
                        async with asyncio.timeout(route.provider.timeout_seconds):
                            result = await self._send(route, base, ranking, params)
                        raw = result.get("usage") if isinstance(result, dict) else None
                        if isinstance(raw, dict):
                            # 纯评分接口有时只回传输入 token。没有 token 的计费字段不视为 token。
                            reported = _usage_object({"completion_tokens": 0, **raw})
                            actual = extract_usage(SimpleNamespace(usage=reported))
                            if actual.known:
                                usage = actual
                        scores = _read_rerank_scores(result, ranking)
                    except asyncio.CancelledError as error:
                        attempts.append(
                            self._attempt(route, usage, requested_at, CALL_CANCELLED_REASON)
                        )
                        raise OrganCallCancelled(attempts) from error
                    except (
                        httpx.HTTPError,
                        TimeoutError,
                        ValueError,
                        OverflowError,
                        _RouteFailureError,
                    ) as error:
                        if _rejected_before_processing(error):
                            usage = TokenUsage()
                        failure = _failure_reason(error)
                        attempts.append(self._attempt(route, usage, requested_at, failure))
                        failures.append(f"{route.model.name}：{failure}")
                        permit.succeeded = False
                    else:
                        permit.succeeded = True
                        attempts.append(self._attempt(route, usage, requested_at, None))
                        return OrganResponse(
                            self.organ_id,
                            "",
                            metadata={
                                "latency_ms": round((_request_time() - started) * 1000),
                                "kind": "reranker",
                            },
                            attempts=attempts,
                            ranking=RerankResponse(scores, route.model.name, usage.prompt_tokens),
                        )
            except ProviderCircuitOpenError as error:
                failures.append(f"{route.model.name}：{error}")
                skipped += 1
            except _RouteFailureError as error:
                failures.append(f"{route.model.name}：{error.reason}")
        raise OrganCallError(
            self.organ_id,
            failures or ["未配置可用的重排序模型"],
            attempts,
            skipped_by_circuit=skipped > 0 and skipped == len(failures),
        )

    @staticmethod
    def _attempt(
        route: ModelRoute, usage: TokenUsage, requested_at: datetime, failure: str | None
    ) -> CallAttempt:
        return CallAttempt(
            route.model.name,
            route.provider.name,
            usage.prompt_tokens,
            usage.completion_tokens,
            cached_tokens=usage.cached_tokens,
            estimated=not usage.known,
            succeeded=failure is None,
            failure_reason=failure,
            cost=0.0 if usage == TokenUsage() else compute_cost(route.model, usage, requested_at),
        )

    async def _send(
        self, route: ModelRoute, base: str, request: RerankRequest, params: dict[str, Any]
    ) -> Any:
        client = _shared_client(
            self._transport,
            trust_env=_loopback_endpoint(base) is None,
            provider=route.provider.name,
        )
        body = {
            **route.model.extra_params,
            "model": route.model.identifier,
            **_rerank_inputs(request),
        }
        endpoint = base if base.endswith("/rerank") else base + "/rerank"
        response = await client.post(
            endpoint,
            json=body,
            headers=_chat_headers(params.get("api_key")),
            timeout=params["timeout"],
        )
        response.raise_for_status()
        return response.json()
