"""Archived Inbox messages, history cleanup and desktop receipts."""

from datetime import datetime
from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.timeline import VisibilityScope

from .api_contracts import InboxConversationKeyResponse


class LegacyInboxMessage(TypedDict):
    """Old timeline records carry only the fields originally persisted."""

    id: int
    source: Literal["timeline"]
    platform: str | None
    sender_id: str
    sender_name: str | None
    direction: Literal["incoming"]
    platform_message_id: str | int | None
    visibility: VisibilityScope
    quoted_message_id: str | int | None
    mentioned: bool
    components: tuple[()]
    attachments: tuple[()]
    timestamp: datetime
    content: str


class ImportedInboxMessage(TypedDict):
    """Imported text retains source identity without a deliverable route."""

    id: int
    source: Literal["imported"]
    platform: None
    source_reference: str
    sender_name: str
    sender_id: None
    platform_message_id: None
    visibility: None
    attachments: tuple[()]
    components: tuple[()]
    timestamp: datetime | None
    received_at: datetime | None
    content: str


class InboxArchivePage(TypedDict):
    """Newest-first originals from the selected archive."""

    messages: list[LegacyInboxMessage | ImportedInboxMessage]
    next_before_id: int | None
    next_before_source: NotRequired[Literal["timeline"]]


class InboxCleanupSummary(TypedDict):
    """Visible cleanup bounds and counts shared by preview and confirmation."""

    id: str
    cutoff: str
    visibility: VisibilityScope
    read_water: int
    inbox_water: int
    timeline_water: int
    originals: int
    timeline_only: int
    image_vectors: int


class InboxCleanupPreview(InboxCleanupSummary):
    """The outstanding proposal and its exact destination."""

    conversation: InboxConversationKeyResponse
    expires_at: str


class InboxCleanupPreviewResponse(TypedDict):
    """A missing or inaccessible proposal has an explicit null value."""

    preview: InboxCleanupPreview | None


class InboxCleanupResponse(InboxCleanupSummary):
    """Confirmation after the stored proposal has been applied."""

    completed: bool


class InboxOperationStatus(TypedDict):
    """Only a disabled desktop supplies a reason."""

    enabled: bool
    reason: NotRequired[str]


class InboxTextResponse(TypedDict):
    """Platform receipt for an operator message."""

    message_id: str


class InboxPokeResponse(TypedDict):
    """QQ acknowledged the poke request."""

    accepted: bool


class InboxFileResponse(TypedDict):
    """Platform identifier of the uploaded file."""

    file_id: str
