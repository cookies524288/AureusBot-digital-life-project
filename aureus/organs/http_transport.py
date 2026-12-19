"""提供商传输、连接池、流式解析和调用错误分类。"""

import asyncio
import atexit
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from functools import cache
from ipaddress import ip_address
from threading import Lock
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import httpx
from loguru import logger

from aureus.organs._offline_encoding import offline_encoding
from aureus.organs.api_keys import KeyResolver
from aureus.organs.interface import (
    ModelPreference,
    ToolCall,
)
from aureus.organs.llm_tools import ToolCallCollector
from aureus.organs.llm_usage import CALL_CANCELLED_REASON as CALL_CANCELLED_REASON
from aureus.organs.llm_usage import TokenUsage, extract_usage
from aureus.organs.model_config import (
    ModelConfig,
    ModelRoute,
    ProviderConfig,
    ProviderProtocol,
    supports_reasoning_off,
    without_reasoning_params,
)

# 调用大模型的函数。默认是 litellm.acompletion；测试时换成假的，不联网。
CompletionFunction = Callable[..., Awaitable[Any]]
# 重试之间的等待函数。默认是 asyncio.sleep；测试时换成不等待的。
SleepFunction = Callable[[float], Awaitable[None]]
# 估算输入 token 数的函数。默认是 count_prompt_tokens；测试时换成假的，结果固定。
TokenCounter = Callable[[list[dict[str, str]]], int]


def _has_reasoning(value: Any) -> bool:
    """推理内容在 litellm 里可能叫 reasoning_content，也可能是 reasoning（D127）。"""
    for field in ("reasoning_content", "reasoning"):
        text = getattr(value, field, None)
        if isinstance(text, str) and text.strip():
            return True
    return False


class _FirstChunkTimeoutError(Exception):
    """流式请求在首包时限内没有收到数据（D131、D148）。"""


@dataclass
class _StreamProgress:
    """流式读取进度：是否收到过数据块，用来判断首包超时能否回退（D131）。"""

    received: bool = False


async def _read_stream(
    open_stream: Awaitable[Any],
    tools: ToolCallCollector | None = None,
    on_first_output: Callable[[], None] | None = None,
    *,
    total_timeout: float,
    first_chunk_timeout: float | None,
    progress: _StreamProgress | None = None,
) -> tuple[str | None, TokenUsage, bool]:
    """读取流式响应：正文、用量，以及有没有收到推理内容。

    Args:
        open_stream: 打开 litellm 或回环直连网关的流；拿到响应头也算在首包等待里。
        tools: 收集工具调用的收集器；不需要时传 None。
        on_first_output: 第一次收到非空正文或推理内容时调用一次，测速用它记延迟。
        total_timeout: 整个请求的最长秒数。
        first_chunk_timeout: 从发出请求到第一个数据块的最长秒数；None 表示只用总时限。
        progress: 记录是否收到过任何数据块，测速用它判断首包超时能否回退。

    Returns:
        去掉首尾空白的正文（没有正文时为 None）、用量、是否收到过推理内容。
    """
    pieces: list[str] = []
    usage = TokenUsage(known=False)
    reasoning = False
    first_output = False
    waiting_for_first = first_chunk_timeout is not None
    started = asyncio.get_running_loop().time()
    deadline = asyncio.timeout_at(started + (first_chunk_timeout or total_timeout))
    try:
        async with deadline, AsyncExitStack() as stack:
            stream = await open_stream
            stack.push_async_callback(stream.aclose)
            async for chunk in stream:
                if waiting_for_first:
                    deadline.reschedule(started + total_timeout)
                    waiting_for_first = False
                if progress is not None:
                    progress.received = True
                if chunk.choices:
                    choice = chunk.choices[0]
                    delta = choice.delta
                    content = getattr(delta, "content", None)
                    if isinstance(content, str):
                        pieces.append(content)
                    visible = isinstance(content, str) and bool(content.strip())
                    if getattr(delta, "tool_calls", None):
                        # 工具调用也是第一段输出，测速要把它算进首包延迟（3.53）。
                        visible = True
                    if _has_reasoning(delta):
                        reasoning = True
                        visible = True
                    if visible and not first_output:
                        first_output = True
                        if on_first_output is not None:
                            on_first_output()
                    if tools is not None:
                        tools.read_choice(choice, stream=True)
                actual = extract_usage(chunk)
                if actual.known:
                    usage = actual
    except TimeoutError as error:
        if waiting_for_first and deadline.expired():
            raise _FirstChunkTimeoutError() from error
        raise
    return "".join(pieces).strip() or None, usage, reasoning


# 协议 → litellm 的模型前缀。openai/responses/ 触发 OpenAI Responses 协议；
# 四种写法都用 litellm 的 get_llm_provider 离线核对过。
LITELLM_PREFIX_BY_PROTOCOL: dict[ProviderProtocol, str] = {
    "openai": "openai/",
    "openai_responses": "openai/responses/",
    "anthropic": "anthropic/",
    "gemini": "gemini/",
}

# 失败原因的中文说明，按异常的类名匹配。只用类名、不用异常消息：
# 消息里可能回显请求内容或密钥（见 15 号文档第 4 节）。
FAILURE_REASON_BY_ERROR_NAME = {
    "_FirstChunkTimeoutError": "流式首包超时",
    "Timeout": "超时",
    "TimeoutError": "超时",
    "TimeoutException": "超时",
    "RateLimitError": "被限流",
    "AuthenticationError": "认证失败（密钥无效？）",
    "ContextWindowExceededError": "超出上下文长度",
    "APIConnectionError": "连不上服务商",
    "ConnectError": "连不上服务商",
    "NetworkError": "连不上服务商",
    "ProtocolError": "连不上服务商",
    "ServiceUnavailableError": "服务商暂时不可用",
    "InternalServerError": "服务商内部错误",
    "BadRequestError": "请求被拒绝（参数不被支持？）",
}

EMPTY_REPLY_REASON = "返回内容为空或格式异常"
# 只收到推理内容、没有可见正文时的说明（D127）：测速算模型可用，普通回复按空回复处理。
REASONING_ONLY_REASON = "只返回了推理内容，没有可见正文"
# 请求已经发出后被取消时的说明（D152）：用量照记，但取消不是服务商失败，不计入失败和压力。

# 服务商明确拒绝、没有处理这个请求的错误：这种失败记 0 token（06 号文档 12.3 节）。
# 其余错误（超时、连接中断、服务商内部错误、不认识的错误）可能已经用掉了 token，按估算记。
# 按类名匹配，沿继承链找：litellm 的 ContextWindowExceededError 继承自 BadRequestError，
# 也能匹配到。
REJECTED_BEFORE_PROCESSING_ERROR_NAMES = frozenset(
    {
        "AuthenticationError",
        "PermissionDeniedError",
        "RateLimitError",
        "BadRequestError",
        "NotFoundError",
        "UnprocessableEntityError",
    }
)

# 值得重试的错误：临时性的（超时、断线、服务商那边出问题），过一会可能就好了（D132）。
# 限流、认证失败、请求被拒和不认识的错误重试也不会成功，只会多花钱，直接换下一个模型。
# 按类名匹配，沿继承链找，理由同上。httpx 的 TimeoutException、NetworkError、ProtocolError
# 覆盖了直连路径的 ReadTimeout、ConnectError、RemoteProtocolError 等子类。
RETRYABLE_ERROR_NAMES = frozenset(
    {
        "_FirstChunkTimeoutError",
        "Timeout",
        "TimeoutError",
        "TimeoutException",
        "APIConnectionError",
        "ConnectError",
        "NetworkError",
        "ProtocolError",
        "ServiceUnavailableError",
        "InternalServerError",
    }
)
RETRY_BACKOFF_SECONDS = 1.0

# 没配置 max_tokens、又没返回用量时，输出按这么多 token 记。
# 宁可多记（D37）：常见对话模型默认的最大输出长度，大多不超过它。
ASSUMED_COMPLETION_TOKENS = 8192


class _RouteFailureError(Exception):
    """某一条路线没能用。retryable 表示值得对同一个模型再试一次。"""

    def __init__(self, reason: str, *, retryable: bool = False, empty_reply: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable
        self.empty_reply = empty_reply


def _failure_reason(error: Exception) -> str:
    # 直连路径自己判定的失败（比如返回体不是合法 JSON）已经带着中文说明。
    if isinstance(error, _RouteFailureError):
        return error.reason
    if isinstance(error, httpx.HTTPStatusError):
        return _http_status_reason(error.response.status_code)
    # 沿继承链找：litellm 的 Timeout 继承自 APIConnectionError，
    # 先匹配到更具体的那个。
    for error_class in type(error).__mro__:
        reason = FAILURE_REASON_BY_ERROR_NAME.get(error_class.__name__)
        if reason is not None:
            return reason
    return f"未知错误（{type(error).__name__}）"


def _http_status_reason(status: int) -> str:
    """把直连请求的 HTTP 状态码翻译成和 litellm 一致的失败说明。"""
    if status in (401, 403):
        return "认证失败（密钥无效？）"
    if status == 429:
        return "被限流"
    if status in (400, 404, 422):
        return "请求被拒绝（参数不被支持？）"
    if status >= 500:
        return "服务商内部错误"
    return f"服务商返回 HTTP {status}"


# 直连时这些 HTTP 状态码对应 litellm 的「明确拒绝」：请求没有被处理，不产生用量（D131）。
REJECTED_HTTP_STATUSES = frozenset({400, 401, 403, 404, 422, 429})


def _rejected_before_processing(error: Exception) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in REJECTED_HTTP_STATUSES
    return any(
        error_class.__name__ in REJECTED_BEFORE_PROCESSING_ERROR_NAMES
        for error_class in type(error).__mro__
    )


def _provider_arguments(provider: ProviderConfig, resolver: KeyResolver) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"timeout": provider.timeout_seconds, "num_retries": 0}
    if provider.base_url is not None:
        kwargs["api_base"] = provider.base_url
    if provider.api_key_ref is not None or provider.api_key_env is not None:
        key = (
            resolver.get_vault(provider.api_key_ref)
            if provider.api_key_ref is not None
            else resolver.get(provider.api_key_env or "")
        )
        if key is None:
            raise _RouteFailureError(
                "引用的 API key 不存在或类型不匹配"
                if provider.api_key_ref is not None
                else f"密钥缺失（{provider.api_key_env} 没有填写）"
            )
        kwargs["api_key"] = key.get_secret_value()
    return kwargs


def _retryable(error: Exception) -> bool:
    status = (
        error.response.status_code
        if isinstance(error, httpx.HTTPStatusError)
        else getattr(error, "status_code", None)
    )
    if isinstance(status, int) and 400 <= status < 600:
        return status >= 500
    if isinstance(error, ConnectionError):
        return True
    return any(error_class.__name__ in RETRYABLE_ERROR_NAMES for error_class in type(error).__mro__)


def _byte_length(messages: list[dict[str, str]]) -> int:
    # 计数工具出错时的退路：一个 token 至少对应一个字节，按字节数记只会多不会少。
    return sum(len(text.encode("utf-8")) for message in messages for text in message.values())


_LITELLM_IMPORT_LOCK = Lock()


def _import_litellm() -> Any:
    with _LITELLM_IMPORT_LOCK:
        return _initialize_litellm()


@cache
def _initialize_litellm() -> Any:
    # 放在函数里导入：litellm 导入很慢，只有真正用到时才付这个代价。
    import logging

    with offline_encoding():
        import litellm.litellm_core_utils.default_encoding

    # 不让 litellm 去 HuggingFace 下载分词器：会联网，还会把缓存写到用户目录、
    # 落在数据根目录之外（D38）。随包带的 tiktoken 分词表就够估算用了。
    litellm.disable_hf_tokenizer_download = True
    # litellm 给自己的日志器挂了往终端输出的处理器；日志已经统一转给 loguru
    # （过密钥过滤、进日志文件），留着它们，终端里每条会打两遍。只摘处理器，日志照样向上传。
    for name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy"):
        logging.getLogger(name).handlers.clear()
    return litellm


def count_prompt_tokens(messages: list[dict[str, str]]) -> int:
    """用 litellm 的计数工具估算输入的 token 数（06 号文档 12.3 节）。

    只用随包带的 tiktoken 分词表，不联网。不同模型的分词方式不同，这里只是估算。

    Args:
        messages: 发给模型的消息。

    Returns:
        估算的 token 数。
    """
    return _import_litellm().token_counter(model="", messages=messages)


def _read_text(response: Any) -> str | None:
    try:
        text = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError):
        return None
    return text.strip() if isinstance(text, str) and text.strip() else None


def _read_reasoning(response: Any) -> bool:
    """非流式响应里有没有推理内容；只用来判断可用性和写失败说明，不当正文（D127）。"""
    try:
        message = response.choices[0].message
    except (AttributeError, IndexError, TypeError):
        return False
    return _has_reasoning(message)


# 只有 OpenAI Responses 协议有原生联网搜索工具（D134）。
NATIVE_WEB_SEARCH_TOOL = {"type": "web_search"}
# 这些参数不直接进请求体：model 要换成服务商的标识，其余只给客户端。
NON_BODY_KWARGS = frozenset({"model", "timeout", "num_retries", "api_base", "api_key"})

# 同一条配置只提醒一次，避免每次请求都刷同一条日志（D134）。
_WARNED_WEB_SEARCH_MODELS: set[str] = set()
_WARNED_EXTRA_PARAM_CONFLICTS: set[tuple[str, str]] = set()


def _warn_web_search_ignored(route: ModelRoute) -> None:
    """协议不支持原生联网搜索时说明一次，不改变请求（D134）。"""
    if route.model.name in _WARNED_WEB_SEARCH_MODELS:
        return
    _WARNED_WEB_SEARCH_MODELS.add(route.model.name)
    logger.warning(
        "模型 {} 开启了联网搜索，但协议 {} 没有原生搜索工具，已忽略（D134）。",
        route.model.name,
        route.provider.protocol,
    )


def _merge_extra_params(
    kwargs: dict[str, Any], model: ModelConfig, extra_params: dict[str, Any]
) -> None:
    """把额外参数合并进请求；和显式字段冲突时保留显式字段（D134）。"""
    for key, value in extra_params.items():
        if key in kwargs:
            if kwargs[key] == value:
                continue
            token = (model.name, key)
            if token not in _WARNED_EXTRA_PARAM_CONFLICTS:
                _WARNED_EXTRA_PARAM_CONFLICTS.add(token)
                logger.warning(
                    "模型 {} 的额外参数 {} 和显式请求字段冲突，按显式字段发送（D134）。",
                    model.name,
                    key,
                )
            continue
        kwargs[key] = value


def _is_official_openai_endpoint(protocol: ProviderProtocol, base_url: str | None) -> bool:
    """Return True only for OpenAI protocols targeting api.openai.com or the default URL."""
    if protocol not in ("openai", "openai_responses"):
        return False
    if base_url is None:
        return True
    endpoint = urlsplit(base_url)
    return endpoint.scheme == "https" and endpoint.netloc == "api.openai.com"


def _apply_anthropic_cache_control(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    *,
    static_system: str,
    system_suffix: str,
    has_tool_history: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]] | None]:
    """Attach ephemeral cache breakpoints for Anthropic requests without mutating inputs (D434)."""
    updated_messages = list(messages)
    if updated_messages and updated_messages[0].get("role") == "system":
        if static_system:
            blocks: list[dict[str, Any]] = [
                {
                    "type": "text",
                    "text": static_system,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
            if system_suffix:
                blocks.append({"type": "text", "text": system_suffix})
        else:
            blocks = [
                {
                    "type": "text",
                    "text": updated_messages[0]["content"],
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        updated_messages[0] = {**updated_messages[0], "content": blocks}
    updated_tools = list(tools) if tools is not None else None
    if updated_tools:
        updated_tools[-1] = {**updated_tools[-1], "cache_control": {"type": "ephemeral"}}
    if (
        has_tool_history
        and updated_messages
        and updated_messages[-1].get("role") == "tool"
    ):
        updated_messages[-1] = {
            **updated_messages[-1],
            "cache_control": {"type": "ephemeral"},
        }
    return updated_messages, updated_tools


def _chat_kwargs(
    route: ModelRoute,
    params: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    stream: bool = False,
    tools: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    prompt_cache_key: str | None = None,
) -> dict[str, Any]:
    """组装一次对话请求的参数，模型测试与普通调用共用（D132）。

    Args:
        route: 这次走的模型路线，决定模型前缀和协议。
        params: 服务商参数（超时、地址、密钥），来自 `_provider_arguments`。
        messages: 发出去的消息。
        stream: 是否流式请求；只有确实需要首包观察的调用才开（D132）。
        tools: 已编码的工具声明；没有工具时为 None。
        temperature: 采样温度；None 表示不传。
        max_tokens: 输出上限；None 表示不传。
        reasoning_effort: 器官或测速指定的等级；None 表示继承模型配置。
        prompt_cache_key: Stable cache routing key sent only to official OpenAI endpoints (D434).

    Returns:
        litellm 风格的请求参数；直连时由 `_send_chat` 从中取出请求体。
    """
    kwargs: dict[str, Any] = {
        **params,
        "model": LITELLM_PREFIX_BY_PROTOCOL[route.provider.protocol] + route.model.identifier,
        "messages": messages,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    extra_params = route.model.extra_params
    effort = (
        reasoning_effort if reasoning_effort is not None else extra_params.get("reasoning_effort")
    )
    if effort == "none":
        if not supports_reasoning_off(
            route.provider.protocol, route.provider.base_url, route.model.identifier
        ):
            raise _RouteFailureError("此模型未验证支持关闭思考，请选择模型默认或支持的等级")
        if route.provider.protocol == "anthropic":
            kwargs["thinking"] = {"type": "disabled"}
        else:
            kwargs["reasoning_effort"] = effort
    elif effort not in (None, "default"):
        kwargs["reasoning_effort"] = effort
    if effort is not None:
        extra_params = without_reasoning_params(extra_params)
        if reasoning_effort not in (None, "none", "default") and (
            model_effort := route.model.extra_params.get("reasoning_effort")
        ) not in (None, "default"):
            extra_params["reasoning_effort"] = model_effort
    if stream:
        kwargs["stream"] = True
        # 只有 OpenAI 协议的流式响应带用量；其它协议不开这个选项。
        if route.provider.protocol == "openai":
            kwargs["stream_options"] = {"include_usage": True}
    if route.model.web_search:
        if route.provider.protocol == "openai_responses":
            tools = [*(tools or []), dict(NATIVE_WEB_SEARCH_TOOL)]
        else:
            _warn_web_search_ignored(route)
    if tools is not None:
        kwargs["tools"] = tools
    if (
        prompt_cache_key
        and _is_official_openai_endpoint(route.provider.protocol, route.provider.base_url)
        and "prompt_cache_key" not in extra_params
    ):
        kwargs["prompt_cache_key"] = prompt_cache_key
    _merge_extra_params(kwargs, route.model, extra_params)
    return kwargs


def _read_completion(
    response: Any, tools: ToolCallCollector | None = None
) -> tuple[str | None, TokenUsage, bool, tuple[ToolCall, ...] | None]:
    """读取非流式响应：正文、用量、是否只有推理内容、工具调用（D127、D132）。

    模型测试与普通调用共用这一套解析。正文只取 `choices[0].message.content`，
    推理内容不当正文；工具调用交给同一个收集器，声明和校验与流式路径一致。
    """
    usage = extract_usage(response)
    text = _read_text(response)
    reasoning_only = _read_reasoning(response)
    tool_calls: tuple[ToolCall, ...] | None = None
    if tools is not None:
        choices = getattr(response, "choices", None)
        if choices:
            tools.read_choice(choices[0], stream=False)
        tool_calls = tools.finish()
    return text, usage, reasoning_only, tool_calls


def _load_litellm_completion() -> CompletionFunction:
    # 创建真实器官发生在启动阶段，不在心跳循环里，导入慢一点不要紧。
    return _import_litellm().acompletion


@dataclass
class _SharedClientEntry:
    """同一个事件循环里共用的一条 HTTP 客户端（D128、D131）。"""

    loop: asyncio.AbstractEventLoop
    transport: httpx.AsyncBaseTransport | None
    trust_env: bool
    client: httpx.AsyncClient


_SHARED_CLIENTS: list[_SharedClientEntry] = []


def _shared_client(
    transport: httpx.AsyncBaseTransport | None, *, trust_env: bool, provider: str
) -> httpx.AsyncClient:
    """取得当前事件循环共用的 HTTP 客户端，保留连接池（D128、D131）。

    客户端绑定事件循环，不能跨循环共用，所以按循环分开；transport 只用于测试。
    """
    loop = asyncio.get_running_loop()
    for entry in _SHARED_CLIENTS:
        if (
            entry.loop is loop
            and entry.transport is transport
            and entry.trust_env is trust_env
            and not entry.client.is_closed
        ):
            logger.debug("model_http_client provider={} reused=true", provider)
            return entry.client
    client = httpx.AsyncClient(transport=transport, trust_env=trust_env)
    _SHARED_CLIENTS.append(_SharedClientEntry(loop, transport, trust_env, client))
    logger.debug("model_http_client provider={} reused=false", provider)
    return client


async def close_shared_clients() -> None:
    """关闭当前事件循环里共用的 HTTP 客户端（D128、D131）。"""
    loop = asyncio.get_running_loop()
    for entry in list(_SHARED_CLIENTS):
        if entry.loop is loop:
            _SHARED_CLIENTS.remove(entry)
            await entry.client.aclose()


def _close_shared_clients_at_exit() -> None:
    """进程退出时关闭所有还开着的共享客户端（D128）。

    正式运行的 asyncio.run 结束时，事件循环已经关闭，不能再在里面等待；
    这里用一个短循环关闭连接池。仍在别的线程运行的循环交给它自己收尾。
    """
    entries = list(_SHARED_CLIENTS)
    _SHARED_CLIENTS.clear()
    for entry in entries:
        if entry.client.is_closed or entry.loop.is_running():
            continue
        try:
            asyncio.run(entry.client.aclose())
        except Exception as error:
            logger.debug("退出时关闭共享客户端失败：{}", type(error).__name__)


atexit.register(_close_shared_clients_at_exit)


def _request_time() -> float:
    """直连请求的计时点；测试可以换成假时钟（D128）。"""
    return asyncio.get_running_loop().time()


async def _post_embeddings(
    base: str,
    payload: dict[str, Any],
    params: dict[str, Any],
    *,
    provider: str,
    transport: httpx.AsyncBaseTransport | None = None,
    local: bool = False,
    on_request: Callable[[float], None] | None = None,
) -> Any:
    """直接请求 OpenAI 兼容的 `/embeddings`，形状与 litellm 的嵌入响应一致（D128）。

    Args:
        base: 服务商地址，末尾不带斜杠。
        payload: 请求体。
        params: 服务商参数，提供超时和可选的 API 密钥。
        provider: 配置中的服务商名，仅用于连接池复用日志。
        transport: 测试用的假网络；正式运行传 None。
        local: 回环免费端点，不使用环境里的代理。
        on_request: 收到完整响应后回调这次请求的耗时（秒），测速用。

    Returns:
        带 data 和 usage 的响应；data 由调用方校验。
    """
    headers = {"Authorization": "Bearer " + params["api_key"]} if "api_key" in params else {}
    client = _shared_client(transport, trust_env=not local, provider=provider)
    started = _request_time() if on_request is not None else 0.0
    response = await client.post(
        base + "/embeddings", headers=headers, json=payload, timeout=params["timeout"]
    )
    if on_request is not None:
        on_request(_request_time() - started)
    response.raise_for_status()
    try:
        result = response.json()
    except ValueError as error:
        raise _RouteFailureError(EMPTY_REPLY_REASON) from error
    if not isinstance(result, dict):
        raise _RouteFailureError(EMPTY_REPLY_REASON)
    usage = result.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return SimpleNamespace(
        data=result.get("data"),
        usage=SimpleNamespace(
            prompt_tokens=usage.get("prompt_tokens", usage.get("total_tokens")),
            completion_tokens=0,
        ),
    )


def _tool_call_object(raw: Any) -> Any:
    """把 OpenAI 的 tool_calls 转成 litellm 那样的属性形状（D131）。"""
    if not isinstance(raw, dict):
        return raw
    function = raw.get("function")
    function_object = SimpleNamespace(name=None, arguments=None)
    if isinstance(function, dict):
        function_object = SimpleNamespace(
            name=function.get("name"), arguments=function.get("arguments")
        )
    fields = {key: raw[key] for key in ("id", "index", "type") if key in raw}
    return SimpleNamespace(**fields, function=function_object)


def _usage_object(raw: Any) -> SimpleNamespace | None:
    """把 OpenAI 的 usage 转成 `extract_usage` 认识的形状；缺字段保持 None。"""
    if not isinstance(raw, dict):
        return None
    details = raw.get("prompt_tokens_details")
    return SimpleNamespace(
        prompt_tokens=raw.get("prompt_tokens"),
        completion_tokens=raw.get("completion_tokens"),
        prompt_tokens_details=(
            SimpleNamespace(cached_tokens=details.get("cached_tokens"))
            if isinstance(details, dict)
            else None
        ),
    )


def _chat_message(message: dict[str, Any]) -> SimpleNamespace:
    """把 OpenAI 的 message 或 delta 转成 litellm 那样的对象（D131）。"""
    fields: dict[str, Any] = {"content": message.get("content")}
    for name in ("reasoning_content", "reasoning"):
        if name in message:
            fields[name] = message[name]
    calls = message.get("tool_calls")
    if calls is not None:
        fields["tool_calls"] = (
            [_tool_call_object(call) for call in calls] if isinstance(calls, list) else calls
        )
    return SimpleNamespace(**fields)


def _chat_response(result: dict[str, Any]) -> Any:
    """把非流式 `/chat/completions` 返回体转成 litellm 的响应形状（D131）。"""
    choices: list[SimpleNamespace] = []
    raw_choices = result.get("choices")
    if isinstance(raw_choices, list):
        for raw in raw_choices:
            if not isinstance(raw, dict):
                continue
            message = raw.get("message")
            choices.append(
                SimpleNamespace(message=_chat_message(message if isinstance(message, dict) else {}))
            )
    response = SimpleNamespace(choices=choices)
    usage = _usage_object(result.get("usage"))
    if usage is not None:
        response.usage = usage
    return response


def _stream_chunk(result: dict[str, Any]) -> Any:
    """把一条流式 `/chat/completions` 数据转成 litellm 的流式分片形状（D131）。"""
    choices: list[SimpleNamespace] = []
    raw_choices = result.get("choices")
    if isinstance(raw_choices, list):
        for raw in raw_choices:
            if not isinstance(raw, dict):
                continue
            delta = raw.get("delta")
            choices.append(
                SimpleNamespace(
                    delta=_chat_message(delta if isinstance(delta, dict) else {}),
                    finish_reason=raw.get("finish_reason"),
                )
            )
    chunk = SimpleNamespace(choices=choices)
    usage = _usage_object(result.get("usage"))
    if usage is not None:
        chunk.usage = usage
    return chunk


def _chat_headers(api_key: str | None) -> dict[str, str]:
    return {"Authorization": "Bearer " + api_key} if api_key else {}


async def _post_chat(
    client: httpx.AsyncClient,
    base: str,
    payload: dict[str, Any],
    timeout: float,
    *,
    api_key: str | None = None,
    on_request: Callable[[float], None] | None = None,
) -> Any:
    """直接请求回环 OpenAI 兼容网关的 `/chat/completions`（D131）。

    Args:
        client: 当前事件循环的回环 HTTP 客户端。
        base: 服务商地址，末尾不带斜杠。
        payload: 请求体。
        timeout: 服务商配置的超时（秒）。
        api_key: 有密钥时放进 Authorization 头。
        on_request: 收到完整响应后回调这次请求的耗时（秒），测速用。

    Returns:
        与 litellm 非流式响应形状一致的响应。
    """
    started = _request_time() if on_request is not None else 0.0
    response = await client.post(
        base + "/chat/completions",
        headers=_chat_headers(api_key),
        json=payload,
        timeout=timeout,
    )
    if on_request is not None:
        on_request(_request_time() - started)
    response.raise_for_status()
    try:
        result = response.json()
    except ValueError as error:
        raise _RouteFailureError(EMPTY_REPLY_REASON) from error
    if not isinstance(result, dict):
        raise _RouteFailureError(EMPTY_REPLY_REASON)
    return _chat_response(result)


async def _direct_chat_stream(
    client: httpx.AsyncClient,
    base: str,
    payload: dict[str, Any],
    timeout: float,
    *,
    api_key: str | None = None,
) -> AsyncIterator[Any]:
    """直接读取回环 OpenAI 兼容网关的流式 `/chat/completions`（D131）。"""
    async with client.stream(
        "POST",
        base + "/chat/completions",
        headers=_chat_headers(api_key),
        json=payload,
        timeout=timeout,
    ) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line.removeprefix("data:").strip()
            if not data:
                continue
            if data == "[DONE]":
                break
            try:
                result = json.loads(data)
            except ValueError as error:
                raise _RouteFailureError(EMPTY_REPLY_REASON) from error
            if not isinstance(result, dict):
                raise _RouteFailureError(EMPTY_REPLY_REASON)
            yield _stream_chunk(result)


def _share_remote_client(
    library: Any | None, transport: httpx.AsyncBaseTransport | None, provider: str
) -> None:
    """让 litellm 的 OpenAI 兼容调用复用同一个带连接池的远程客户端（D132）。

    远程客户端沿用环境里的代理设置（trust_env=True）；本地回环另走直连，不经过这里。
    litellm 的其它协议由它自己按服务商缓存连接池。
    """
    if library is not None and getattr(library, "__name__", "") == "litellm":
        library.aclient_session = _shared_client(transport, trust_env=True, provider=provider)


async def _send_chat(
    route: ModelRoute,
    completion: CompletionFunction | None,
    kwargs: dict[str, Any],
    *,
    library: Any | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    on_request: Callable[[float], None] | None = None,
) -> Any:
    """按路线发出一次对话请求：回环 OpenAI 兼容服务商直连，其余走 litellm（D131）。

    Args:
        route: 这次走的模型路线。
        completion: litellm 的调用函数；本地直连时用不到，可以是 None。
        kwargs: litellm 风格的请求参数（模型、消息、超时等）。
        library: 已导入的 litellm 模块，用来设置共享的远程客户端；测试的假模块不算。
        transport: 测试用的假网络；正式运行传 None。
        on_request: 直连非流式请求的耗时回调，测速用。

    Returns:
        非流式响应，或可直接读取的流式响应。
    """
    endpoint = local_chat_endpoint(route)
    if endpoint is None:
        assert completion is not None  # 远程路线在构造器官时已加载 litellm。
        _share_remote_client(library, transport, route.provider.name)
        return await completion(**kwargs)
    # 除了不进请求体的参数，其余都原样带上：额外参数、思考等级等新字段
    # 不需要在这里逐个登记（D134）。
    payload = {key: value for key, value in kwargs.items() if key not in NON_BODY_KWARGS}
    payload["model"] = route.model.identifier
    timeout = kwargs["timeout"]
    api_key = kwargs.get("api_key")
    client = _shared_client(transport, trust_env=False, provider=route.provider.name)
    if payload.get("stream"):
        return _direct_chat_stream(client, endpoint, payload, timeout, api_key=api_key)
    return await _post_chat(
        client, endpoint, payload, timeout, api_key=api_key, on_request=on_request
    )


def _loopback_endpoint(base_url: str | None) -> str | None:
    """校验回环地址并返回规范化的服务商地址；不解析 DNS、不走代理（D101）。"""
    if not base_url:
        return None
    try:
        url = httpx.URL(base_url)
        host = "127.0.0.1" if url.host == "localhost" else url.host
        if (
            url.scheme not in ("http", "https")
            or url.userinfo
            or url.query
            or url.fragment
            or not ip_address(host).is_loopback
            or "%" in host
        ):
            return None
    except (ValueError, httpx.InvalidURL):
        return None
    return str(url.copy_with(host=host)).rstrip("/")


def local_expression_endpoint(route: ModelRoute) -> str | None:
    """只接受明确的免费 OpenAI 兼容回环端点；不用代理、跳转或 DNS（D101）。"""
    provider, model = route.provider, route.model
    if (
        model.kind != "embedding"
        or provider.protocol not in ("openai", "openai_responses")
        or any((model.price_in, model.price_out, model.price_cache_in))
    ):
        return None
    return _loopback_endpoint(provider.base_url)


def local_chat_endpoint(route: ModelRoute) -> str | None:
    """回环地址的 OpenAI 兼容对话服务商直连 `/chat/completions`（D131）。

    只接受 openai 协议：openai_responses 走的是另一套接口，保持原路径。
    """
    if route.model.kind != "llm" or route.provider.protocol != "openai":
        return None
    return _loopback_endpoint(route.provider.base_url)


def order_routes[T](routes: Sequence[T], preference: ModelPreference) -> list[T]:
    """按偏好排出尝试的顺序（D59）。

    从偏好对应的位置开始往后（更便宜）试，都不行再从那里往前（更贵）试。
    比如四个模型、从第二个开始：2、3、4、1。只有一个模型时，什么偏好都只用它。

    Args:
        routes: 配置里的模型，按从贵到便宜排。
        preference: 从哪里开始。

    Returns:
        尝试的顺序，每个模型正好出现一次。
    """
    if not routes:
        return []
    last = len(routes) - 1
    start = {
        ModelPreference.PREFERRED: 0,
        ModelPreference.CHEAPER: min(1, last),
        ModelPreference.CHEAPEST: last,
    }[preference]
    return [*routes[start:], *reversed(routes[:start])]
