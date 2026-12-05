"""提供商模型测速与能力探测（D24）。"""


# 模型测速的提示词、工具定义与测试图片移植自 MaiBot 1.3.15（GPL-3.0），
# 固定提交 062d45c 的 src/webui/routers/model.py；按本项目的逐项能力探测
# 拆分调用，来源、改动与许可见 THIRD_PARTY.md。

import asyncio
import base64
import json
from collections.abc import Sequence
from typing import Any

import httpx

from aureus.common.clock import Clock, SystemClock
from aureus.organs.api_keys import KeyResolver
from aureus.organs.embedding_organ import (
    EmbeddingOrgan,
    _read_embedding_batch,
    _uses_image_embedding_data_uri,
)
from aureus.organs.http_transport import (
    EMPTY_REPLY_REASON,
    LITELLM_PREFIX_BY_PROTOCOL,
    REASONING_ONLY_REASON,
    CompletionFunction,
    _chat_kwargs,
    _failure_reason,
    _FirstChunkTimeoutError,
    _import_litellm,
    _provider_arguments,
    _read_completion,
    _read_stream,
    _rejected_before_processing,
    _RouteFailureError,
    _send_chat,
    _share_remote_client,
    _shared_client,
    _StreamProgress,
    local_chat_endpoint,
    local_expression_endpoint,
)
from aureus.organs.interface import (
    CallAttempt,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankRequest,
    RerankResponse,
    ToolCall,
)
from aureus.organs.llm_organ import (
    _probe_audio,
)
from aureus.organs.llm_tools import ToolCallCollector
from aureus.organs.llm_usage import TokenUsage, compute_cost, extract_usage
from aureus.organs.model_config import (
    ModelConfig,
    ModelRoute,
    ProviderConfig,
)
from aureus.organs.reranker_organ import (
    RerankerOrgan,
    _rerank_inputs,
)

_MODEL_TEST_INPUT = "Reply OK."
_RERANK_TEST_INPUT = RerankRequest("如何给植物浇水？", ("盆栽浇水指南", "曲奇烘焙步骤"), 1)
# 与 MaiBot 的模型测试一致（512）：给思考等级留出输出测试工具调用的空间。
_MODEL_TEST_MAX_TOKENS = 512
# 测速的流式请求最多等这么久要第一个数据块（D131）：本地网关可能既不返回数据也不结束。
# 它不是请求超时（D135）：没有首包就提前改走非流式，真正发出去的请求仍受服务商超时
# （默认 120 秒）限制。
PROBE_FIRST_CHUNK_TIMEOUT_SECONDS = 20.0

# MaiBot 1.3.15 模型测试使用的 32×32 PNG（固定提交 062d45c 的
# src/webui/routers/model.py）。原样移植，来源与许可见 THIRD_PARTY.md。
_MODEL_TEST_IMAGE_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAAXNSR0IArs4c6QAAAARn"
    "QU1BAACxjwv8YQUAAAAJcEhZcwAADsMAAA7DAcdvqGQAAABBSURBVFhH7c6hDQAgDEXB"
    "DstKjMkM4GsQBIq4Js9U/Fy0PmZlkR+vAwAA2AJOL+/lAAAAAAAAAP4H3A4AAKAcsAB+"
    "y6u1cyDAxAAAAABJRU5ErkJggg=="
)
_MODEL_TEST_IMAGE_URL = "data:image/png;base64," + _MODEL_TEST_IMAGE_BASE64
_MODEL_TEST_TOOL_NAME = "maibot_model_test_report"
# 与 MaiBot 的模型测试判定一致：没有名为测试工具的调用就算失败，不校验参数。
MODEL_TEST_TOOL_MISSING_REASON = f"模型未按要求调用测试工具 {_MODEL_TEST_TOOL_NAME}"
_MODEL_TEST_PROMPT_HEADER = (
    "你正在执行 MaiBot WebUI 的单模型能力测试。\n"
    "测试目标：确认模型可以读取普通文本，并可以按工具定义发起 tool call。\n"
)
_MODEL_TEST_IMAGE_INSTRUCTION = (
    "本次消息还附带了一张测试图片，请在工具参数 saw_image 中填 true，并简要描述图片。"
)
_MODEL_TEST_NO_IMAGE_INSTRUCTION = "本次消息没有附带图片，请在工具参数 saw_image 中填 false。"
_MODEL_TEST_PROMPT_FOOTER = (
    "请必须调用工具 maibot_model_test_report，不要只用普通文本回答。\n"
    "工具参数要求：status 填 ok，echo 填 maibot model test。"
)


def _model_test_prompt(*, with_image: bool) -> str:
    """按 MaiBot 的模型测试提示词生成文本；视觉测试附带图片说明。"""
    instruction = _MODEL_TEST_IMAGE_INSTRUCTION if with_image else _MODEL_TEST_NO_IMAGE_INSTRUCTION
    return _MODEL_TEST_PROMPT_HEADER + instruction + "\n" + _MODEL_TEST_PROMPT_FOOTER


def _model_test_tool() -> dict[str, Any]:
    """MaiBot 的模型测试工具，转成 OpenAI 的工具声明格式。"""
    return {
        "type": "function",
        "function": {
            "name": _MODEL_TEST_TOOL_NAME,
            "description": "回报 MaiBot WebUI 模型测试结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "description": "测试状态，成功时填 ok。",
                        "enum": ["ok"],
                    },
                    "echo": {
                        "type": "string",
                        "description": "文本回显，固定填 maibot model test。",
                    },
                    "saw_image": {
                        "type": "boolean",
                        "description": "本次请求中是否包含并识别了测试图片。",
                    },
                    "image_summary": {
                        "type": "string",
                        "description": "如果包含图片，简短描述图片内容；未包含图片时留空。",
                    },
                },
                "required": ["status", "echo", "saw_image"],
            },
        },
    }


def model_probe_inputs(model: ModelConfig) -> dict[str, dict[str, Any]]:
    """列出已声明的每项能力及其实际测试输入（提示词与图片按 MaiBot 移植，3.53）。"""
    if model.kind == "embedding":
        return {"embedding": {"input": [_MODEL_TEST_INPUT]}}
    if model.kind == "image_embedding":
        if _uses_image_embedding_data_uri(model):
            return {"image_embedding": {"input": [_MODEL_TEST_IMAGE_URL]}}
        return {"image_embedding": {"input": [{"image": _MODEL_TEST_IMAGE_BASE64}]}}
    if model.kind == "transcription":
        return {"transcription": {"file": "一秒静音 WAV"}}
    if model.kind == "reranker":
        return {"reranker": _rerank_inputs(_RERANK_TEST_INPUT)}
    message = {"role": "user", "content": _model_test_prompt(with_image=False)}
    probes: dict[str, dict[str, Any]] = {
        "text": {"messages": [message], "tools": [_model_test_tool()]}
    }
    if model.vision:
        probes["vision"] = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": _model_test_prompt(with_image=True)},
                        {"type": "image_url", "image_url": {"url": _MODEL_TEST_IMAGE_URL}},
                    ],
                }
            ],
            "tools": [_model_test_tool()],
        }
    probes["tools"] = {"messages": [message], "tools": [_model_test_tool()]}
    for level in model.reasoning_levels:
        probes["reasoning/" + level] = {
            "messages": [message],
            "tools": [_model_test_tool()],
            "reasoning_effort": level,
        }
    return probes


def _probe_usage(inputs: dict[str, Any], completion_tokens: int) -> TokenUsage:
    """测速拿不到可信用量时，按一次请求往多里估（06 号文档 12.3 节）。"""
    return TokenUsage(
        prompt_tokens=len(json.dumps(inputs).encode()),
        completion_tokens=completion_tokens,
        known=False,
    )


def _probe_reply(text: str | None, calls: Sequence[ToolCall], reasoning: bool) -> str:
    """测速结果里给人看的回复：优先列出工具调用，其次正文，最后推理内容说明。"""
    if calls:
        return json.dumps(
            [{"name": call.name, "arguments": call.arguments} for call in calls],
            ensure_ascii=False,
        )
    if text is not None:
        return text
    return REASONING_ONLY_REASON if reasoning else ""


def _probe_attempt(
    model: ModelConfig,
    provider: ProviderConfig,
    usage: TokenUsage,
    failure: str | None,
    clock: Clock,
) -> CallAttempt:
    return CallAttempt(
        model=model.name,
        provider=provider.name,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cached_tokens=usage.cached_tokens,
        estimated=not usage.known,
        succeeded=failure is None,
        failure_reason=failure,
        cost=0.0
        if usage.known and not (usage.prompt_tokens or usage.completion_tokens)
        else compute_cost(model, usage, clock.now()),
    )


async def probe_model(
    model: ModelConfig,
    provider: ProviderConfig,
    resolver: KeyResolver,
    capability: str | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Clock | None = None,
) -> OrganResponse:
    """测量首段正文（或推理内容）或向量的返回时间，报告一次调用的用量。

    Args:
        model: 要测的模型。
        provider: 模型所属的服务商。
        resolver: 密钥解析器。
        capability: 要测的能力；不给就按模型类型推断。
        transport: 测试用的假网络；正式运行传 None。
        clock: 计时和分时计费用的时钟；不给就用真实时钟。
    """
    organ_id = "model_test"
    the_clock = clock or SystemClock()
    if model.kind == "reranker":
        reranker = RerankerOrgan(
            organ_id,
            (ModelRoute(model, provider, None, None),),
            resolver,
            transport=transport,
            clock=the_clock,
        )
        request = _RERANK_TEST_INPUT.to_organ_request()
        request.organ_id = organ_id
        response = await reranker.process(request)
        ranking = RerankResponse.from_organ_response(response)
        response.suggestion = json.dumps(
            [{"index": score.index, "score": score.score} for score in ranking.scores]
        )
        return response
    if model.kind == "image_embedding":
        organ = EmbeddingOrgan(
            organ_id,
            [ModelRoute(model, provider, None, None)],
            resolver,
            transport=transport,
            clock=the_clock,
        )
        image = base64.b64decode(_MODEL_TEST_IMAGE_BASE64)
        measured: list[float] = []
        response = await organ.process(
            OrganRequest(organ_id, "", embedding_inputs=(image,)),
            on_request=measured.append,
        )
        response.suggestion = json.dumps(response.embeddings[0])
        response.metadata.update(latency_ms=round(measured[-1] * 1000), kind=model.kind)
        return response
    route = ModelRoute(model, provider, None, None)
    if model.kind == "embedding" and local_expression_endpoint(route) is not None:
        # 回环免费的嵌入直连，不导入也不经过 litellm（D128）。
        organ = EmbeddingOrgan(organ_id, [route], resolver, transport=transport, clock=the_clock)
        measured = []
        response = await organ.process(
            OrganRequest(organ_id, "", embedding_inputs=(_MODEL_TEST_INPUT,)),
            on_request=measured.append,
        )
        response.suggestion = json.dumps(response.embeddings[0])
        response.metadata.update(latency_ms=round(measured[-1] * 1000), kind=model.kind)
        return response
    try:
        params = _provider_arguments(provider, resolver)
    except _RouteFailureError as error:
        raise OrganCallError(organ_id, [error.reason]) from None
    embedding = model.kind == "embedding"
    transcription = model.kind == "transcription"
    capability = capability or (model.kind if embedding or transcription else "text")
    inputs = model_probe_inputs(model)[capability]
    reply = ""
    protocol = provider.protocol
    if transcription:
        if protocol not in ("openai", "openai_responses"):
            raise OrganCallError(organ_id, ["语音转写需要兼容 OpenAI 音频转写的服务商。"])
        protocol = "openai"
    if embedding:
        if protocol == "anthropic":
            raise OrganCallError(organ_id, ["Anthropic 协议没有嵌入接口。"])
        if protocol == "openai_responses":
            protocol = "openai"
    endpoint = None if embedding or transcription else local_chat_endpoint(route)
    # 回环 OpenAI 兼容对话直连，不导入 litellm（D131）；其余能力照旧走 litellm。
    library = None if endpoint is not None else await asyncio.to_thread(_import_litellm)
    if library is not None:
        # 嵌入、转写和远程对话都复用同一个远程客户端（D132）。
        _share_remote_client(library, transport, provider.name)
    completion: CompletionFunction | None = None
    if not embedding and not transcription and library is not None:
        completion = library.acompletion
    if endpoint is not None:
        # 先把共享客户端建好，测速延迟只从真正发出请求算起（D131）。
        _shared_client(transport, trust_env=False, provider=provider.name)
    params["model"] = LITELLM_PREFIX_BY_PROTOCOL[protocol] + model.identifier
    loop = asyncio.get_running_loop()
    started = loop.time()
    latency = None
    failure = None
    attempts: list[CallAttempt] = []

    def mark_latency() -> None:
        nonlocal latency
        if latency is None:
            latency = loop.time() - started

    usage = _probe_usage(inputs, 0 if embedding or transcription else _MODEL_TEST_MAX_TOKENS)
    try:
        if transcription:
            assert library is not None
            async with asyncio.timeout(provider.timeout_seconds):
                result = await library.atranscription(file=_probe_audio(), **params)
            if isinstance(result.text, str):
                latency = loop.time() - started
                reply = result.text.strip() or "接口已返回，静音没有可转写的文字。"
            actual = extract_usage(result)
            if actual.known:
                usage = actual
        elif embedding:
            assert library is not None
            async with asyncio.timeout(provider.timeout_seconds):
                result = await library.aembedding(**inputs, **params)
            vectors = _read_embedding_batch(result.data, 1)
            if vectors:
                latency = loop.time() - started
                reply = json.dumps(vectors[0])
            actual = extract_usage(result)
            if actual.known:
                usage = actual
        elif capability == "text":
            # 只有测速的首包观察需要流式；视觉和思考等级默认非流式（D132）。
            first_timeout = min(provider.timeout_seconds, PROBE_FIRST_CHUNK_TIMEOUT_SECONDS)
            progress = _StreamProgress()
            first_chunk_timed_out = False
            text: str | None = None
            reasoning = False
            tool_calls: tuple[ToolCall, ...] | None = None
            tool_specs = inputs.get("tools")
            collector = (
                ToolCallCollector({_MODEL_TEST_TOOL_NAME}) if tool_specs is not None else None
            )
            stream_kwargs = _chat_kwargs(
                route,
                params,
                inputs["messages"],
                stream=True,
                tools=tool_specs,
                max_tokens=_MODEL_TEST_MAX_TOKENS,
            )
            try:
                text, usage, reasoning = await _read_stream(
                    _send_chat(
                        route,
                        completion,
                        stream_kwargs,
                        library=library,
                        transport=transport,
                    ),
                    collector,
                    on_first_output=mark_latency,
                    total_timeout=provider.timeout_seconds,
                    first_chunk_timeout=first_timeout,
                    progress=progress,
                )
            except _FirstChunkTimeoutError:
                first_chunk_timed_out = True
            except TimeoutError:
                if progress.received:
                    raise
                # 服务商超时不超过 20 秒时首包超时与总超时同时到期，同样按首包超时处理。
                first_chunk_timed_out = True
            fallback_kwargs = _chat_kwargs(
                route,
                params,
                inputs["messages"],
                tools=tool_specs,
                max_tokens=_MODEL_TEST_MAX_TOKENS,
            )
            # 回退用新的收集器：流式那次即使留下了无效片段，也不影响非流式结果。
            fallback_collector = (
                ToolCallCollector({_MODEL_TEST_TOOL_NAME}) if tool_specs is not None else None
            )
            if first_chunk_timed_out:
                # 首包超时且没有任何数据：取消这次流式请求，按非流式重试一次（D131）。
                attempts.append(
                    _probe_attempt(
                        model,
                        provider,
                        _probe_usage(inputs, _MODEL_TEST_MAX_TOKENS),
                        "超时",
                        the_clock,
                    )
                )
                usage = _probe_usage(inputs, _MODEL_TEST_MAX_TOKENS)
                async with asyncio.timeout(provider.timeout_seconds):
                    result = await _send_chat(
                        route,
                        completion,
                        fallback_kwargs,
                        library=library,
                        transport=transport,
                    )
                text, actual, reasoning, tool_calls = _read_completion(result, fallback_collector)
                tool_calls = tool_calls or ()
                if actual.known:
                    usage = actual
                if text is not None or tool_calls or reasoning:
                    reply = _probe_reply(text, tool_calls, reasoning)
                    latency = loop.time() - started
            else:
                tool_calls = collector.finish() if collector is not None else ()
                reply = _probe_reply(text, tool_calls or (), reasoning)
                if text is None and not tool_calls:
                    # 流式没有正文和工具调用：同一请求去掉 stream 再试一次（D127）。
                    # 这次重试先按一次请求估算，拿到非流式响应的真实用量再覆盖。
                    if not usage.known:
                        usage = _probe_usage(inputs, _MODEL_TEST_MAX_TOKENS)
                    attempts.append(
                        _probe_attempt(
                            model,
                            provider,
                            usage,
                            REASONING_ONLY_REASON if reasoning else EMPTY_REPLY_REASON,
                            the_clock,
                        )
                    )
                    usage = _probe_usage(inputs, _MODEL_TEST_MAX_TOKENS)
                    async with asyncio.timeout(provider.timeout_seconds):
                        result = await _send_chat(
                            route,
                            completion,
                            fallback_kwargs,
                            library=library,
                            transport=transport,
                        )
                    text, actual, reasoning, tool_calls = _read_completion(
                        result, fallback_collector
                    )
                    tool_calls = tool_calls or ()
                    if actual.known:
                        usage = actual
                    if text is not None or tool_calls or reasoning:
                        reply = _probe_reply(text, tool_calls, reasoning)
                        latency = loop.time() - started
        else:
            # 工具、视觉和思考等级按 MaiBot 的测试工具判定，默认非流式（D132）。
            measured: list[float] = []
            collector = ToolCallCollector({_MODEL_TEST_TOOL_NAME})
            kwargs = _chat_kwargs(
                route,
                params,
                inputs["messages"],
                tools=inputs.get("tools"),
                max_tokens=_MODEL_TEST_MAX_TOKENS,
                reasoning_effort=inputs.get("reasoning_effort"),
            )
            async with asyncio.timeout(provider.timeout_seconds):
                result = await _send_chat(
                    route,
                    completion,
                    kwargs,
                    library=library,
                    transport=transport,
                    on_request=measured.append,
                )
            elapsed = measured[-1] if measured else loop.time() - started
            text, actual, reasoning, tool_calls = _read_completion(result, collector)
            if actual.known:
                usage = actual
            calls = tool_calls or ()
            reply = _probe_reply(text, calls, reasoning)
            if text is not None or calls or reasoning:
                latency = elapsed
            if not any(call.name == _MODEL_TEST_TOOL_NAME for call in calls):
                failure = MODEL_TEST_TOOL_MISSING_REASON
    except Exception as error:
        failure = _failure_reason(error)
        if _rejected_before_processing(error):
            usage = TokenUsage()
    if latency is None and failure is None:
        failure = EMPTY_REPLY_REASON
    attempts.append(_probe_attempt(model, provider, usage, failure, the_clock))
    if failure is not None:
        raise ModelProbeError(failure, attempts, reply)
    assert latency is not None
    return OrganResponse(
        organ_id,
        reply,
        metadata={"latency_ms": round(latency * 1000), "kind": model.kind},
        attempts=attempts,
    )


class ModelProbeError(OrganCallError):
    """保留已收到的测试回复，网关仍按失败尝试记账。"""

    def __init__(self, reason: str, attempts: Sequence[CallAttempt], reply: str) -> None:
        super().__init__("model_test", [reason], list(attempts))
        self.reply = reply
