"""Immutable outcomes for partially verified conversation proposals (D516)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PendingFact:
    """A rejected dependency group. The work log exposes the safe code and field only."""

    local_id: str
    reason: str
    field: str
    repairable: bool
    disputed: tuple[int, ...] = ()
    sequence: int | None = None


@dataclass(frozen=True)
class SummaryUnit:
    """A verified paragraph with local, resolved fact dependencies."""

    text: str
    supports: tuple[str, ...]
