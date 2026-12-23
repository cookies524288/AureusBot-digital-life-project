"""Memory inspection, correction and profile maintenance HTTP responses."""

from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from typing_extensions import TypedDict

from aureus.memory import LifecycleAction, MemorySource
from aureus.memory.correction import CorrectionOperation
from aureus.memory.lifecycle import LifecycleOperation
from aureus.memory.removal_operations import MemoryRemovalOperation


class MemoryInspectionCheck(TypedDict):
    """One diagnostic count within the visible local text index."""

    key: Literal["disabled", "removed", "visibility_mismatch"]
    label: str
    detail: str
    count: int


class MemoryInspectionResponse(TypedDict):
    """Coverage and checks for the current channel."""

    coverage: str
    checked: int
    checks: list[MemoryInspectionCheck]


class MemoryOperationsResponse(TypedDict):
    """Visible removal, restore and permanent removal operations."""

    enabled: bool
    items: list[MemoryRemovalOperation]
    total: int
    next_offset: int | None


class MemoryChangeCount(TypedDict):
    """Number of entries changed by a confirmed batch."""

    changed: int


class MemoryCorrectionsResponse(TypedDict):
    """Paginated correction history without source text."""

    enabled: bool
    items: list[CorrectionOperation]
    total: int
    next_offset: int | None


class MemoryRollbackResponse(TypedDict):
    """Acknowledgement of a completed correction rollback."""

    rolled_back: bool


class MemoryHistoryResponse(TypedDict):
    """Audit entries for one authorized source."""

    items: list[LifecycleOperation]
    total: int


class MemoryState(TypedDict):
    """All fields are present even when their values match LifecycleState defaults."""

    edited_content: str | None
    is_enabled: bool
    is_removed: bool
    is_frozen: bool
    is_protected: bool


class MemoryPlan(TypedDict):
    """The target, new effective state and opaque plan identifier."""

    source: MemorySource
    state: MemoryState
    plan_id: str


class MemoryPreviewResponse(MemoryPlan):
    """Original and proposed text with the version and expiry for confirmation."""

    before: MemoryState
    expires_at: datetime
    action: LifecycleAction
    original_version: str
    before_text: str
    after_text: str


class MemoryPlanResponse(MemoryPlan):
    """State after applying or undoing an existing plan."""

    status: Literal["applied", "undone"]


class EffectiveProfile(TypedDict):
    """Profile content with positions into the visible evidence choices."""

    summary: str | None
    aliases: list[str]
    evidence: list[int]


class ProfileOverrides(TypedDict):
    """Editable overrides excluding the internal snapshot anchor."""

    summary: str | None
    aliases: list[str] | None
    evidence: list[int] | None


class ProfileChange(TypedDict):
    """An applied plan and its current undo eligibility."""

    id: str
    applied_at: str
    undone_at: str | None
    can_undo: bool


class ProfileMaintenanceResponse(TypedDict):
    """Original evidence choices, visible profile, edits and audit history."""

    choices: list[JsonValue]
    effective: EffectiveProfile
    edit: ProfileOverrides
    history: list[ProfileChange]


class ProfilePreviewResponse(TypedDict):
    """Projected profile values for a specific source version."""

    plan_id: str
    version: str
    choices: list[JsonValue]
    before: EffectiveProfile
    after: EffectiveProfile
