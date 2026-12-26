"""Catalog and edit results for learning, profiles and memory resources."""

from datetime import datetime
from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.memory import MemorySource
from aureus.memory.history import FactOrigin, MemoryStatus
from aureus.memory.language_matching import ExpressionReviewStatus, JargonStatus, LanguageAuthor
from aureus.people import HistoricalRecord


class EmojiUploadResponse(TypedDict):
    """Only a newly created asset with a description has a registration result."""

    digest: str
    created: bool
    registered: NotRequired[bool]


class EmojiReplacementOption(TypedDict):
    """Reviewable versions with a short-lived confirmation token."""

    incoming: str
    outgoing: str
    incoming_version: int
    outgoing_version: int
    incoming_description: str
    outgoing_description: str
    expires: int
    token: str


class EmojiReplacementOptionsResponse(TypedDict):
    """Candidate page and availability of automatic suggestions."""

    items: list[EmojiReplacementOption]
    has_next: bool
    page_size: int
    suggestion_enabled: bool


class EmojiSuggestionResponse(TypedDict):
    """The selected option, or null if the suggestion was declined."""

    item: EmojiReplacementOption | None


class EmojiThumbnailCacheResponse(TypedDict):
    """Persistence and count for the thumbnail cache."""

    persistent: bool
    total: int


class ProfileCatalogEntry(TypedDict):
    """A visible historical or automatically refreshed profile revision."""

    entry_type: Literal["profile"]
    id: int
    name: str | None
    can_edit_aliases: bool
    record: HistoricalRecord
    person_id: int
    other_person_id: int | None
    pending_reason: str | None


class ProfileCatalogResponse(TypedDict):
    """Bound profiles after the requested version and search filters."""

    enabled: bool
    items: list[ProfileCatalogEntry]
    total: int
    next_offset: int | None


class ProfileAliasesResponse(TypedDict):
    """Null local aliases inherit the source list; an empty list overrides it."""

    original_aliases: list[str]
    local_aliases: list[str] | None
    effective_aliases: list[str]


class LanguageCatalogEntry(TypedDict):
    """Serialized language entry plus a display version for expressions only."""

    text: str
    detail: str
    example: str
    count: int
    evidence_ids: list[int]
    speakers: list[str]
    source_refs: list[str]
    entry_key: str
    is_enabled: bool
    original: tuple[str, str, str] | None
    pending_scope: bool
    is_removed: bool
    review_status: ExpressionReviewStatus | None
    scope_keys: list[str]
    package_source: str | None
    learning_source: str | None
    restricted_scope: str | None
    jargon_status: JargonStatus | None
    created_by: LanguageAuthor | None
    created_at: float | None
    cluster_display_version: NotRequired[str]


class LearningCatalogResponse(TypedDict):
    """Expression or jargon entries with filtered pagination."""

    enabled: bool
    items: list[LanguageCatalogEntry]
    total: int
    next_offset: int | None


class LearningConversation(TypedDict):
    """A selectable conversation key and human-readable label."""

    key: str
    label: str


class LearningConversationsResponse(TypedDict):
    """Origins or eligible scope targets selected by the endpoint."""

    items: list[LearningConversation]


class JargonClassificationResponse(TypedDict):
    """Count and classification after an atomic operation."""

    changed: int
    status: JargonStatus


class LearningScopeResponse(TypedDict):
    """Displayed scope changes for preview and confirmation."""

    before: list[str]
    after: list[str]
    confirmed: bool


class LearningCreateResponse(TypedDict):
    """Stable key of a newly created language entry."""

    entry_key: str


class ResourceEvidence(TypedDict):
    """The complete serialized evidence, including unresolved references."""

    kind: str
    reference: str
    source: MemorySource | None
    status: MemoryStatus | None


class ResourceText(TypedDict):
    """Common effective text and current retrieval flags."""

    text: str
    actor_label: str
    recorded_at: datetime | None
    is_enabled: bool
    is_recallable: bool
    original_text: str | None


class HistoricalResource(ResourceText):
    """The legacy history page and individual summary detail use this projection."""

    source: MemorySource
    person_key: str | None
    time_precision: str | None
    status: MemoryStatus
    valid_from: datetime | None
    valid_to: datetime | None
    evidence: list[ResourceEvidence]
    received_at: datetime | None
    entry_id: int | None
    is_removed: bool


class SupportGroup(TypedDict):
    """One authorized observation, separately timestamped from its processing."""

    origin: FactOrigin
    observed_at: datetime | None
    recorded_at: datetime
    status: MemoryStatus
    evidence: list[ResourceEvidence]


class SummaryFactDetail(HistoricalResource):
    """Keep support groups on the revalidated detail request only."""

    source_id: str
    supports: list[SupportGroup]
    possible_duplicates: list[int]
    superseded_by: int | None


class LegacyLiveResource(ResourceText):
    """All serialized MemoryHit fields, including legacy metadata defaults."""

    record_id: int
    source: None
    time_precision: None
    evidence: list[ResourceEvidence]
    relevance: int | float
    sparse_score: float
    _source_fingerprint: None
    _is_interest_change: bool
    first_person: None
    candidate_speaker: None
    matched_by_name: bool
    requires_resource_recheck: bool


class CatalogFields(TypedDict):
    """Metadata added by the unified catalog to each retrieved row."""

    removal_version: str
    labels: tuple[Literal["paragraphs", "fact_claims", "episodes"]]


class StoredCatalogResource(HistoricalResource, CatalogFields):
    """Imported or derived records in the unified catalog."""

    kind: Literal["history", "summary", "summary_delta"]
    is_frozen: NotRequired[bool]
    is_protected: NotRequired[bool]


class LiveCatalogResource(ResourceText, CatalogFields):
    """A timeline record projected into the unified catalog."""

    kind: Literal["live"]
    record_id: int
    entry_id: int
    is_removed: bool
    lived_episode: NotRequired[Literal[True]]


class MemoryCatalogResponse(TypedDict):
    """Unified, live and history views with source-dependent category counts."""

    enabled: bool
    items: (
        list[StoredCatalogResource | LiveCatalogResource]
        | list[LegacyLiveResource]
        | list[HistoricalResource]
    )
    total: int
    counts: dict[str, int]
    next_offset: int | None
    has_legacy_removals: NotRequired[bool]
