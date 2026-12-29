"""Aureus-owned tickets and bounded occurrence state for background recognition (D522)."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Literal
from weakref import WeakSet

from aureus.organs import (
    ModelPreference,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.timeline import VisibilityScope

from .deferred_image import CatalogMutations, Current, DeferredImage
from .emoji_recognition import EmojiRecognition
from .inbox_captions import CaptionMatch, caption_scope
from .inbox_store import ConversationKey, InboxImageNote
from .perception import MediaReference, Perception
from .round_timing import timing_now
from .round_trace import BackgroundImageStatus, BackgroundImageTrace

type Position = tuple[int, int]

# Set in the single worker task. Only gateway admission can set this flag for a waiter.
RECOGNITION_ADMISSION: ContextVar[Callable[[], None] | None] = ContextVar(
    "recognition_admission", default=None
)
RECOGNITION_CURRENT: ContextVar[Current | None] = ContextVar("recognition_current", default=None)
RECOGNITION_ATTEMPTS: ContextVar[Callable[[int], None] | None] = ContextVar(
    "recognition_attempts", default=None
)


async def call_recognition(
    request: OrganRequest,
    call: Callable[[OrganRequest], Awaitable[OrganResponse]],
    report: Callable[[int], None],
) -> OrganResponse:
    """在后台识别的调用上下文内绑定准入条件，并记录实际尝试次数。"""
    request = replace(
        request,
        on_vlm_admitted=RECOGNITION_ADMISSION.get(),
        vlm_current=RECOGNITION_CURRENT.get(),
    )
    attempts = 0
    try:
        response = await call(request)
        attempts = len(response.attempts)
        return response
    except (OrganCallError, OrganCallCancelled) as error:
        attempts = len(error.attempts)
        raise
    finally:
        report(attempts)


@dataclass
class _Progress:
    sequence: int
    pending: set[Position] = field(default_factory=set)
    admitted: set[Position] = field(default_factory=set)
    outcomes: dict[Position, str] = field(default_factory=dict)
    observers: WeakSet["RecognitionTicket"] = field(default_factory=WeakSet)
    done: bool = False
    declined: int = 0


class RecognitionTicket:
    """A detachable observer. Resubmitting a live batch can share its progress."""

    def __init__(self, sequence: int, progress: _Progress | None = None) -> None:
        self._progress = progress or _Progress(sequence)
        self._progress.observers.add(self)
        self.changed = asyncio.Event()
        self.done = asyncio.Event()
        if self._progress.done:
            self.done.set()
        self.detached = False

    def observe(self) -> "RecognitionTicket":
        """Return an independent listener without duplicating work."""
        return RecognitionTicket(self.sequence, self._progress)

    @property
    def sequence(self) -> int:
        """Correlate the ticket with dispatch and trace updates."""
        return self._progress.sequence

    @property
    def pending(self) -> frozenset[Position]:
        """Return only unresolved, current, directly authored positions."""
        return frozenset(self._progress.pending)

    @property
    def ready(self) -> frozenset[Position]:
        """Return positions with a committed result."""
        return frozenset(key for key, status in self.outcomes.items() if status == "ready")

    @property
    def admitted(self) -> frozenset[Position]:
        """Return unresolved positions admitted to a separate VLM permit."""
        return frozenset(self._progress.admitted)

    @property
    def outcomes(self) -> dict[Position, str]:
        """Report individual dispositions without sharing image contents."""
        return self._progress.outcomes.copy()

    @property
    def reason(self) -> str:
        """Also report saturation of scans that had no known position yet."""
        return "capacity" if self._progress.declined else ""

    def decline(self, count: int = 1) -> None:
        """Record an explicit capacity refusal."""
        self._progress.declined += count
        self._notify()

    def detach(self) -> None:
        """Wake this observer while leaving all other listeners and writes intact."""
        self.detached = True
        self._progress.observers.discard(self)
        self.changed.set()
        self.done.set()

    def _notify(self) -> None:
        for observer in self._progress.observers:
            observer.changed.set()
            if self._progress.done:
                observer.done.set()

    def complete(self) -> None:
        """Notify listeners when the submission has drained."""
        self._progress.done = True
        self._notify()

    def track(self, position: Position) -> None:
        """Track a waitable target before resolving its digest."""
        self._progress.pending.add(position)

    def admit(self, position: Position) -> None:
        """Signal a real VLM admission, including an in-flight join."""
        if position in self._progress.pending:
            self._progress.admitted.add(position)
            self._notify()

    def settle(self, position: Position, outcome: str) -> None:
        """Remove this position from the wait set and publish its outcome."""
        self._progress.pending.discard(position)
        self._progress.admitted.discard(position)
        self._progress.outcomes[position] = outcome
        self._notify()


@dataclass(frozen=True)
class InferenceKey:
    """Effective input to the context-free recognizer, separate from grants."""

    kind: Literal["static", "gif", "sticker"]
    digest: str
    mime: str
    max_side: int
    threshold_mb: float
    preference: ModelPreference
    generation: int
    revision: str = "D522/1"


@dataclass(frozen=True)
class Grant:
    """Retain only the D428 scope next to a bounded digest result."""

    conversation: ConversationKey
    visibility: VisibilityScope

    def compatible(self, other: "Grant") -> bool:
        """Require both recipients to be allowed to use the other's observation."""
        left = self.conversation, self.visibility
        right = other.conversation, other.visibility
        return (
            self.visibility == other.visibility
            and caption_scope(*left, *right)
            and caption_scope(*right, *left)
        )


@dataclass(eq=False)
class Submission:
    """One window's attempt budget and independent trace ownership."""

    conversation: ConversationKey
    visibility: VisibilityScope
    round_id: int
    generation: int
    preference: ModelPreference
    describe: bool
    ticket: RecognitionTicket
    started: float = field(default_factory=timing_now)
    outstanding: int = 0
    sealed: bool = False
    cancelled: bool = False
    withdrawn: bool = False
    awaiting_receipt: bool = False
    declined: int = 0
    attempts: int = 0
    joins: int = 0
    hits: int = 0
    reason: str = ""
    ordinary: set[InferenceKey] = field(default_factory=set)
    processed: set[InferenceKey] = field(default_factory=set)

    @property
    def grant(self) -> Grant:
        """Provide the scope without retaining the rest of this submission."""
        return Grant(self.conversation, self.visibility)

    def trace(self, status: BackgroundImageStatus) -> BackgroundImageTrace:
        """Project sanitized counts under the original round and scope."""
        reason = self.reason
        if self.declined:
            reason = f"图片队列容量不足，跳过 {self.declined} 项"
        if status == "cancelled":
            reason = "任务已取消"
        return BackgroundImageTrace(
            self.conversation,
            self.round_id,
            self.visibility,
            len(self.processed),
            status,
            max(0, round((timing_now() - self.started) * 1000)),
            reason,
            submission_sequence=self.ticket.sequence,
            joined_count=self.joins,
            inference_count=self.attempts,
            cache_hit_count=self.hits,
            reason_code="capacity" if self.declined else "",
        )


@dataclass(eq=False)
class Candidate:
    """A single occurrence or an unexpanded Inbox scan record."""

    batch: Submission
    identifier: int
    source: Perception | None
    position: int
    historical: bool
    deferred: DeferredImage | None = None
    data: bytes = b""
    key: InferenceKey | None = None
    exact: CaptionMatch | None = None
    cached: InboxImageNote | None = None
    writing: InboxImageNote | None = None
    phase: Literal["waiting", "loading", "prepared", "running", "writing", "done"] = "waiting"

    @property
    def address(self) -> Position:
        """Use inbox identity and attachment position even when round IDs collide."""
        return self.identifier, self.position

    @property
    def expected(self) -> InboxImageNote | None:
        """Only a deferred scene restoration expects a nonempty prior note."""
        return self.deferred.existing_note if self.deferred else None

    @property
    def attachment(self) -> MediaReference:
        """Return the submitted attachment snapshot."""
        assert self.source is not None
        return self.source.attachments[self.position]

    @property
    def describe(self) -> bool:
        """Keep indexing independent of caption requests."""
        return self.deferred is not None or self.batch.describe

    @property
    def waiting_position(self) -> bool:
        """Exclude history and index-only work from the foreground wait."""
        return self.describe and not self.historical and self.position >= 0

    @property
    def priority(self) -> tuple[bool, int]:
        """Prefer current submissions, then FIFO within each class."""
        return self.historical, self.batch.ticket.sequence


@dataclass
class Recognition:
    """A context-free response plus its exact catalog mutation receipt."""

    result: EmojiRecognition | str | None
    mutations: CatalogMutations = field(default_factory=dict)
    reason: str = ""


@dataclass(eq=False)
class Flight:
    """One active inference and all independently verified subscribers."""

    owner: Candidate
    key: InferenceKey
    data: bytes
    subscribers: list[Candidate] = field(default_factory=list)
    admitted: bool = False
    accepting: bool = True

    def admit(self) -> None:
        """Forward gateway admission to every current subscriber."""
        self.admitted = True
        for item in self.subscribers:
            if item.waiting_position:
                item.batch.ticket.admit(item.address)
