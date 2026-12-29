"""Conversation and speech model dispatch.

Route-local refresh adapted from MaiBot 1.4.8 (GPL-3.0),
src/chat/replyer/maisaka_generator_base.py. Aureus refits both roles after
circuit admission, with one prompt snapshot and a shared turn deadline.
Inline text flushing adapted from the same project's src/chat/replyer/reply_prompt.py,
_build_request_messages (GPL-3.0).
"""

import asyncio
import base64
import json
import sys
import wave
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, replace
from hashlib import blake2s
from io import BytesIO
from secrets import token_bytes
from string import Template
from typing import Any, Self

import httpx
from loguru import logger

from aureus.common.clock import Clock, SystemClock
from aureus.common.config import ConfigError
from aureus.common.prompt_text import PromptTemplate, render_prompt
from aureus.organs.api_keys import KeyResolver
from aureus.organs.http_transport import (
    ASSUMED_COMPLETION_TOKENS,
    CALL_CANCELLED_REASON,
    EMPTY_REPLY_REASON,
    REASONING_ONLY_REASON,
    RETRY_BACKOFF_SECONDS,
    CompletionFunction,
    SleepFunction,
    TokenCounter,
    _apply_anthropic_cache_control,
    _byte_length,
    _chat_kwargs,
    _failure_reason,
    _import_litellm,
    _load_litellm_completion,
    _provider_arguments,
    _read_completion,
    _read_stream,
    _rejected_before_processing,
    _retryable,
    _RouteFailureError,
    _send_chat,
    count_prompt_tokens,
    order_routes,
)
from aureus.organs.interface import (
    CallAttempt,
    MediaPreparationError,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolCall,
    sum_costs,
)
from aureus.organs.llm_tools import ToolCallCollector, encode_tool_history, encode_tools
from aureus.organs.llm_usage import TokenUsage, extract_usage, model_attempt
from aureus.organs.model_breaker import ModelCircuitBreaker, ModelCircuitOpenError
from aureus.organs.model_config import (
    CircuitBreakerConfig,
    ModelRoute,
    ModelsConfig,
    route_eligible,
)
from aureus.organs.prompts import PromptStore

_PREFIX_FINGERPRINT_KEY = token_bytes(32)


# 调用方没给背景时的系统提示词：有些服务商不收空的系统消息。
EMPTY_SYSTEM_MESSAGE = PromptTemplate(
    "empty_system", "无背景时的系统提示", "你是 Aureus 的一个器官，按用户消息里的要求回答。"
)


def _render_system_parts(
    request: OrganRequest, overrides: Mapping[str, Template]
) -> tuple[str, str]:
    """Render static and suffix system sections from a single template snapshot (D90, D434)."""
    static = render_prompt(request.system_context, overrides).strip()
    suffix = render_prompt(request.system_suffix, overrides).strip()
    if not static and not suffix:
        static = render_prompt(EMPTY_SYSTEM_MESSAGE.fill(), overrides).strip()
    return static, suffix


def render_messages(
    request: OrganRequest, overrides: Mapping[str, Template]
) -> tuple[list[dict[str, str]], str, str]:
    """Render dialogue and its cache boundaries from one template snapshot (D90, D434)."""
    layout = request.vision_layout
    if layout:
        if layout.overrides is not None:
            overrides = layout.overrides
        originals = (*request.preceding_messages, ("user", request.prompt))
        if (
            len(originals) != len(layout.texts)
            or layout.images != request.vision_images
            or len(layout.offsets) != len(layout.images)
            or len(originals) != len(layout.originals)
            or any(
                old_role != role or old_text is not text
                for (old_role, old_text), (role, text) in zip(
                    layout.originals, originals, strict=True
                )
            )
        ):
            raise ValueError("Stale visual request layout")
    elif any(image.location is not None for image in request.vision_images):
        raise ValueError("Missing visual request layout")
    static, suffix = _render_system_parts(request, overrides)
    system = "\n\n".join(part for part in (static, suffix) if part)
    messages = [
        {"role": "system", "content": system},
        *(
            {
                "role": role,
                "content": layout.texts[index] if layout else render_prompt(content, overrides),
            }
            for index, (role, content) in enumerate(
                (*request.preceding_messages, ("user", request.prompt))
            )
        ),
    ]
    return messages, static, suffix


def assemble_messages(
    request: OrganRequest, prompts: PromptStore | None = None
) -> list[dict[str, str]]:
    """预览与实际发送共用消息顺序、角色和模板快照（D90）。"""
    messages, _, _ = render_messages(request, prompts.snapshot() if prompts else {})
    return messages


def assemble_image_messages(
    messages: list[dict[str, str]], *image_parts: dict[str, Any]
) -> list[dict[str, Any]]:
    """在最后一条用户消息中依次放置文字与图片部分；预览传入占位而非图片载荷。"""
    return [
        *messages[:-1],
        {
            "role": messages[-1]["role"],
            "content": [{"type": "text", "text": messages[-1]["content"]}, *image_parts],
        },
    ]


def _interleave_images(
    messages: list[dict[str, str]], request: OrganRequest
) -> list[dict[str, Any]]:
    """Flush each user text run at a producer-owned boundary and keep its trailing text."""
    layout = request.vision_layout
    assert layout is not None
    rendered: list[dict[str, Any]] = list(messages)
    cursor = 0
    for index, message in enumerate(messages[1:]):
        text = message["content"]
        parts: list[dict[str, Any]] = []
        start = 0
        while cursor < len(layout.offsets) and layout.offsets[cursor][0] == index:
            offset = layout.offsets[cursor][1]
            image = layout.images[cursor]
            if (
                message["role"] != "user"
                or not start < offset <= len(text)
                or image.location is None
                or not text[start:offset].endswith(image.source_label)
            ):
                raise ValueError("Invalid visual placement")
            parts.append({"type": "text", "text": text[start:offset]})
            encoded = base64.b64encode(image.data).decode("ascii")
            parts.append(
                {"type": "image_url", "image_url": {"url": f"data:{image.mime};base64,{encoded}"}}
            )
            start = offset
            cursor += 1
        if parts:
            if start < len(text):
                parts.append({"type": "text", "text": text[start:]})
            rendered[index + 1] = {"role": message["role"], "content": parts}
    if cursor != len(layout.images):
        raise ValueError("Unplaced visual input")
    return rendered


def conversational_routes(organ_id: str, routes: Sequence[ModelRoute]) -> tuple[ModelRoute, ...]:
    """按器官职责筛选配置好的对话、视觉和语音路线。"""
    return tuple(
        route
        for route in routes
        if route.model.kind in ("llm", "transcription")
        and route_eligible(organ_id, route.model, route.provider)
    )


class _SpeechFile(BytesIO):
    name = "voice.mp3"


def _probe_audio() -> BytesIO:
    class ProbeAudio(BytesIO):
        name = "probe.wav"

    audio = ProbeAudio()
    sample_rate = 16_000
    with wave.open(audio, "wb") as recording:
        recording.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
        recording.writeframes(bytes(2 * sample_rate))
    audio.seek(0)
    return audio


@dataclass(frozen=True)
class _RenderedRequest:
    """Provider arguments and billing inputs built from the same fitted sections."""

    kwargs: dict[str, Any]
    messages: list[dict[str, str]]
    static_system: str
    tool_names: set[str]
    tools_tag: str
    extra_bytes: int
    images_sent: int


class LLMOrgan:
    """调用大模型的真实器官：按 models.toml 里的顺序尝试模型，失败就顺延。"""

    def __init__(
        self,
        organ_id: str,
        routes: Sequence[ModelRoute],
        key_resolver: KeyResolver,
        completion: CompletionFunction | None = None,
        token_counter: TokenCounter | None = None,
        sleep: SleepFunction | None = None,
        *,
        prompts: PromptStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        circuit_breaker: ModelCircuitBreaker | None = None,
    ) -> None:
        llm_routes = conversational_routes(organ_id, routes)
        if routes and not llm_routes:
            # 启动时就报错，而不是等到第一次调用才发现这个器官无模型可用。
            raise ConfigError(f'器官 {organ_id} 没有可调用的对话模型（需要 kind = "llm" 的模型）。')
        self.organ_id = organ_id
        self._routes = llm_routes
        self._key_resolver = key_resolver
        # 非空真实器官在 prepare 工作线程加载，不能把首次导入留到事件循环。
        self._completion = completion
        # 远程调用要让 litellm 复用同一个带连接池的客户端（D132）；测试换成假的加载函数时
        # 这里可能拿不到真正的模块，就不设置。
        self._library: Any | None = None
        if self._completion is None and llm_routes:
            if organ_id == "voice":
                library = _import_litellm()
                self._library = library
                self._completion = library.atranscription
            else:
                self._completion = _load_litellm_completion()
                self._library = sys.modules.get("litellm")
        self._token_counter = token_counter or count_prompt_tokens
        self._sleep = sleep or asyncio.sleep
        self._prompts = prompts
        # 测试用的假网络；本地回环对话直连时传给共享客户端（D131）。
        self._transport = transport
        # 分时计费按请求时刻取价格（D134），时间一律从时钟对象取（D26）。
        self._clock = clock or SystemClock()
        self._circuit_breaker = circuit_breaker or ModelCircuitBreaker(
            CircuitBreakerConfig(), self._clock
        )

    @classmethod
    def from_config(
        cls,
        organ_id: str,
        config: ModelsConfig,
        key_resolver: KeyResolver,
        completion: CompletionFunction | None = None,
        token_counter: TokenCounter | None = None,
        sleep: SleepFunction | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
    ) -> Self:
        """按 models.toml 的配置创建某个器官。

        Args:
            organ_id: 器官名，比如 planner、replyer。
            config: 校验过的模型配置。
            key_resolver: 把环境变量名换成密钥的解析器。
            completion: 调用大模型的函数；不传就用 litellm。
            token_counter: 估算输入 token 数的函数；不传就用 litellm 的计数工具。
            sleep: 重试之间的等待函数；不传就用 asyncio.sleep。
            transport: 测试用的假网络；正式运行不传。
            clock: 分时计费用的时钟；不给就用真实时钟。

        Returns:
            这个器官的 LLMOrgan。

        Raises:
            ConfigError: 配置里没有这个器官，或者它没有对话模型。
        """
        return cls(
            organ_id,
            config.routes_for(organ_id),
            key_resolver,
            completion,
            token_counter,
            sleep,
            transport=transport,
            clock=clock,
            circuit_breaker=ModelCircuitBreaker(config.circuit_breaker, clock or SystemClock()),
        )

    async def process(self, request: OrganRequest) -> OrganResponse:
        """按偏好排好顺序（见 order_routes）尝试模型，返回第一个成功的回复。

        Args:
            request: 提示词和生物状态；生物状态只用来生成系统提示词。

        Returns:
            器官的建议。attempts 里是真正发出去的每一次请求，交给网关记账；
            metadata 里有模型名、token 用量和费用，给人看。

        Raises:
            OrganCallError: 所有模型都调用失败。它的 attempts 里同样带着每一次请求。
        """
        if not self._routes:
            raise OrganCallError(self.organ_id, ["未配置可用的模型"], [])
        media = request.media_bytes
        media_type = request.media_type
        if self.organ_id == "voice" and (not media or media_type != "audio/mpeg"):
            raise OrganCallError(self.organ_id, ["没有可转写的 MP3 语音"])
        if self.organ_id == "vlm" and (
            not media or media_type not in ("image/jpeg", "image/png", "image/gif", "image/webp")
        ):
            raise OrganCallError(self.organ_id, ["没有可识别的图片"])
        # Retry and fallback always start from this turn, never from a prior fit.
        request = replace(request, context=request.context.copy())
        layout = request.vision_layout
        overrides = (
            layout.overrides
            if layout and layout.overrides is not None
            else self._prompts.snapshot()
            if self._prompts
            else {}
        )
        failures: list[str] = []
        attempts: list[CallAttempt] = []
        skipped = 0
        for route in order_routes(self._routes, request.model_preference):
            attempts_before_route = len(attempts)
            try:
                text, tool_calls, attempt, images_sent = await self._call(
                    route, overrides, attempts, request
                )
            except asyncio.CancelledError:
                if attempts:
                    raise OrganCallCancelled(attempts) from None
                raise
            except ModelCircuitOpenError as failure:
                if len(attempts) > attempts_before_route:
                    failures.append(f"{route.model.name}：{attempts[-1].failure_reason}")
                failures.append(f"{route.model.name}：{failure}")
                skipped += 1
                continue
            except _RouteFailureError as failure:
                failures.append(f"{route.model.name}：{failure.reason}")
                logger.warning(
                    "器官 {} 的模型 {} 没能用：{}", self.organ_id, route.model.name, failure.reason
                )
                continue
            response = self._build_response(route, text, tool_calls, attempt, failures, attempts)
            response.metadata["vision_images_sent"] = images_sent
            return response
        raise OrganCallError(
            self.organ_id,
            failures,
            attempts,
            skipped_by_circuit=not attempts and skipped == len(failures),
        )

    def _estimate_usage(
        self, route: ModelRoute, messages: list[dict[str, str]], requests: int, extra_bytes: int = 0
    ) -> TokenUsage:
        """服务商没告诉我们用了多少时，按 06 号文档 12.3 节往多里估。

        Args:
            route: 这次走的模型路线，取 max_tokens 用。
            messages: 发出去的消息。
            requests: 估计实际发了几次请求。
            extra_bytes: 附件及工具协议的字节数，只在服务商没有提供用量时保守估算。

        Returns:
            估算的用量，known 为 False。
        """
        try:
            counted: object = self._token_counter(messages)
        except Exception:
            counted = None
        # 计数工具出错或给出的数不合理时，按字节数记：一个 token 至少对应一个字节，只多不少。
        if isinstance(counted, int) and not isinstance(counted, bool) and counted > 0:
            prompt_tokens = counted
        else:
            prompt_tokens = _byte_length(messages)
        completion_tokens = route.max_tokens or ASSUMED_COMPLETION_TOKENS
        return TokenUsage(
            prompt_tokens=(prompt_tokens + extra_bytes) * requests,
            completion_tokens=completion_tokens * requests,
            known=False,
        )

    def _render_attempt(
        self,
        route: ModelRoute,
        params: dict[str, Any],
        request: OrganRequest,
        overrides: Mapping[str, Template],
        stream: bool,
    ) -> _RenderedRequest:
        messages, static_system, system_suffix = render_messages(request, overrides)
        media = request.media_bytes
        media_type = request.media_type
        messages_for_call: list[dict[str, Any]] = messages
        tools: list[dict[str, Any]] | None = None
        tool_names: set[str] = set()
        tools_tag = "-"
        extra_bytes = len(media or b"")
        images_sent = 0
        kwargs: dict[str, Any]
        if self.organ_id == "voice":
            assert media is not None
            kwargs = {
                **params,
                "model": "openai/" + route.model.identifier,
                "file": _SpeechFile(media),
            }
        else:
            if self.organ_id == "vlm":
                assert media is not None and media_type is not None
                data_url = f"data:{media_type};base64,{base64.b64encode(media).decode('ascii')}"
                messages_for_call = assemble_image_messages(
                    messages, {"type": "image_url", "image_url": {"url": data_url}}
                )
            elif request.vision_layout is not None:
                if self.organ_id not in ("planner", "replyer") or not route.model.vision:
                    raise ValueError("Visual layout on an incompatible route")
                messages_for_call = _interleave_images(messages, request)
                images_sent = len(request.vision_images)
                extra_bytes += sum(len(image.data) for image in request.vision_images)
            elif (
                self.organ_id in ("planner", "replyer")
                and route.model.vision
                and request.vision_images
            ):
                images_sent = len(request.vision_images)
                parts: list[dict[str, Any]] = []
                for number, image in enumerate(request.vision_images, 1):
                    label = image.label(number, images_sent)
                    encoded = base64.b64encode(image.data).decode("ascii")
                    parts.extend(
                        (
                            {"type": "text", "text": label},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{image.mime};base64,{encoded}"},
                            },
                        )
                    )
                    extra_bytes += len(image.data) + len(label.encode("utf-8"))
                messages_for_call = assemble_image_messages(messages, *parts)
            if request.tools:
                tools = encode_tools(request.tools)
                tools_tag = blake2s(
                    json.dumps(tools, ensure_ascii=False, sort_keys=True).encode("utf-8"),
                    key=_PREFIX_FINGERPRINT_KEY,
                    digest_size=12,
                ).hexdigest()
                history = encode_tool_history(request.tool_history)
                messages_for_call = [*messages_for_call, *history]
                tool_names = {tool.name for tool in request.tools}
                extra_bytes += len(json.dumps((tools, history), ensure_ascii=False).encode("utf-8"))
            if route.provider.protocol == "anthropic":
                messages_for_call, tools = _apply_anthropic_cache_control(
                    messages_for_call,
                    tools,
                    static_system=static_system,
                    system_suffix=system_suffix,
                    has_tool_history=bool(request.tool_history),
                )
            kwargs = _chat_kwargs(
                route,
                params,
                messages_for_call,
                stream=stream,
                tools=tools,
                temperature=route.temperature,
                max_tokens=route.max_tokens,
                reasoning_effort=route.reasoning_effort,
                prompt_cache_key=f"aureus:{self.organ_id}",
            )
        return _RenderedRequest(
            kwargs, messages, static_system, tool_names, tools_tag, extra_bytes, images_sent
        )

    async def _call(
        self,
        route: ModelRoute,
        overrides: Mapping[str, Template],
        attempts: list[CallAttempt],
        request: OrganRequest,
    ) -> tuple[str, tuple[ToolCall, ...] | None, CallAttempt, int]:
        """对一条路线按服务商配置重试，熔断只看最终结果（D379）。

        重试由这里自己做，不交给 litellm（num_retries 固定为 0）：litellm 内部重试了
        几次看不到，账本只能按最多次估算；自己重试，每一次真正发出去的请求都有一条
        独立的记录（审查 H4）。

        Args:
            route: 这次走的模型路线。
            overrides: The prompt snapshot shared by every attempt.
            attempts: 失败的请求记在这里；成功的那次由返回值带出。
            request: 本轮的附件、工具和流式设置。

        Returns:
            回复文字、已解析的工具调用，以及成功的那次请求。

        Raises:
            _RouteFailureError: 这条路线没能用（重试用完、不值得重试，或密钥缺失）。
        """
        provider = route.provider
        stream = (request.stream or route.model.force_stream) and self.organ_id != "voice"
        prepare = request.prepare_media if self.organ_id in {"planner", "replyer"} else None
        vlm_current = request.vlm_current if self.organ_id == "vlm" else None
        observer = request.observe_media_attempt if prepare else None
        retries = 0
        empty_reason: str | None = None
        with self._circuit_breaker.attempt(self.organ_id, route) as permit:
            params = _provider_arguments(provider, self._key_resolver)
            while True:
                scope = (
                    observer(route.model.name, route.model.vision)
                    if observer
                    else nullcontext(None)
                )
                try:
                    with scope as dispatched:
                        try:
                            # A source may disappear while queued, during backoff or
                            # on a previous route. Cancellation keeps prior usage.
                            if vlm_current and not await vlm_current():
                                raise asyncio.CancelledError
                            update = await prepare(visual=route.model.vision) if prepare else None
                            fitted = update.apply(request) if update else request
                            if not route.model.vision and fitted.vision_layout is not None:
                                fitted = replace(fitted, vision_images=(), vision_layout=None)
                            if fitted.vision_layout:
                                rendered = await asyncio.to_thread(
                                    self._render_attempt, route, params, fitted, overrides, stream
                                )
                            else:
                                rendered = self._render_attempt(
                                    route, params, fitted, overrides, stream
                                )
                            images_sent = rendered.images_sent
                            if request.admit_dispatch:
                                await request.admit_dispatch()
                            if update and update.verify_dispatch:
                                # Encoding and admission may yield while a source is withdrawn.
                                await update.verify_dispatch()
                            if self.organ_id != "voice" and request.observe_dispatch:
                                request.observe_dispatch(
                                    rendered.kwargs["messages"],
                                    rendered.kwargs.get("tools"),
                                    fitted.vision_images[:images_sent],
                                )
                            if update and update.on_dispatch:
                                update.on_dispatch(images_sent)
                            if dispatched:
                                dispatched(images_sent)
                        except _RouteFailureError:
                            raise
                        except Exception as error:
                            if (
                                prepare
                                or vlm_current
                                or request.admit_dispatch
                                or request.vision_layout
                            ):
                                raise MediaPreparationError(error, attempts) from error
                            raise
                        result = await self._complete_request(
                            route,
                            rendered.kwargs,
                            rendered.messages,
                            attempts,
                            rendered.extra_bytes,
                            rendered.tool_names,
                            request.free_thought,
                            static_system=rendered.static_system,
                            tools_tag=rendered.tools_tag,
                        )
                except _RouteFailureError as failure:
                    if permit.probing:
                        permit.succeeded = False
                        raise
                    if failure.empty_reply:
                        if empty_reason is not None:
                            permit.succeeded = False
                            if empty_reason == REASONING_ONLY_REASON:
                                raise _RouteFailureError(empty_reason) from None
                            raise
                        empty_reason = failure.reason
                        if stream and not route.model.force_stream:
                            stream = False
                            continue
                    if not failure.retryable or retries >= provider.max_retry:
                        permit.succeeded = False
                        raise
                    retries += 1
                    logger.warning(
                        "器官 {} 的模型 {} 请求失败（{}），准备第 {} 次重试",
                        self.organ_id,
                        route.model.name,
                        failure.reason,
                        retries,
                    )
                    await self._sleep(RETRY_BACKOFF_SECONDS)
                else:
                    permit.succeeded = True
                    return *result, images_sent

    async def _complete_request(
        self,
        route: ModelRoute,
        kwargs: dict[str, Any],
        messages: list[dict[str, str]],
        attempts: list[CallAttempt],
        extra_bytes: int,
        tool_names: set[str],
        free_thought: bool = False,
        *,
        static_system: str,
        tools_tag: str,
    ) -> tuple[str, tuple[ToolCall, ...] | None, CallAttempt]:
        tools = ToolCallCollector(tool_names) if tool_names else None
        reasoning_only = False
        total_timeout = route.provider.timeout_seconds
        requested_at = self._clock.now()
        try:
            pending = _send_chat(
                route,
                self._completion,
                kwargs,
                library=self._library,
                transport=self._transport,
            )
            if kwargs.get("stream"):
                text, usage, reasoning_only = await _read_stream(
                    pending,
                    tools,
                    total_timeout=total_timeout,
                    first_chunk_timeout=route.provider.first_chunk_timeout,
                )
                tool_calls = tools.finish() if tools is not None else ()
            else:
                async with asyncio.timeout(total_timeout):
                    response = await pending
                if self.organ_id == "voice":
                    usage = extract_usage(response)
                    value = getattr(response, "text", None)
                    text = value.strip() if isinstance(value, str) and value.strip() else None
                    tool_calls = ()
                else:
                    text, usage, reasoning_only, tool_calls = _read_completion(response, tools)
                    if tools is None:
                        tool_calls = ()
        except asyncio.CancelledError:
            usage = self._estimate_usage(route, messages, 1, extra_bytes)
            attempts.append(model_attempt(route, usage, requested_at, CALL_CANCELLED_REASON))
            raise
        except Exception as error:
            reason = _failure_reason(error)
            if _rejected_before_processing(error):
                # 服务商明确拒绝，没有处理这个请求：不产生用量（06 号文档 12.3 节）。
                attempt = model_attempt(route, TokenUsage(), requested_at, reason)
            else:
                # 超时、断线这类失败，对方可能已经算完了：按一次请求估算。
                attempt = model_attempt(
                    route,
                    self._estimate_usage(route, messages, 1, extra_bytes),
                    requested_at,
                    reason,
                )
            attempts.append(attempt)
            # from None：不带上原始异常，免得追踪信息里带出请求头里的密钥。
            raise _RouteFailureError(reason, retryable=_retryable(error)) from None
        if tools is not None and tool_calls is None:
            logger.warning(
                "器官 {} 的模型 {} 工具调用无效：原因={} 详情={}",
                self.organ_id,
                route.model.name,
                tools.invalid_reason or "unknown",
                tools.invalid_detail or "-",
            )
        if not usage.known:
            usage = self._estimate_usage(route, messages, 1, extra_bytes)
        if self.organ_id != "voice":
            prefix = static_system.encode("utf-8")
            logger.debug(
                "model_prompt_measurement provider={} model={} organ={} prefix_bytes={} "
                "prefix_tag={} tools_tag={} prompt_tokens={} cached_tokens={}",
                route.provider.name,
                route.model.name,
                self.organ_id,
                len(prefix),
                blake2s(prefix, key=_PREFIX_FINGERPRINT_KEY, digest_size=12).hexdigest(),
                tools_tag,
                usage.prompt_tokens if usage.known else None,
                usage.cached_tokens if usage.cache_reported else None,
            )
        if text is None and tool_calls == () and (not free_thought or reasoning_only):
            # 已经用掉了 token 却没有可用内容（比如推理模型把 token 都花在
            # 思考上），这次请求照样要记账。D132：非流式空响应重试一次。
            reason = REASONING_ONLY_REASON if reasoning_only else EMPTY_REPLY_REASON
            attempts.append(model_attempt(route, usage, requested_at, reason))
            raise _RouteFailureError(reason, retryable=True, empty_reply=True)
        suggestion = (text or "") if tool_calls is not None or free_thought else ""
        return suggestion, tool_calls, model_attempt(route, usage, requested_at)

    def _build_response(
        self,
        route: ModelRoute,
        text: str,
        tool_calls: tuple[ToolCall, ...] | None,
        attempt: CallAttempt,
        failures: list[str],
        failed_attempts: list[CallAttempt],
    ) -> OrganResponse:
        return OrganResponse(
            organ_id=self.organ_id,
            suggestion=text,
            attempts=[*failed_attempts, attempt],
            tool_calls=tool_calls or (),
            metadata={
                "type": "llm",
                "model": route.model.name,
                "provider": route.provider.name,
                "prompt_tokens": attempt.prompt_tokens,
                "completion_tokens": attempt.completion_tokens,
                "cached_tokens": attempt.cached_tokens,
                "usage_known": not attempt.estimated,
                # 费用单位是元：cost 是这次成功调用的，wasted_cost 是前面
                # 失败的请求已经产生的。两者为 None 表示算不出来（没写价格，或用量
                # 是估算的），不是 0（D37）。
                "cost": attempt.cost,
                "wasted_cost": sum_costs(failed.cost for failed in failed_attempts),
                "failures_before_success": failures,
                **({"tool_calls_invalid": True} if tool_calls is None else {}),
            },
        )
