"""器官接口与消息协议"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from enum import StrEnum
from string import Template
from typing import Any, Literal, Protocol

LOCAL_EXPRESSION_EMBEDDING = "local_expression_embedding"


class CallPurpose(StrEnum):
    """这次调用是为了什么。安全网关按它决定精力不够时放不放行（04 号文档第 4 节，D56）。"""

    # 回应用户：用户开口了，精力再低也要回应（只受月度上限约束）。
    USER_REPLY = "回应用户"
    # 可选的事：探索、闲聊、整理等没人在等的调用。默认值，忘了标时按这个处理，
    # 不确定就朝省的方向倒。
    OPTIONAL = "可选"


class ModelPreference(StrEnum):
    """从器官的模型列表哪里开始用（15 号文档第 5 节，D59）。

    列表按从贵到便宜排；精力越低，越从后面开始。开始的那个不行时，先往后找更便宜的，
    都不行再往前找更贵的：先省钱，实在不行也要回上话（月度上限仍由安全网关兜底）。
    """

    # 第一个，正常档用。
    PREFERRED = "首选"
    # 第二个（只有一个模型时就是它），节省档用。
    CHEAPER = "便宜一档"
    # 最后一个，低电量和透支保护用。
    CHEAPEST = "最便宜"


@dataclass(frozen=True)
class ToolDefinition:
    """调用方开放的一个函数工具；parameters 是参数的 JSON Schema。"""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """模型建议调用的工具；arguments 是已解码、尚未按工具规则校验的参数对象。"""

    name: str
    call_id: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    """调用方交回模型的工具结果；call_id 必须与同一批的助手调用对应。"""

    call_id: str
    content: str


@dataclass(frozen=True)
class ToolExchange:
    """同一规划轮的工具往返；results 为 calls 中每个调用提供一个结果。"""

    calls: tuple[ToolCall, ...]
    results: tuple[ToolResult, ...]


@dataclass(frozen=True)
class VisionImage:
    """一张已通过会话原件校验、可交给视觉路线的图片，不包含消息正文。"""

    data: bytes = field(repr=False)
    mime: str
    record_id: int
    source_label: str = field(repr=False)
    location: tuple[int, int] | None = field(default=None, repr=False)
    tier: Literal["high", "thumbnail"] | None = None
    width: int = 0
    height: int = 0

    def label(self, position: int, total: int) -> str:
        """The text part immediately preceding the submitted image."""
        if self.location is not None:
            return self.source_label
        return f"[图片 {position}/{total} · {self.source_label}]"


@dataclass(frozen=True, slots=True, repr=False)
class VisionLayout:
    """Rendered user rows, with each image bound to its exact character boundary."""

    texts: tuple[str, ...]
    offsets: tuple[tuple[int, int], ...]
    images: tuple[VisionImage, ...]
    originals: tuple[tuple[str, str], ...]
    overrides: Mapping[str, Template] | None


type DispatchObserver = Callable[
    [list[dict[str, Any]], list[dict[str, Any]] | None, tuple[VisionImage, ...]], None
]
type MediaAttemptObserver = Callable[[str, bool], AbstractContextManager[Callable[[int], None]]]


@dataclass(frozen=True)
class MediaUpdate:
    """One route's fitted sections. The dispatch closure owns their evidence."""

    prompt: str = field(repr=False)
    preceding_messages: tuple[tuple[Literal["user", "assistant"], str], ...] | None = field(
        default=None, kw_only=True, repr=False
    )
    system_context: str | None = field(default=None, kw_only=True, repr=False)
    system_suffix: str | None = field(default=None, kw_only=True, repr=False)
    vision_images: tuple[VisionImage, ...] | None = field(default=None, kw_only=True, repr=False)
    tool_history: tuple[ToolExchange, ...] | None = field(default=None, kw_only=True, repr=False)
    vision_layout: VisionLayout | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    verify_dispatch: Callable[[], Awaitable[None]] | None = field(
        default=None, kw_only=True, repr=False
    )
    on_dispatch: Callable[[int], None] | None = field(default=None, kw_only=True, repr=False)

    def apply(self, original: OrganRequest) -> OrganRequest:
        """Keep the role, model policy, tools and streaming settings from the original."""
        return replace(
            original,
            prompt=self.prompt,
            preceding_messages=original.preceding_messages
            if self.preceding_messages is None
            else self.preceding_messages,
            system_context=original.system_context
            if self.system_context is None
            else self.system_context,
            system_suffix=original.system_suffix
            if self.system_suffix is None
            else self.system_suffix,
            vision_images=original.vision_images
            if self.vision_images is None
            else self.vision_images,
            tool_history=original.tool_history if self.tool_history is None else self.tool_history,
            vision_layout=original.vision_layout
            if self.vision_images is None
            else self.vision_layout,
        )


class MediaPreparation(Protocol):
    """Refresh the current turn's structured evidence for one actual route."""

    async def __call__(self, *, visual: bool) -> MediaUpdate:
        """Refit the attempt for the selected model's actual input type."""
        ...


RERANKER = "reranker"


@dataclass(frozen=True)
class RerankRequest:
    """按输入位置重排文本候选（D293），默认按可选工作计入精力。"""

    query: str = field(repr=False)
    documents: tuple[str, ...] = field(repr=False)
    top_n: int
    organ: str = RERANKER
    purpose: CallPurpose = CallPurpose.OPTIONAL
    preference: ModelPreference = ModelPreference.PREFERRED

    def to_organ_request(self) -> OrganRequest:
        """用同一请求进入常规器官网关与轮次记录。"""
        return OrganRequest(
            self.organ,
            "",
            context={"task": "rerank"},
            purpose=self.purpose,
            model_preference=self.preference,
            rerank=self,
        )


@dataclass(frozen=True)
class RerankScore:
    """原候选下标与服务商给出的相关性分数。"""

    index: int
    score: float


@dataclass(frozen=True)
class RerankResponse:
    """按分数降序排列，同分时保留候选输入顺序。"""

    scores: tuple[RerankScore, ...]
    model_name: str
    input_tokens: int = 0

    @classmethod
    def from_organ_response(cls, response: OrganResponse) -> RerankResponse:
        """从公共器官响应取专用结果，不补造分数。"""
        if response.ranking is None:
            raise OrganCallError(response.organ_id, ["没有重排序结果"], response.attempts)
        return response.ranking


@dataclass
class OrganRequest:
    """发送给器官的请求"""

    organ_id: str  # "replyer" / "planner" / "judge" / ...
    prompt: str  # 原始提示词
    context: dict[str, Any] = field(default_factory=dict)  # 额外上下文
    # 调用方给的背景（身份、人设、现在几点、醒来信息），器官放在系统提示词最前面（D41 第 8 条）。
    system_context: str = ""
    # Speaker-specific or volatile system text appended inside the system message,
    # kept outside Anthropic's static cache_control block (D434).
    system_suffix: str = field(default="", kw_only=True)
    # 为什么调用；调用方知道是回应用户时必须明确写 USER_REPLY。
    purpose: CallPurpose = CallPurpose.OPTIONAL
    # 从模型列表哪里开始用；调用方按精力档位选（D59）。不调用模型的器官忽略它。
    model_preference: ModelPreference = ModelPreference.PREFERRED
    # 文本嵌入传字符串，图片嵌入传已读取的图片字节。
    embedding_inputs: tuple[str | bytes, ...] = ()
    embedding_space: str | None = None
    media_bytes: bytes | None = field(default=None, repr=False)
    media_type: str | None = None
    stream: bool = False
    preceding_messages: tuple[tuple[Literal["user", "assistant"], str], ...] = ()
    tools: tuple[ToolDefinition, ...] = ()
    tool_history: tuple[ToolExchange, ...] = ()
    vision_images: tuple[VisionImage, ...] = field(default=(), repr=False)
    vision_layout: VisionLayout | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    rerank: RerankRequest | None = None
    free_thought: bool = False
    # Optional, scoped to one call. Never pass provider credentials or transport headers.
    observe_dispatch: DispatchObserver | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    prepare_media: MediaPreparation | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    observe_media_attempt: MediaAttemptObserver | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    on_vlm_admitted: Callable[[], None] | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    vlm_current: Callable[[], Awaitable[bool]] | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    # A durable admission must run once per actual provider attempt, including retries.
    admit_dispatch: Callable[[], Awaitable[None]] | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )


@dataclass(frozen=True)
class CallAttempt:
    """一次真正发出去的模型请求，安全网关按它记账（D39，06 号文档 12.2 节）。

    密钥缺失等根本没发出去的请求不算。器官调用了模型却不报告，账本就会漏记，
    所以每个调用模型的器官都必须如实报告。
    """

    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    # 输入里命中缓存的部分，已经包含在 prompt_tokens 里。
    cached_tokens: int = 0
    # 服务商没返回用量时为 True：上面的数字是按 06 号文档 12.3 节估算的。
    estimated: bool = False
    succeeded: bool = True
    failure_reason: str | None = None
    # 费用（元），只用来显示；None 表示算不出来（没写价格，或用量是估算的），不是 0（D37）。
    cost: float | None = None

    def __post_init__(self) -> None:
        for name in ("prompt_tokens", "completion_tokens", "cached_tokens"):
            value = getattr(self, name)
            # bool 是 int 的子类，True 会被当成 1，这里单独挡掉。
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} 必须是不小于 0 的整数，但收到了 {value!r}")

    @property
    def budget_tokens(self) -> int:
        """计入预算的 token：输入加输出。缓存命中已经包含在输入里，不重复计算。"""
        return self.prompt_tokens + self.completion_tokens


def sum_costs(costs: Iterable[float | None]) -> float | None:
    """把几笔费用加起来；有一笔算不出来，总数就算不出来（D37）。

    Args:
        costs: 每一笔费用，None 表示算不出来。

    Returns:
        总费用；有任何一笔是 None 时返回 None。
    """
    total = 0.0
    for cost in costs:
        if cost is None:
            return None
        total += cost
    return total


@dataclass
class OrganResponse:
    """器官返回的响应"""

    organ_id: str
    suggestion: str  # 器官的建议或生成内容
    confidence: float = 0.5  # [0, 1] 置信度
    metadata: dict[str, Any] = field(default_factory=dict)  # token 数、模型名等
    # 这次调用里真正发出去的每一次模型请求，包括成功之前失败的那些。不调用模型的器官留空。
    attempts: list[CallAttempt] = field(default_factory=list)
    embeddings: tuple[tuple[float, ...], ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    ranking: RerankResponse | None = None


class OrganCallError(Exception):
    """器官的所有候选模型都调用失败。

    消息是中文，逐个说明每个模型失败的原因；不含密钥和提示词内容。
    调用方（网关、核心）捕获它之后决定怎么降级，器官自己不做默认回复。
    """

    def __init__(
        self,
        organ_id: str,
        failures: list[str],
        attempts: Sequence[CallAttempt] = (),
        *,
        skipped_by_circuit: bool = False,
    ) -> None:
        self.organ_id = organ_id
        self.failures = failures
        # 失败的请求也可能已经用掉了 token，账本照样要记（D39）。
        self.attempts = list(attempts)
        self.skipped_by_circuit = skipped_by_circuit
        super().__init__(f"器官 {organ_id} 的所有模型都调用失败：" + "；".join(failures))

    @property
    def wasted_cost(self) -> float | None:
        """失败的请求里已经产生的费用（元）；None 表示算不出来，不是 0（D37）。"""
        return sum_costs(attempt.cost for attempt in self.attempts)


class MediaPreparationError(Exception):
    """Carry prior usage back to the gateway if a local refresh aborts a retry."""

    def __init__(self, cause: Exception, attempts: Sequence[CallAttempt]) -> None:
        super().__init__(type(cause).__name__)
        self.cause = cause
        self.attempts = tuple(attempts)


class OrganCallCancelled(asyncio.CancelledError):
    """调用被取消，携带安全网关仍需记账的真实请求。"""

    def __init__(self, attempts: Sequence[CallAttempt]) -> None:
        super().__init__()
        self.attempts = tuple(attempts)


class Organ(Protocol):
    """器官的接口协议"""

    organ_id: str

    async def process(self, request: OrganRequest) -> OrganResponse:
        """处理请求并返回响应

        Args:
            request: 包含提示词、生物状态和上下文的请求

        Returns:
            response: 器官的建议（不修改自己的状态）
        """
        ...
