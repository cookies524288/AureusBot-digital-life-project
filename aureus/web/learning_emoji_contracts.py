"""Emoji catalog, upload and thumbnail operations in the learning workbench."""

from typing import Literal

from typing_extensions import TypedDict

from aureus.memory.emoji import EmojiReview

from .learning_workbench_contracts import WorkbenchDeletion, WorkbenchReceipt
from .media_resource_contracts import EmojiCatalogCounts, EmojiVectorCoverage


class WorkbenchEmoji(TypedDict):
    """Workbench catalog row with a same-origin URL for the original."""

    id: int
    entry_key: str
    full_path: str
    format: str
    emoji_hash: str
    description: str
    query_count: int
    usage_count: int
    is_registered: bool
    is_banned: bool
    review: EmojiReview
    waiting_registration: bool
    registration_block_reason: Literal["missing_description"] | None
    is_removed: bool
    status: Literal["discarded", "adopted", "known", "unknown"]
    emotion: str | None
    record_time: float | int
    register_time: float | None
    last_used_time: float | None


class WorkbenchEmojiStatistics(EmojiCatalogCounts):
    """Live catalog totals and counts keyed by media format."""

    registration_limit: int
    review_auto_register: bool
    adopted: int
    discarded: int
    candidate_count: int
    formats: dict[str, int]
    top_used: tuple[()]


class WorkbenchEmojiVectors(TypedDict):
    """Embedding details when a coverage source is available."""

    candidate_count: int
    vector_coverage: EmojiVectorCoverage | None


class WorkbenchEmojiReview(WorkbenchReceipt):
    """The registration result is independent of the review verdict."""

    data: WorkbenchEmoji
    is_registered: bool
    reason: str | None


class WorkbenchEmojiDeletion(WorkbenchDeletion):
    """Retained failure fields for the atomic removal operation."""

    failed_count: int
    failed_ids: list[int]


class WorkbenchEmojiUpload(TypedDict):
    """One uploaded file identified by its content digest."""

    success: Literal[True]
    digest: str
    created: bool
    registered: bool


class EmojiFileAccepted(TypedDict):
    """Successful batch member, including an existing image."""

    success: Literal[True]
    filename: str
    id: int
    existed: bool
    registered: bool


class EmojiFileRejected(TypedDict):
    """A failed batch member reports an error without a catalog identifier."""

    success: Literal[False]
    filename: str
    error: str


class WorkbenchEmojiBatchUpload(WorkbenchReceipt):
    """Separate upload outcomes in original input order."""

    total: int
    uploaded: int
    failed: int
    details: list[EmojiFileAccepted | EmojiFileRejected]


class ThumbnailCacheStatistics(TypedDict):
    """Cache directory name, size and active image coverage."""

    success: Literal[True]
    cache_dir: str
    total_count: int
    total_size_mb: float
    emoji_count: int
    coverage_percent: float | int


class ThumbnailPreheat(WorkbenchReceipt):
    """Generated, already cached and failed thumbnails."""

    generated_count: int
    skipped_count: int
    failed_count: int


class ThumbnailCleanup(WorkbenchReceipt):
    """Deleted and retained derived files."""

    cleaned_count: int
    kept_count: int
