"""文本与图像向量器官。"""

import asyncio
import base64
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from math import isfinite
from typing import Any

import httpx

from aureus.common.clock import Clock, SystemClock
from aureus.organs.api_keys import KeyResolver
from aureus.organs.http_transport import (
    CALL_CANCELLED_REASON,
    EMPTY_REPLY_REASON,
    LITELLM_PREFIX_BY_PROTOCOL,
    _failure_reason,
    _import_litellm,
    _loopback_endpoint,
    _post_embeddings,
    _provider_arguments,
    _rejected_before_processing,
    _RouteFailureError,
    _share_remote_client,
    local_expression_endpoint,
    order_routes,
)
from aureus.organs.interface import (
    LOCAL_EXPRESSION_EMBEDDING,
    CallAttempt,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.organs.llm_usage import TokenUsage, extract_usage, model_attempt
from aureus.organs.model_breaker import ModelCircuitBreaker, ModelCircuitOpenError
from aureus.organs.model_config import (
    IMAGE_EMBEDDING_DATA_URI,
    IMAGE_EMBEDDING_INPUT_KEY,
    CircuitBreakerConfig,
    ModelConfig,
    ModelRoute,
)


def _uses_image_embedding_data_uri(model: ModelConfig) -> bool:
    """模型是否声明按 OpenAI 兼容的 data URI 字符串数组发送图片（D150）。"""
    return model.extra_params.get(IMAGE_EMBEDDING_INPUT_KEY) == IMAGE_EMBEDDING_DATA_URI


@dataclass(frozen=True, slots=True)
class ImageEmbeddingRoute:
    """Opaque route and effective image request encoding without deployment details."""

    space: str
    model: str
    protocol: str


def _embedding_image_data(value: bytes) -> tuple[bytes, str]:
    """把图片转成嵌入服务能处理的格式，并给出对应的 MIME（D143、D150）。

    Args:
        value: 原始图片字节。

    Returns:
        （可以直接发送的图片字节，MIME）。MIME 只会是 image/png 或 image/jpeg。

    Raises:
        _RouteFailureError: 图片损坏、无法识别或超过 Pillow 的解压限制。
    """
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(BytesIO(value)) as image:
            if image.format in ("PNG", "JPEG") and image.mode in ("RGB", "RGBA", "L"):
                mime = "image/png" if image.format == "PNG" else "image/jpeg"
                return value, mime
            # 动图只取第一帧；P、CMYK、LA 等模式统一转成 RGB。
            image.seek(0)
            output = BytesIO()
            image.convert("RGB").save(output, format="PNG")
            return output.getvalue(), "image/png"
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise _RouteFailureError("图片格式不支持") from error


def _embedding_images(inputs: Sequence[bytes], *, data_uri: bool) -> tuple[str, ...]:
    """按输入顺序把图片转成可发送的字节并编码（D143、D150）。

    Args:
        inputs: 原始图片字节，顺序与调用方的输入一致。
        data_uri: 为真时返回完整的 data URI（OpenAI 兼容服务用），
            否则返回原始 base64 文本（Jina 的多模态对象用）。

    Returns:
        每张图片的编码文本，顺序不变。
    """
    encoded: list[str] = []
    for value in inputs:
        data, mime = _embedding_image_data(value)
        text = base64.b64encode(data).decode("ascii")
        encoded.append(f"data:{mime};base64,{text}" if data_uri else text)
    return tuple(encoded)


class EmbeddingOrgan:
    """计算文本或图片向量，并报告每次请求的用量。"""

    def __init__(
        self,
        organ_id: str,
        routes: Sequence[ModelRoute],
        resolver: KeyResolver,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        circuit_breaker: ModelCircuitBreaker | None = None,
    ) -> None:
        self.organ_id = organ_id
        self._routes = routes
        self._resolver = resolver
        self._transport = transport
        self._clock = clock or SystemClock()
        self._circuit_breaker = circuit_breaker or ModelCircuitBreaker(
            CircuitBreakerConfig(), self._clock
        )

    @property
    def local_expression_space(self) -> str | None:
        """发送前就能确定的表达空间；仅接受单一免费回环路线。"""
        if self.organ_id != LOCAL_EXPRESSION_EMBEDDING or len(self._routes) != 1:
            return None
        route = self._routes[0]
        endpoint = local_expression_endpoint(route)
        if endpoint is None:
            return None
        identity = (route.provider.name, endpoint, route.model.name, route.model.identifier)
        return sha256(json.dumps(identity).encode()).hexdigest()

    def spaces(self) -> tuple[tuple[int, str], ...]:
        """返回已接线的路线序号和实际空间键，不读密钥或探测服务。"""
        if self.organ_id == LOCAL_EXPRESSION_EMBEDDING:
            space = self.local_expression_space
            return ((1, space),) if space else ()
        return tuple(
            (number, self._route_space(route))
            for number, route in enumerate(self._routes, 1)
            if route.model.kind == "image_embedding" or route.provider.protocol != "anthropic"
        )

    @staticmethod
    def _route_space(route: ModelRoute) -> str:
        identity = (route.provider.name, route.provider.base_url, route.model.identifier)
        return sha256(json.dumps(identity).encode()).hexdigest()

    @classmethod
    def _image_route(cls, route: ModelRoute) -> ImageEmbeddingRoute:
        protocol = (
            route.provider.protocol,
            "data-uri" if _uses_image_embedding_data_uri(route.model) else "image-object/float",
            "embeddings/v1",
        )
        return ImageEmbeddingRoute(
            cls._route_space(route),
            sha256(route.model.identifier.encode()).hexdigest(),
            sha256(json.dumps(protocol).encode()).hexdigest(),
        )

    def image_routes(self) -> tuple[ImageEmbeddingRoute, ...]:
        """Expose compatible request identities without resolving credentials or probing."""
        return tuple(
            self._image_route(route)
            for route in self._routes
            if route.model.kind == "image_embedding"
        )

    async def process(
        self,
        request: OrganRequest,
        *,
        on_request: Callable[[float], None] | None = None,
    ) -> OrganResponse:
        """按器官路线计算一批向量，保持输入顺序。

        Args:
            request: 嵌入材料。
            on_request: 直连请求收到响应后回调耗时（秒），测速用；业务调用不传。
        """
        inputs = request.embedding_inputs
        if not inputs:
            raise OrganCallError(self.organ_id, ["没有嵌入材料"])
        local_space = self.local_expression_space
        if self.organ_id == LOCAL_EXPRESSION_EMBEDDING and (
            local_space is None or request.embedding_space != local_space
        ):
            raise OrganCallError(self.organ_id, ["本地表达嵌入路线已变更或不可用"])
        routes = order_routes(self._routes, request.model_preference)
        if request.embedding_space is not None and self.organ_id != LOCAL_EXPRESSION_EMBEDDING:
            routes = [
                route for route in routes if self._route_space(route) == request.embedding_space
            ]
            if not routes:
                raise OrganCallError(
                    self.organ_id,
                    ["请求的嵌入空间已不可用；模型路线可能已变更。"],
                )
        attempts: list[CallAttempt] = []
        failures: list[str] = []
        skipped = 0
        requested_at: datetime | None = None

        def mark_sent() -> None:
            nonlocal requested_at
            requested_at = self._clock.now()

        for route in routes:
            requested_at = None
            try:
                params = _provider_arguments(route.provider, self._resolver)
                if route.model.kind == "image_embedding":
                    if not all(isinstance(value, bytes) for value in inputs):
                        raise _RouteFailureError("图片嵌入需要图片字节")
                elif route.provider.protocol == "anthropic" or not all(
                    isinstance(value, str) for value in inputs
                ):
                    raise _RouteFailureError("路线不支持文本嵌入输入")
            except _RouteFailureError as error:
                failures.append(f"{route.model.name}：{error.reason}")
                continue
            usage = TokenUsage(
                prompt_tokens=sum(
                    len(value.encode("utf-8")) if isinstance(value, str) else len(value)
                    for value in inputs
                ),
                known=False,
            )
            failure = None
            vectors: tuple[tuple[float, ...], ...] = ()
            try:
                with self._circuit_breaker.attempt(self.organ_id, route) as permit:
                    try:
                        async with asyncio.timeout(route.provider.timeout_seconds):
                            result = await self._send(
                                route,
                                inputs,
                                params,
                                mark_sent,
                                on_request=on_request,
                                admit_dispatch=request.admit_dispatch,
                            )
                        actual = extract_usage(result)
                        if actual.known:
                            usage = actual
                        vectors = _read_embedding_batch(result.data, len(inputs))
                        if not vectors:
                            failure = EMPTY_REPLY_REASON
                    except asyncio.CancelledError as error:
                        if requested_at is not None:
                            attempts.append(
                                model_attempt(
                                    route,
                                    usage,
                                    requested_at,
                                    CALL_CANCELLED_REASON,
                                    free=bool(local_space),
                                )
                            )
                        if attempts:
                            raise OrganCallCancelled(attempts) from error
                        raise
                    except Exception as error:
                        failure = _failure_reason(error)
                        if _rejected_before_processing(error):
                            usage = TokenUsage()
                    if requested_at is not None:
                        permit.succeeded = failure is None
            except ModelCircuitOpenError as error:
                failures.append(f"{route.model.name}：{error}")
                skipped += 1
                continue
            if requested_at is not None:
                attempts.append(
                    model_attempt(route, usage, requested_at, failure, free=bool(local_space))
                )
            if failure is None:
                space = local_space or self._route_space(route)
                metadata = {"embedding_space": space}
                if route.model.kind == "image_embedding":
                    actual = self._image_route(route)
                    metadata.update(image_model=actual.model, image_protocol=actual.protocol)
                return OrganResponse(
                    self.organ_id,
                    "",
                    metadata=metadata,
                    attempts=attempts,
                    embeddings=vectors,
                )
            failures.append(f"{route.model.name}：{failure}")
        raise OrganCallError(
            self.organ_id,
            failures or ["未配置可用的模型"],
            attempts,
            skipped_by_circuit=skipped > 0 and skipped == len(failures),
        )

    async def _send(
        self,
        route: ModelRoute,
        inputs: tuple[str | bytes, ...],
        params: dict[str, Any],
        mark_sent: Callable[[], None],
        *,
        on_request: Callable[[float], None] | None = None,
        admit_dispatch: Callable[[], Awaitable[None]] | None = None,
    ) -> Any:
        if route.model.kind == "embedding":
            base = local_expression_endpoint(route)
            if base is not None:
                # 回环免费的嵌入直连，复用连接池（D128）。
                mark_sent()
                return await _post_embeddings(
                    base,
                    {"model": route.model.identifier, "input": list(inputs)},
                    params,
                    provider=route.provider.name,
                    transport=self._transport,
                    local=True,
                    on_request=on_request,
                )
            if self.organ_id == LOCAL_EXPRESSION_EMBEDDING:
                raise _RouteFailureError("表达嵌入需要本机回环地址")
            protocol = route.provider.protocol
            if protocol == "openai_responses":
                protocol = "openai"
            library = await asyncio.to_thread(_import_litellm)
            _share_remote_client(library, self._transport, route.provider.name)
            mark_sent()
            return await library.aembedding(
                model=LITELLM_PREFIX_BY_PROTOCOL[protocol] + route.model.identifier,
                input=list(inputs),
                **params,
            )
        base = (route.provider.base_url or "https://api.jina.ai/v1").rstrip("/")
        images = tuple(value for value in inputs if isinstance(value, bytes))
        data_uri = _uses_image_embedding_data_uri(route.model)
        encoded = await asyncio.to_thread(_embedding_images, images, data_uri=data_uri)
        if data_uri:
            # OpenAI 兼容服务只把 data:image 开头的字符串当图片（D150）。
            payload = {"model": route.model.identifier, "input": list(encoded)}
        else:
            payload = {
                "model": route.model.identifier,
                "embedding_type": "float",
                "input": [{"image": item} for item in encoded],
            }
        if admit_dispatch:
            # Admission is per actual image route, after encoding and before any upload.
            await admit_dispatch()
        mark_sent()
        return await _post_embeddings(
            base,
            payload,
            params,
            provider=route.provider.name,
            transport=self._transport,
            local=_loopback_endpoint(route.provider.base_url) is not None,
            on_request=on_request,
        )


def _read_embedding_batch(data: Any, size: int) -> tuple[tuple[float, ...], ...]:
    if not isinstance(data, list) or len(data) != size:
        return ()
    vectors: dict[int, tuple[float, ...]] = {}
    for position, item in enumerate(data):
        if not isinstance(item, Mapping):
            return ()
        index = item.get("index", position)
        values = item.get("embedding")
        if type(index) is not int or not 0 <= index < size or index in vectors:
            return ()
        if (
            not isinstance(values, list)
            or not values
            or not all(type(value) in (int, float) for value in values)
        ):
            return ()
        try:
            vector = tuple(float(value) for value in values)
        except OverflowError:
            return ()
        if not all(map(isfinite, vector)):
            return ()
        vectors[index] = vector
    if len({len(vector) for vector in vectors.values()}) != 1:
        return ()
    return tuple(vectors[index] for index in range(size))
