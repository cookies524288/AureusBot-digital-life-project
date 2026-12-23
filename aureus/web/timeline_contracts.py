"""Timeline pages, deltas and selected originals."""

from typing import NotRequired

from typing_extensions import TypedDict

from aureus.timeline import ActorType, VisibilityScope


class TimelineItem(TypedDict):
    """Event-specific metadata is owned by each timeline producer."""

    id: int
    time: str
    actor: ActorType
    actor_id: str
    event_type: str
    content: str
    visibility: VisibilityScope
    channel: str
    metadata: dict[str, object]
    round_id: NotRequired[int]
    recall_feedback_reply_id: NotRequired[int]
    recall_feedback_available: NotRequired[bool]


class TimelineOriginal(TypedDict):
    """A selected memory source requested by its timeline id."""

    record: TimelineItem


class TimelineContext(TypedDict):
    """The active memory or recent-dialogue boundary."""

    message_limit: int
    boundary_id: int | None
    working_memory: NotRequired[bool]


class TimelineSummary(TypedDict):
    """Omit the shared summary when no text has been retained."""

    all: NotRequired[str]


class TimelineMonologue(TypedDict):
    """An authorized monologue linked to its reply plan."""

    plan_id: int
    content: str


class TimelinePage(TypedDict):
    """Page cursors include scanned records filtered out of the visible result."""

    summary: TimelineSummary
    window_start: str
    records: list[TimelineItem]
    next_before_id: int | None
    since_id: int
    has_more: bool
    reply_monologues: NotRequired[list[TimelineMonologue]]
    background_images_running: NotRequired[bool]
    context: TimelineContext
