"""Memory flow, archive and portable bundle HTTP responses."""

from datetime import datetime
from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.memory import MemoryEventType, MemorySource
from aureus.memory.bundle_format import ContentLevel
from aureus.memory.bundle_sources import BundleSource


class MemoryFlowItem(TypedDict):
    """The serialized event includes both defaulted fields even when empty."""

    event_type: MemoryEventType
    recorded_at: datetime | None
    summary: str
    conversations: list[str]
    source: MemorySource | None


class MemoryProduction(TypedDict):
    """All accessible work, independent of the event or row filters."""

    pending_count: int
    paused_count: int
    completed_count: int
    accepted_count: int
    oldest_eligible_at: datetime | None
    last_success_at: datetime | None


class MemoryFlowResponse(TypedDict):
    """Events in a filtered time range and the available conversation filters."""

    enabled: bool
    items: list[MemoryFlowItem]
    total: int
    next_offset: int | None
    conversations: list[str]
    start: datetime | None
    end: datetime | None
    production: NotRequired[MemoryProduction]


class ArchiveCounts(TypedDict):
    """The JSONL preview always includes all six category counts."""

    messages: int
    paragraphs: int
    relations: int
    fact_claims: int
    episodes: int
    other: int


class ArchivePreviewResponse(TypedDict):
    """Local archive validation before import."""

    version: int
    total: int
    counts: ArchiveCounts


class ArchiveImportResponse(TypedDict):
    """Counts from the committed archive import."""

    added: int
    skipped: int


class BundleComponent(TypedDict):
    """Action on a bundle member, with an optional explanation."""

    name: str
    status: Literal["install", "skip"]
    reason: NotRequired[str]


class BundlePreviewResponse(TypedDict):
    """Validated bundle metadata and projections before installation."""

    installation_id: str
    package_id: str
    name: str
    version: str
    format_version: Literal[1, 2]
    content_level: ContentLevel
    counts: dict[str, int]
    status: Literal["new", "installed", "uninstalled"]
    restore_blocked: str
    components: list[BundleComponent]


class BundleInstallResponse(BundlePreviewResponse):
    """A new or repeated installation with the original inspection report."""

    added: int
    already_installed: bool


class BundleInstallation(TypedDict):
    """Stored bundle record with the integer installation flag returned by SQLite."""

    installation_id: str
    package_id: str
    version: str
    name: str
    content_level: ContentLevel
    installed_at: str
    changed_at: str
    installed: Literal[0, 1]


class BundleListResponse(TypedDict):
    """Installations ordered by installation time."""

    items: list[BundleInstallation]
    next_offset: int | None


class BundleStateResponse(TypedDict):
    """Boolean acknowledgement of a restore or uninstall request."""

    installed: bool


class BundleSourcesResponse(TypedDict):
    """Registered sources available for selection."""

    items: list[BundleSource]


class BundleExportPreviewResponse(TypedDict):
    """A review of the selected closure and its confirmation digest."""

    content_level: ContentLevel
    format_version: Literal[1, 2]
    counts: dict[str, int]
    can_export: bool
    excluded: dict[str, int]
    limitations: list[str]
    content_digest: str
    preview_digest: str
    components: list[str]
    installation_id: str


class LegacyBundleExportConflict(TypedDict):
    """The retired GET request always requires the user to preview a selection."""

    detail: str
