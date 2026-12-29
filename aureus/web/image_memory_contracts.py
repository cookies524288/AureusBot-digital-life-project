"""Operator contracts for image memory. Handles belong to one signed-in session."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from typing_extensions import TypedDict

from aureus.heartbeat.memory_query import CivilDate, PersonReference, check_range
from aureus.memory.history_jobs import HistoryMode
from aureus.memory.image_history import ImageHistoryJob, ImageTier
from aureus.memory.image_maintenance import ChangeAction, ChangeCounts, ChangeTarget
from aureus.memory.image_occurrences import ImageKind
from aureus.memory.image_work_review import ImageWorkEntry, Purpose
from aureus.web.memory_history_api import ControlHistory, ConversationChoice

type Handle = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Source = Literal["received", "sent", "forward", "maibot", "package"]
type ImageMemoryState = Literal["pending", "active", "disabled"]
type Section = Literal["occurrences", "observations", "links", "similar"]
type View = Literal["assets", "occurrences"]
type Calls = Annotated[int, Field(ge=0, le=2**31 - 1)]


class ImageMemoryPageQuery(BaseModel):
    """GET parameters are parsed from the URL, including decimal page numbers."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    offset: int = Field(default=0, ge=0, le=2**63 - 1)
    limit: int = Field(default=20, ge=1, le=100)


class ImageMemoryFilters(ImageMemoryPageQuery):
    """Combine filters before grouping and pagination."""

    view: View = "assets"
    q: str = Field(default="", max_length=256)
    source: Source | None = None
    kind: ImageKind | None = None
    conversation: Handle | None = None
    sender: Handle | None = None
    from_date: CivilDate | None = None
    before_date: CivilDate | None = None
    availability: Literal["available", "missing"] | None = None
    state: ImageMemoryState | None = None

    @model_validator(mode="after")
    def dates(self) -> Self:
        """Only ordered local calendar ranges are accepted."""
        check_range(self.from_date, self.before_date)
        return self


class ImageMemorySection(ImageMemoryPageQuery):
    """Read one section of a currently authorized detail."""

    section: Section = "occurrences"


class ImageMemoryWorkFilter(ImageMemoryPageQuery):
    """Work counters are restricted to the requested purpose and state."""

    purpose: Purpose | None = None
    state: Literal["pending", "leased", "done", "deferred", "stale", "failed"] | None = None


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class ImageMemoryEdit(_Input):
    """Only a correction targets an existing observation."""

    operation: Literal["add", "correct"]
    occurrence: Handle
    observation: Handle | None = None
    expected_revision: Handle
    text: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def matches_operation(self) -> Self:
        """Do not silently turn a correction into an insertion."""
        if (self.operation == "correct") != (self.observation is not None):
            raise ValueError("纠正时必须指定原观察，新增时不能指定原观察")
        return self


class ImageMemoryChange(_Input):
    """An asset selection consists only of explicitly reviewed encounter handles."""

    target: ChangeTarget
    handles: list[Handle] = Field(min_length=1, max_length=100)
    action: ChangeAction
    expected_revision: Handle

    @model_validator(mode="after")
    def check_selection(self) -> Self:
        """Single selections and explicit asset subsets have distinct semantics."""
        if len(set(self.handles)) != len(self.handles) or (
            self.target != "asset_selection" and len(self.handles) != 1
        ):
            raise ValueError("请选择不重复的图片记录，批量操作请按原图选择")
        if (self.action == "remove" and self.target not in ("occurrence", "asset_selection")) or (
            self.action == "unlink" and self.target != "link"
        ):
            raise ValueError("图片操作和所选记录不匹配")
        return self


class ImageMemoryCounts(_Input):
    """Require every reviewed count, including zeroes, before applying a change."""

    occurrences: Calls
    observations: Calls
    links: Calls
    work: Calls
    pending_links: Calls
    history: Calls
    reinforcement: Calls
    vectors: Calls
    exclusions: Calls
    surviving_occurrences: Calls
    surviving_owners: Calls
    shared_files: Calls
    independent_targets: Calls

    def reviewed(self) -> ChangeCounts:
        """Convert the strict public echo to the Memory owner's receipt."""
        return ChangeCounts(**self.model_dump())


class ImageMemoryApply(ImageMemoryChange):
    """Permanent removal requires additional explicit confirmation."""

    reference: Handle
    counts: ImageMemoryCounts
    destructive: bool = False


class ImageMemoryRetry(ControlHistory):
    """A retry cannot reset the attempts or exceed the remaining allowance."""

    remaining: Calls


class ImageMemoryLimits(_Input):
    """Each dispatch stage has its own reviewed ceiling."""

    vector: Calls
    recognition: Calls
    summary: Calls


class _Tier(_Input):
    tier: ImageTier
    limits: ImageMemoryLimits

    @model_validator(mode="before")
    @classmethod
    def tier_is_integer(cls, data: object) -> object:
        """Reject booleans and floating point equivalents of integer literals."""
        if isinstance(data, dict) and type(data.get("tier")) is not int:
            raise ValueError("请选择有效档位")
        return data


class ImageMemoryHistorySelection(_Tier):
    """Review new historical image work, separately from text processing."""

    mode: HistoryMode
    person: PersonReference | None = None
    conversation: Handle | None = None
    owner: Handle | None = None
    from_date: CivilDate | None = None
    before_date: CivilDate | None = None
    kinds: list[ImageKind] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def dates(self) -> Self:
        """Only ordered local calendar ranges are accepted."""
        check_range(self.from_date, self.before_date)
        return self


class ImageMemoryHistoryStart(_Tier):
    """Do not allow an older text approval to authorize image work."""

    reference: Handle
    confirmed_count: StrictInt = Field(gt=0, le=2**63 - 1)
    intent: Literal["start_image_history"]


class ImageMemoryTotals(TypedDict):
    """All counts are from the same filtered population."""

    assets: int
    occurrences: int
    observations: int
    links: int


class ImageMemoryItem(TypedDict):
    """An active observation may provide a short preview. Inactive text stays in detail."""

    handle: str
    type: Literal["asset", "occurrence"]
    revision: str
    kind: ImageKind
    source: Source
    conversation: str
    sender: str | None
    state: ImageMemoryState
    text: str
    last_seen: datetime | None
    available: bool
    thumbnail: str | None
    index_status: Literal["ready", "disabled", "missing", "stale"]
    occurrences: int
    observations: int
    links: int


class ImageMemoryPage(TypedDict):
    """Grouped assets or individual appearances with authorized filter choices."""

    items: list[ImageMemoryItem]
    write_enabled: bool
    recall_enabled: bool
    counts: ImageMemoryTotals
    total: int
    next_offset: int | None
    revision: str
    conversations: list[ConversationChoice]
    senders: list[ConversationChoice]


class ImageMemoryDetailRow(TypedDict):
    """A child row always identifies its own occurrence and its separate revision."""

    handle: str
    occurrence: str
    occurrence_state: ImageMemoryState
    revision: str
    state: str
    source: Source
    kind: str
    text: str
    conversation: str
    sender: str | None
    observed_at: datetime | None
    confirmation: str | None
    target: str | None
    superseded_by: str | None
    score: float | None
    thumbnail: str | None


class ImageMemoryDetail(TypedDict):
    """A section never includes inaccessible siblings or their totals."""

    item: ImageMemoryItem
    revision: str
    section: Section
    items: list[ImageMemoryDetailRow]
    total: int
    next_offset: int | None


class ImageMemoryEdited(TypedDict):
    """The new observation and its updated encounter revision."""

    handle: str
    status: Literal["active"]
    revision: str


class ImageMemoryProgress(TypedDict):
    """Progress, grants and selection choices for the existing Memory work panel."""

    items: list[ImageWorkEntry]
    total: int
    next_offset: int | None
    stages: dict[str, int]
    oldest_due: datetime | None
    jobs: list[ImageHistoryJob]
    conversations: list[ConversationChoice]
    owners: list[ConversationChoice]
    can_start: bool
    can_preview: bool
    routes: dict[str, bool]
