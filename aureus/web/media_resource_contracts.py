"""Media catalogs, archived pictures and searchable inbox images."""

from datetime import datetime
from typing import Literal, NotRequired

from pydantic import JsonValue
from typing_extensions import TypedDict

from aureus.memory import MemorySource
from aureus.memory.emoji import EmojiReview
from aureus.memory.history import MemoryStatus
from aureus.web.api_contracts import IndexProgressItemResponse


class EmojiVectorCount(TypedDict):
    """Best route coverage for one vector axis."""

    established: int
    eligible: int


class EmojiTextVectors(TypedDict):
    """Separate emotion and content text embeddings."""

    emotion: EmojiVectorCount
    content: EmojiVectorCount


class EmojiVectorCoverage(TypedDict):
    """EmbeddingProgress route rows and the legacy best-route totals."""

    candidate_count: int
    sample_count: int | None
    sendable_count: int
    routes: list[IndexProgressItemResponse]
    text_vectors: EmojiTextVectors
    image_vectors: EmojiVectorCount


class EmojiCapacity(TypedDict):
    """Registration capacity and optional runtime embedding coverage."""

    active: int
    limit: int
    candidate_count: int
    # Independent registrars can supply their own JSON statistics callback.
    vector_coverage: EmojiVectorCoverage | dict[str, JsonValue] | None


class EmojiCatalogCounts(TypedDict):
    """Whole-store counts independent of the current search and page."""

    total: int
    removed: int
    banned: int
    registered: int
    unregistered: int
    known: int
    unknown: int


class EmojiCatalogItem(TypedDict):
    """The digest is hidden when the catalog record has no accessible original."""

    digest: str | None
    description: str
    tags: list[str]
    is_registered: bool
    is_banned: bool
    collection_count: int
    use_count: int
    has_file: bool
    source: str | None
    is_removed: bool
    media_type: str | None
    review: EmojiReview
    collected_at: float | None
    last_used_at: float | None
    emotion_tags: list[str]
    content_tags: list[str]
    text: str
    entry_key: str
    media_kind: Literal["emoji"]


class EmojiCatalogResponse(TypedDict):
    """Sticker catalog with optional capacity and store statistics."""

    enabled: bool
    total: int
    counts: EmojiCatalogCounts | None
    capacity: EmojiCapacity | None
    next_offset: int | None
    items: list[EmojiCatalogItem]


class ImageAsset(TypedDict):
    """A historical image reference and any matching archived digest."""

    text: str
    source: MemorySource
    status: MemoryStatus
    digest: str | None
    media_kind: str


class ImageAssetsResponse(TypedDict):
    """The historical catalog omits sticker-specific statistics entirely."""

    enabled: bool
    total: int
    next_offset: int | None
    items: list[ImageAsset]


type MediaCatalogResponse = EmojiCatalogResponse | ImageAssetsResponse


class InboxPictureReference(TypedDict):
    """Message identity and position survive independently of vector coverage."""

    attachment: str
    message_id: int
    timestamp: str
    conversation: str
    digest: str | None
    position: int
    platform: str
    account_id: str
    conversation_kind: str
    recipient_id: str
    temporary_group_id: str | None
    origin: NotRequired[Literal["direct", "exact", "legacy"] | None]


class InboxPicture(InboxPictureReference):
    """An archived or indexed inbox attachment, possibly lacking a vector id."""

    kind: Literal["inbox"]
    id: int | None
    text: str
    source: None
    status: None
    index_status: Literal["ready", "disabled", "retry", "stale", "missing"]


class ArchivedPicture(TypedDict):
    """Imported image metadata includes null placeholders for inbox columns."""

    kind: Literal["archive"]
    id: int
    text: str
    source: MemorySource
    status: MemoryStatus
    digest: str | None
    timestamp: datetime | None
    attachment: None
    message_id: None
    conversation: None
    position: None
    platform: None
    account_id: None
    conversation_kind: None
    recipient_id: None
    temporary_group_id: None
    index_status: None


class PicturesResponse(TypedDict):
    """Image archive and inbox references in one filtered snapshot."""

    enabled: bool
    items: list[ArchivedPicture | InboxPicture]
    total: int
    next_offset: int | None


class IndexedImage(InboxPictureReference):
    """Public vector metadata and the permitted caption, without embeddings."""

    id: int
    text: str | None


class SimilarImage(IndexedImage):
    """An indexed image scored against the selected source."""

    score: float


class IndexedImagesResponse(TypedDict):
    """Standard cursor page with a total count."""

    enabled: bool
    items: list[IndexedImage]
    total: int
    next_before: int | None


class SimilarImagesResponse(TypedDict):
    """Similarity results omit the total and have no next page."""

    enabled: Literal[True]
    items: list[SimilarImage]
    next_before: None
