"""D148：一轮回复内的单调时钟测量，不影响任何调度或投递决策。"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import monotonic
from typing import TYPE_CHECKING, Literal, get_args

if TYPE_CHECKING:
    from .conversation_recall_status import RecallStatus

type Phase = Literal[
    "context_ms",
    "planner_ms",
    "replyer_ms",
    "expression_recall_ms",
    "memory_recall_ms",
    "split_ms",
    "gateway_wait_ms",
    "bookkeeping_ms",
]
type CallStatus = Literal["running", "completed", "failed", "rejected", "cancelled"]
type ToolStatus = Literal["requested", "completed", "failed", "rejected", "not_run", "cancelled"]
type MediaWaitOutcome = Literal[
    "waiting", "ready", "timed_out", "skipped", "invalidated", "cancelled"
]
type MediaSkipReason = Literal[
    "visual",
    "disabled",
    "serial",
    "unavailable",
    "unrelated",
    "resolved",
    "not_admitted",
    "used",
    "restart",
    "deadline",
    "failed",
]
type CaptionOrigin = Literal["direct", "exact", "legacy", "catalog", "labels", "similar", "handoff"]


def timing_now() -> float:
    """测量实际经过的时间，不随系统时钟跳变或模拟生理时钟加速。"""
    return monotonic()


@dataclass
class MediaAttemptTiming:
    """A permitted route preparation can end before a provider request is sent."""

    model: str
    visual: bool
    status: CallStatus = "running"
    _wait_started: float | None = None
    _wait_ms: int | None = None
    _outcome: str = ""
    _skip_reason: str = ""
    _origins: tuple[str, ...] = ()
    _images_sent: int | None = None
    high_detail_sent: int = 0
    _dispatched_at: float | None = None
    _finished_at: float | None = None

    @property
    def preparing(self) -> bool:
        """Child tasks can inherit the observer, but cannot revise a dispatched input."""
        return self._dispatched_at is None and self._finished_at is None

    @property
    def invalidated(self) -> bool:
        """A stale local input is discarded before any provider call."""
        return self._dispatched_at is None and self._outcome == "invalidated"

    def begin_wait(self) -> None:
        """Start a live estimate pending the budget's terminal observation."""
        self._wait_started = timing_now()
        self._outcome = "waiting"

    def wait_ms(self, now: float | None = None) -> int | None:
        """Return no duration until the budget has been consulted."""
        if self._outcome == "waiting" and self._wait_started is not None:
            end = timing_now() if now is None else now
            return max(0, round((end - self._wait_started) * 1000))
        return self._wait_ms

    def record_wait(self, outcome: str, wait_ms: int, reason: str) -> None:
        """Record a single final wait, including a recheck that invalidated its source."""
        if outcome not in get_args(MediaWaitOutcome.__value__):
            raise ValueError("Unsupported media wait outcome")
        if outcome == "skipped" and reason not in get_args(MediaSkipReason.__value__):
            raise ValueError("Unsupported media wait skip reason")
        self._outcome = outcome
        self._wait_ms = wait_ms
        self._skip_reason = reason if outcome == "skipped" else ""

    def record_origins(self, origins: Iterable[str]) -> None:
        """Retain origin categories in stable order, without text or source references."""
        allowed = get_args(CaptionOrigin.__value__)
        self._origins = tuple(sorted(set(origins).intersection(allowed)))

    def dispatch(self, images_sent: int) -> None:
        """Start provider timing only when the request is ready to send."""
        self._images_sent = images_sent
        self._dispatched_at = timing_now()

    def finish(self, status: CallStatus) -> None:
        """Close this attempt before retry backoff or selection of another route."""
        self._finished_at = timing_now()
        self.status = "cancelled" if self.invalidated else status
        if self._outcome == "waiting":
            self._wait_ms = self.wait_ms(self._finished_at)
            self._outcome = "cancelled" if status == "cancelled" else ""

    def snapshot(self, now: float | None = None) -> dict[str, object]:
        """Expose actual counts only for a dispatched request."""
        result: dict[str, object] = {
            "model": self.model,
            "visual": self.visual,
            "status": self.status,
            "dispatched": self._dispatched_at is not None,
        }
        if self._outcome:
            result["wait_outcome"] = self._outcome
        if (elapsed := self.wait_ms(now)) is not None:
            result["media_wait_ms"] = elapsed
        if self._skip_reason:
            result["skip_reason"] = self._skip_reason
        if self._dispatched_at is not None:
            end = self._finished_at
            if end is None:
                end = timing_now() if now is None else now
            result.update(
                images_sent=self._images_sent,
                high_detail_sent=self.high_detail_sent,
                caption_origins=list(self._origins),
                provider_ms=max(0, round((end - self._dispatched_at) * 1000)),
            )
        return result


@dataclass
class RoundCall:
    """一轮中一次器官调用的可观测快照。"""

    organ: str
    label: str
    model: str = ""
    status: CallStatus = "running"
    duration_ms: int | None = None
    reason: str = ""
    _started_at: float = field(default=0.0, repr=False)
    media_attempts: list[MediaAttemptTiming] = field(default_factory=list)

    def snapshot(self, now: float | None = None) -> dict[str, object]:
        """返回网页和时间线可用的安全字段，不含请求内容。"""
        duration = self.duration_ms
        if self.status == "running":
            duration = round(((timing_now() if now is None else now) - self._started_at) * 1000)
        result: dict[str, object] = {
            "organ": self.organ,
            "label": self.label,
            "model": self.model,
            "status": self.status,
            "duration_ms": duration,
            "reason": self.reason,
        }
        if self.media_attempts:
            result["media_attempts"] = [attempt.snapshot(now) for attempt in self.media_attempts]
        return result


@dataclass
class RoundToolCall:
    """一轮中一次 Planner 工具调用的安全快照。"""

    action: str
    status: ToolStatus = "requested"
    duration_ms: int | None = None
    reason: str = ""
    _started_at: float | None = field(default=None, repr=False)

    def snapshot(self, now: float | None = None) -> dict[str, object]:
        """只返回动作名、状态、耗时和简短原因。"""
        duration = self.duration_ms
        if self.status == "requested" and self._started_at is not None:
            duration = round(((timing_now() if now is None else now) - self._started_at) * 1000)
        return {
            "action": self.action,
            "status": self.status,
            "duration_ms": duration,
            "reason": self.reason,
        }


class RoundTiming:
    """记录真实发生的阶段；缺失的阶段不冒充零耗时。"""

    def __init__(
        self,
        queued_at: float,
        debounce_until: float | None = None,
        *,
        channel_wait_ms: int = 0,
    ) -> None:
        self._queued_at = queued_at
        started = timing_now()
        self._elapsed = {
            "inbox_wait_ms": started - queued_at,
            "debounce_ms": max(0.0, min(started, debounce_until) - queued_at)
            if debounce_until is not None
            else 0.0,
            "channel_wait_ms": max(0, channel_wait_ms) / 1000,
        }
        self._confirmed_segments = 0
        self.calls: list[RoundCall] = []
        self.tools: list[RoundToolCall] = []
        self.image_recall: RecallStatus | None = None

    def image_snapshot(self) -> dict[str, object]:
        """Only opaque references fitted by an actual dispatch may enter a round record."""
        status = self.image_recall
        if not status or not status.image_status:
            return {}
        result: dict[str, object] = {
            "status": status.image_status,
            "queries": status.image_queries,
            "exact_candidates": status.image_exact_candidates,
            "visual_candidates": status.image_visual_candidates,
            "targets": status.image_targets,
            "excluded": [{"reason": key, "count": n} for key, n in status.image_excluded],
            "elapsed_ms": status.image_elapsed_ms,
            "fit_ms": status.image_fit_ms,
            "late": status.image_late,
            "reused": status.image_reused,
            "attempts": status.image_attempts,
            "planner": list(status.image_planner),
            "replyer": list(status.image_replyer),
            "planner_chars": status.image_planner_chars,
            "replyer_chars": status.image_replyer_chars,
        }
        if status.image_visual_status:
            result["visual_status"] = status.image_visual_status
        return {"image_recall": result}

    def begin_call(self, organ: str, label: str, *, started: float | None = None) -> RoundCall:
        """先记录 running，再交给调用方发起器官请求。"""
        call = RoundCall(organ, label, _started_at=timing_now() if started is None else started)
        self.calls.append(call)
        return call

    @staticmethod
    def finish_call(
        call: RoundCall,
        *,
        model: str = "",
        status: CallStatus = "completed",
        reason: str = "",
        ended: float | None = None,
    ) -> None:
        """补上器官调用终态；失败也保留实际耗时。"""
        call.model = model
        call.status = status
        call.reason = reason
        finish = timing_now() if ended is None else ended
        call.duration_ms = max(0, round((finish - call._started_at) * 1000))

    def begin_tool(self, action: str, *, started: float | None = None) -> RoundToolCall:
        """记录 Planner 工具开始执行的时刻。"""
        tool = RoundToolCall(action, _started_at=timing_now() if started is None else started)
        self.tools.append(tool)
        return tool

    def reject_before_call(self, organ: str, label: str, reason: str) -> None:
        """安全网关未放行：记录原因，不伪造器官调用耗时。"""
        self.calls.append(RoundCall(organ, label, status="rejected", reason=reason))

    def skip_tool(self, action: str, reason: str) -> None:
        """没有实际执行的工具不生成起止测量。"""
        self.tools.append(RoundToolCall(action, status="not_run", reason=reason))

    @staticmethod
    def finish_tool(
        tool: RoundToolCall,
        *,
        status: ToolStatus = "completed",
        reason: str = "",
        ended: float | None = None,
    ) -> None:
        """补上工具终态和执行耗时。"""
        tool.status = status
        tool.reason = reason
        if status != "not_run" and tool._started_at is not None:
            finish = timing_now() if ended is None else ended
            tool.duration_ms = max(0, round((finish - tool._started_at) * 1000))

    @contextmanager
    def phase(self, stage: Phase) -> Iterator[None]:
        """累加此阶段的实际用时（例如规划器一次再审）。"""
        started = timing_now()
        try:
            yield
        finally:
            self._elapsed[stage] = self._elapsed.get(stage, 0.0) + timing_now() - started

    def observe_delivery(self, segment: int | None, total: int) -> dict[str, int]:
        """在确认回执抵达时计时；有文字时，只把正文分段计入主回复。"""
        if segment is not None or total == 0:
            elapsed = timing_now() - self._queued_at
            self._elapsed.setdefault("first_delivery_ms", elapsed)
            self._confirmed_segments += 1
            if self._confirmed_segments == max(1, total):
                self._elapsed["last_delivery_ms"] = elapsed
        return self.metadata()

    def metadata(self) -> dict[str, int]:
        """给追加写入的记录留一份毫秒快照。"""
        result = {stage: round(seconds * 1000) for stage, seconds in self._elapsed.items()}
        waits = [
            elapsed
            for call in self.calls
            for attempt in call.media_attempts
            if (elapsed := attempt.wait_ms()) is not None
        ]
        if waits:
            result["media_wait_ms"] = sum(waits)
        return result

    def total_first_token_ms(self) -> int | None:
        """返回扣除入队等待后的首字用时；尚未投递时返回 None。"""
        metadata = self.metadata()
        first_delivery = metadata.get("first_delivery_ms")
        if first_delivery is None:
            return None
        return max(0, first_delivery - metadata.get("inbox_wait_ms", 0))

    def total_end_to_end_ms(self) -> int | None:
        """返回从通道收件到首次投递确认的总时间。"""
        metadata = self.metadata()
        first_delivery = metadata.get("first_delivery_ms")
        if first_delivery is None:
            return None
        return metadata.get("channel_wait_ms", 0) + first_delivery

    def calls_snapshot(self, now: float | None = None) -> list[dict[str, object]]:
        """获取器官调用快照；运行中调用包含实时耗时。"""
        return [call.snapshot(now) for call in self.calls]

    def tools_snapshot(self, now: float | None = None) -> list[dict[str, object]]:
        """获取 Planner 工具调用快照。"""
        return [tool.snapshot(now) for tool in self.tools]
