"""Safe live round projections shared by Overview and Inbox."""

from typing import Annotated, Literal, NotRequired

from pydantic import Field, TypeAdapter, ValidationError
from typing_extensions import TypedDict

from aureus.heartbeat.round_timing import (
    CallStatus,
    CaptionOrigin,
    MediaSkipReason,
    MediaWaitOutcome,
    ToolStatus,
)
from aureus.timeline import VisibilityScope

from .api_contracts import InboxConversationKeyResponse

_Count = Annotated[int, Field(ge=0)]
_Reference = Annotated[str, Field(pattern="^[0-9a-f]{12}$")]


class LiveImageExclusion(TypedDict):
    """A fixed diagnostic reason without error strings or original locators."""

    reason: Literal["current_turn", "sender", "stale", "ineligible"]
    count: _Count


class LiveImageRecall(TypedDict):
    """Read-only query and fitted delivery evidence, separate from B3 media work."""

    status: Literal[
        "waiting",
        "empty",
        "ok",
        "timeout",
        "cancelled",
        "failed",
        "stale",
        "budget",
        "unavailable",
        "disabled",
    ]
    visual_status: NotRequired[Literal["ready", "stale", "unavailable", "cancelled"]]
    queries: _Count
    exact_candidates: _Count
    visual_candidates: _Count
    targets: _Count
    excluded: list[LiveImageExclusion]
    elapsed_ms: _Count
    fit_ms: _Count
    late: bool
    reused: _Count
    attempts: _Count
    planner: list[_Reference]
    replyer: list[_Reference]
    planner_chars: _Count
    replyer_chars: _Count


_PUBLIC_IMAGE_RECALL = TypeAdapter(LiveImageRecall)


def public_image_recall(raw: object) -> LiveImageRecall | None:
    """Drop invalid historical data and extra fields before crossing the web boundary."""
    try:
        return _PUBLIC_IMAGE_RECALL.validate_python(raw, strict=True)
    except ValidationError:
        return None


class LiveMediaAttempt(TypedDict):
    """Provider latency and input provenance exist only after dispatch."""

    model: str
    visual: bool
    dispatched: bool
    status: CallStatus
    images_sent: NotRequired[int]
    high_detail_sent: NotRequired[int]
    caption_origins: NotRequired[list[CaptionOrigin]]
    provider_ms: NotRequired[int]
    media_wait_ms: NotRequired[int]
    wait_outcome: NotRequired[MediaWaitOutcome]
    skip_reason: NotRequired[MediaSkipReason]


class LiveRoundCall(TypedDict):
    """One organ invocation, including a rejection before measurement began."""

    organ: str
    label: str
    model: str
    status: CallStatus
    duration_ms: int | None
    reason: str
    media_attempts: NotRequired[list[LiveMediaAttempt]]


class LiveRoundTool(TypedDict):
    """One Planner tool attempt without its input arguments."""

    action: str
    status: ToolStatus
    duration_ms: int | None
    reason: str


class LiveRoundSuggestion(TypedDict):
    """A validated plan, including the decision to stay silent."""

    should_reply: bool
    intent: str
    reason: str
    monologue: str
    length: str | None


class LiveRoundBackground(TypedDict):
    """A running image description matched by conversation and originating round."""

    conversation: InboxConversationKeyResponse
    round_id: int
    visibility: VisibilityScope
    image_count: int
    status: Literal["running"]
    duration_ms: int | None
    reason: str
    submission_sequence: NotRequired[int]
    joined_count: NotRequired[int]
    inference_count: NotRequired[int]
    cache_hit_count: NotRequired[int]
    reason_code: NotRequired[Literal["capacity"]]


class LiveRoundTimings(TypedDict, total=False):
    """Only observed stages are present. A standalone image task has no timings."""

    inbox_wait_ms: int
    debounce_ms: int
    media_wait_ms: int
    channel_wait_ms: int
    context_ms: int
    planner_ms: int
    replyer_ms: int
    expression_recall_ms: int
    memory_recall_ms: int
    split_ms: int
    gateway_wait_ms: int
    bookkeeping_ms: int
    first_delivery_ms: int
    last_delivery_ms: int


class LiveRoundSnapshot(TypedDict):
    """Foreground details or the standalone projection of a running image task."""

    id: int
    started_at: str | None
    conversation: InboxConversationKeyResponse | None
    calls: list[LiveRoundCall]
    tools: list[LiveRoundTool]
    suggestion: LiveRoundSuggestion | None
    stage_timings: LiveRoundTimings
    total_first_token_ms: int | None
    total_end_to_end_ms: NotRequired[int | None]
    image_submission_sequence: NotRequired[int]
    image_recall: NotRequired[LiveImageRecall]
    background_only: NotRequired[Literal[True]]
    background_images: NotRequired[LiveRoundBackground]


class LiveRoundResponse(TypedDict):
    """Authorized round details, or an inactive result when no round matches."""

    active: bool
    round: LiveRoundSnapshot | None
