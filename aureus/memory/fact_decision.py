"""Bound decisions carry revisions, never model-supplied storage identifiers."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class FactDecision:
    """An integer references storage, a string an earlier fact in the same proposal."""

    local_id: str
    action: Literal["keep", "reuse", "possible_duplicate"]
    target: int | str | None = None
    revision: str = ""
    possible: tuple[int | str, ...] = ()
