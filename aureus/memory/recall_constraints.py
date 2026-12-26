"""Adapt A_Memorix core/retrieval/dual_path.py::_is_temporal_match (AGPL-3.0).

Use verified person keys and a half-open interval over actual source timestamps.
Each independent observation can satisfy the filters separately.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from sqlite3 import Connection

from aureus.memory.fact_supports import Observation, PersonForClaim, current_at
from aureus.memory.history import MemoryEvidence
from aureus.memory.summary_protocol import SummaryScope


@dataclass(frozen=True)
class RecallConstraints:
    """An explicit subject is stricter than a participant window allowing shared events."""

    person_keys: Sequence[str] | None = None
    window_person_keys: Sequence[str] | None = None
    since: datetime | None = None
    before: datetime | None = None
    required: tuple[MemoryEvidence, ...] | None = None
    when: datetime | None = None
    is_history: bool = False
    _owners: dict[tuple[SummaryScope, str], int | None] = field(
        default_factory=dict, init=False, compare=False, repr=False
    )

    @property
    def dated(self) -> bool:
        """An explicit interval can retrieve earlier reports without making them current."""
        return self.is_history or self.since is not None or self.before is not None

    def profile_ids(self) -> tuple[int, ...] | None:
        """Restrict profile lookup to canonical People keys."""
        return (
            None
            if self.person_keys is None
            else tuple(
                dict.fromkeys(
                    int(match.group(1))
                    for key in self.person_keys
                    if (match := re.fullmatch(r"aureus:([+-]?[0-9]+)", key)) is not None
                )
            )
        )

    def in_interval(self, recorded_at: datetime | None) -> bool:
        """An undated source cannot satisfy an explicit time constraint."""
        if recorded_at is None:
            return self.since is None and self.before is None
        return (self.since is None or self.since <= recorded_at) and (
            self.before is None or recorded_at < self.before
        )

    def check_history(self, person_key: str | None, recorded_at: datetime | None) -> bool:
        """Use canonical source keys without name, title or content inference."""
        return (
            (self.person_keys is None or person_key in self.person_keys)
            and (
                self.window_person_keys is None
                or person_key is None
                or person_key in self.window_person_keys
            )
            and self.in_interval(recorded_at)
        )

    def owner_id(
        self, conn: Connection, observation: Observation, person_for_claim: PersonForClaim | None
    ) -> int | None:
        """Resolve only a verified, attributed account once per query."""
        sender = observation.assertion.sender_id
        if not sender or not person_for_claim:
            return None
        key = (observation.scope, sender)
        if key not in self._owners:
            self._owners[key] = person_for_claim(conn, *key)
        return self._owners[key]

    def check_observation(
        self, conn: Connection, observation: Observation, person_for_claim: PersonForClaim | None
    ) -> bool:
        """Unresolved accounts cannot masquerade as unowned, shared observations."""
        if self.required is not None and not all(
            e in self.required for e in observation.evidence()
        ):
            return False
        if not self.in_interval(observation.observed_at):
            return False
        if not self.dated and not current_at(observation, self.when):
            return False
        if self.person_keys is None and self.window_person_keys is None:
            return True
        if not observation.assertion.sender_id:
            return self.person_keys is None
        person = self.owner_id(conn, observation, person_for_claim)
        return person is not None and self.check_history(
            f"aureus:{person}", observation.observed_at
        )


def candidate_observation(
    conn: Connection, constraints: RecallConstraints, references: Sequence[str]
) -> tuple[str | None, datetime | None, str] | None:
    """Choose a verified legacy input. A later extraction timestamp is not its source date."""
    for reference in references:
        if reference.startswith("timeline:"):
            row = conn.execute(
                """SELECT CASE WHEN json_type(metadata, '$.person_id')='integer'
                    THEN 'aureus:'||json_extract(metadata,'$.person_id') END,timestamp
                    FROM timeline WHERE id=?""",
                (reference.removeprefix("timeline:"),),
            ).fetchone()
            stamp = datetime.fromisoformat(row[1]) if row and row[1] else None
        else:
            row = conn.execute(
                "SELECT person_key,recorded_at FROM memory_history WHERE source_key=?", (reference,)
            ).fetchone()
            stamp = datetime.fromtimestamp(row[1], UTC) if row and row[1] is not None else None
        if row and constraints.check_history(row[0], stamp):
            return row[0], stamp, reference
    return None
