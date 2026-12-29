"""对话轮次的器官调用观测；没有轮次上下文时完全旁路。"""

import asyncio
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.round_timing import MediaAttemptTiming, RoundCall, RoundTiming
from aureus.organs import OrganCallError, OrganRequest, OrganResponse, VisionImage
from aureus.safety import CallRejectedError, SafetyGateway
from aureus.timeline import VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.planning import Plan

CURRENT_TRACE: ContextVar[Any | None] = ContextVar("aureus_current_round_trace", default=None)
_MEDIA_ATTEMPT: ContextVar[MediaAttemptTiming | None] = ContextVar(
    "aureus_media_attempt", default=None
)

BackgroundImageStatus = Literal["running", "completed", "failed", "cancelled"]


@dataclass(frozen=True)
class SuggestionSnapshot:
    """只保留已验证规划中用于展示的回复建议。"""

    should_reply: bool
    intent: str
    reason: str
    monologue: str
    length: str | None

    @classmethod
    def from_plan(cls, plan: "Plan") -> "SuggestionSnapshot":
        """不携带原始器官响应、提示词或动作参数。"""
        return cls(
            plan.should_reply,
            plan.intent,
            plan.reason,
            plan.monologue,
            plan.length.value if plan.length is not None else None,
        )


@dataclass(frozen=True)
class BackgroundImageTrace:
    """Scope and submission identity for a background observation.

    The original round number can collide across incoming message sources.
    Sequence zero preserves legacy payloads predating D522.
    """

    conversation: ConversationKey
    round_id: int
    visibility: VisibilityScope
    image_count: int
    status: BackgroundImageStatus
    duration_ms: int | None = None
    reason: str = ""
    submission_sequence: int = 0
    joined_count: int = 0
    inference_count: int = 0
    cache_hit_count: int = 0
    reason_code: Literal["", "capacity"] = ""

    @property
    def origin_round_id(self) -> int:
        """返回语义更明确的原始轮次编号别名。"""
        return self.round_id

    def __post_init__(self) -> None:
        """拒绝不能安全归属或展示的后台轨迹值。"""
        if not isinstance(self.conversation, ConversationKey):
            raise TypeError("conversation must be a ConversationKey")
        if type(self.round_id) is not int or self.round_id <= 0:
            raise ValueError("round_id must be a positive integer")
        if not isinstance(self.visibility, VisibilityScope):
            raise TypeError("visibility must be a VisibilityScope")
        if type(self.image_count) is not int or self.image_count < 0:
            raise ValueError("image_count must be a non-negative integer")
        if self.status not in {"running", "completed", "failed", "cancelled"}:
            raise ValueError("status is not a supported background image state")
        if self.duration_ms is not None and (
            type(self.duration_ms) is not int or self.duration_ms < 0
        ):
            raise ValueError("duration_ms must be a non-negative integer or None")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")

        counters = (
            self.submission_sequence,
            self.joined_count,
            self.inference_count,
            self.cache_hit_count,
        )
        if any(type(count) is not int or count < 0 for count in counters):
            raise ValueError("background sequence and counters must be non-negative integers")
        if self.reason_code not in ("", "capacity"):
            raise ValueError("unsupported background reason code")
        if not self.submission_sequence and (any(counters) or self.reason_code):
            raise ValueError("new recognition counters require a submission sequence")

    def snapshot(self) -> dict[str, object]:
        """返回不含图片内容、可交给网页或持久化层的安全快照。"""
        result: dict[str, object] = {
            "conversation": {
                "platform": self.conversation.platform,
                "account_id": self.conversation.account_id,
                "kind": self.conversation.kind,
                "recipient_id": self.conversation.recipient_id,
                "temporary_group_id": self.conversation.temporary_group_id,
            },
            "round_id": self.round_id,
            "visibility": self.visibility.value,
            "image_count": self.image_count,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "reason": self.reason,
        }
        if self.submission_sequence:
            result.update(
                submission_sequence=self.submission_sequence,
                joined_count=self.joined_count,
                inference_count=self.inference_count,
                cache_hit_count=self.cache_hit_count,
            )
        if self.reason_code:
            result["reason_code"] = self.reason_code
        return result


_LABELS = {
    "judge": "判断",
    "planner": "规划",
    "replyer": "回复器",
    "focus": "FOCUS",
    "text_embedding": "文本向量",
    "image_embedding": "图片向量",
    "vlm": "视觉识别",
    "reranker": "重排序",
}

# fast_model 目前在任务标签中用于表达选择（D181）。
_TASK_LABELS = {
    "expression_selection": "表达选择",
    "working_memory_focus": "FOCUS",
}


def _label_for(request: OrganRequest) -> str:
    """返回调用详情使用的中文标签，不把请求内容写进标签。"""
    if request.organ_id == "fast_model":
        task = request.context.get("task")
        if isinstance(task, str) and (task_label := _TASK_LABELS.get(task)) is not None:
            return task_label
        return "快速模型"
    return _LABELS.get(request.organ_id, request.organ_id)


def _model_name(response: object) -> str:
    metadata = getattr(response, "metadata", {})
    if isinstance(metadata, dict) and isinstance(model := metadata.get("model"), str):
        return model
    attempts = getattr(response, "attempts", ())
    if attempts:
        model = getattr(attempts[-1], "model", "")
        return model if isinstance(model, str) else ""
    return ""


def _error_model(error: BaseException) -> str:
    attempts = getattr(error, "attempts", ())
    if attempts:
        model = getattr(attempts[-1], "model", "")
        return model if isinstance(model, str) else ""
    return ""


class OrganCaller(Protocol):
    """向实际接入的器官调用器发出请求；正式运行时是安全网关。"""

    async def call(self, request: OrganRequest) -> OrganResponse:
        """经过安全检查后调用器官。"""
        ...


def begin_media_wait() -> None:
    """Expose a live wait only after the turn has claimed its allowance."""
    if (attempt := _MEDIA_ATTEMPT.get()) is not None and attempt.preparing:
        attempt.begin_wait()


def record_media_wait(outcome: str, wait_ms: int, reason: str = "") -> None:
    """Use the budget's measured duration, including partial waits on cancellation."""
    if (attempt := _MEDIA_ATTEMPT.get()) is not None and attempt.preparing:
        attempt.record_wait(outcome, wait_ms, reason)


def record_caption_origins(origins: Iterable[str]) -> None:
    """Keep only origins in the final fit for this route."""
    if (attempt := _MEDIA_ATTEMPT.get()) is not None and attempt.preparing:
        attempt.record_origins(origins)


async def observed_organ_call(caller: OrganCaller, request: OrganRequest) -> OrganResponse:
    """记录当前 ContextVar 轮次的器官调用，不改变调用结果和异常。"""
    timing: RoundTiming | None = getattr(CURRENT_TRACE.get(), "timing", None)
    if timing is None:
        return await caller.call(request)
    label = _label_for(request)
    entry: RoundCall | None = None

    @contextmanager
    def observe_attempt(model: str, visual: bool) -> Iterator[Callable[[int], None]]:
        assert entry is not None
        attempt = MediaAttemptTiming(model, visual)
        entry.media_attempts.append(attempt)
        token = _MEDIA_ATTEMPT.set(attempt)
        try:
            yield attempt.dispatch
        except asyncio.CancelledError:
            attempt.finish("cancelled")
            raise
        except BaseException:
            attempt.finish("failed")
            raise
        else:
            attempt.finish("completed")
        finally:
            _MEDIA_ATTEMPT.reset(token)

    if request.prepare_media is not None:
        prior_observer = request.observe_dispatch

        def observe_dispatch(
            messages: list[dict[str, Any]],
            tools: list[dict[str, Any]] | None,
            images: tuple[VisionImage, ...],
        ) -> None:
            if prior_observer is not None:
                prior_observer(messages, tools, images)
            if (attempt := _MEDIA_ATTEMPT.get()) is not None and attempt.preparing:
                attempt.high_detail_sent = sum(image.tier == "high" for image in images)

        request = replace(
            request, observe_media_attempt=observe_attempt, observe_dispatch=observe_dispatch
        )

    @contextmanager
    def measure() -> Iterator[None]:
        nonlocal entry
        entry = timing.begin_call(request.organ_id, label)
        try:
            yield
        except asyncio.CancelledError as error:
            # A new message interrupting the round is not a failure (D427); no reason text,
            # so the console shows only the status word.
            timing.finish_call(entry, model=_error_model(error), status="cancelled")
            raise
        except OrganCallError as error:
            timing.finish_call(entry, model=_error_model(error), status="failed", reason="调用失败")
            raise
        except BaseException:
            if entry.media_attempts and entry.media_attempts[-1].invalidated:
                timing.finish_call(entry, status="cancelled", reason="输入已作废")
            else:
                timing.finish_call(entry, status="failed", reason="调用出错")
            raise
        else:
            timing.finish_call(entry)

    try:
        if isinstance(caller, SafetyGateway):
            response = await caller.call(
                request,
                measurement=measure(),
                wait_measurement=timing.phase("gateway_wait_ms"),
                bookkeeping_measurement=timing.phase("bookkeeping_ms"),
            )
        else:
            with measure():
                response = await caller.call(request)
    except CallRejectedError as error:
        if entry is None:
            timing.reject_before_call(request.organ_id, label, error.reason)
        else:
            entry.status, entry.reason = "rejected", error.reason
        raise
    if entry is not None:
        entry.model = _model_name(response)
    return response
