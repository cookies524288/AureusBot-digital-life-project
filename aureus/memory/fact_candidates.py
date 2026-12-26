"""Read same-owner, revision-checked candidate lists for one comparison batch.

Adapted from A_Memorix 2.0.0 FactDeduplicator._candidates and plan (AGPL-3.0,
src/A_memorix/core/utils/fact_deduplication.py). Only eligible originals can
participate in lexical and compatible vector ranking.
"""

from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.memory.fact_comparisons import ComparisonProgress
from aureus.memory.fact_decision import FactDecision
from aureus.memory.fact_deduplication import BATCH, Claim, Comparison, compare
from aureus.memory.fact_supports import candidate_facts, observation
from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.memory.knowledge_vectors import KnowledgeItem, find_vectors, vector_available
from aureus.memory.summary_exclusions import excluded_facts
from aureus.memory.summary_protocol import SummaryDelta, SummaryWindow

if TYPE_CHECKING:
    from aureus.memory.index import MemoryIndex


@dataclass(frozen=True)
class CandidateBatch:
    """An off-loop snapshot. Empty vector inputs require no embedding call."""

    comparisons: tuple[Comparison, ...]
    vector_inputs: tuple[tuple[KnowledgeItem, ...], ...]


def _verified(
    conn: Connection,
    index: "MemoryIndex",
    window: SummaryWindow,
    owner: str,
    ids: tuple[int, ...] | None = None,
) -> tuple[Claim, ...]:
    check, allows = index.summary_evidence, index.summary_scope_allowed
    if check is None or allows is None or not allows(window.scope):
        return ()
    facts = candidate_facts(
        conn,
        window.scope,
        owner,
        check,
        allows,
        index.summary_person_for_claim,
        fact_ids=ids,
    )
    return tuple(Claim.verified(item, owner) for item in facts)


def _vector_items(
    conn: Connection,
    space: str,
    options: tuple[Claim, ...],
) -> tuple[KnowledgeItem, ...]:
    if not options or not vector_available(conn):
        return ()
    result = []
    for row in options:
        if not isinstance(row.identifier, int):
            continue
        source = MemorySource("aureus", "memory", "summary_facts", (row.identifier,))
        item = KnowledgeItem("fact", HistoricalMemory(source, row.text))
        if conn.execute(
            """SELECT 1 FROM memory_knowledge_vectors WHERE embedding_space=?
               AND item_kind='fact' AND item_key=? AND fingerprint=?""",
            (space, item.key, item.fingerprint),
        ).fetchone():
            result.append(item)
    return tuple(result)


def read_candidates(
    index: "MemoryIndex",
    window: SummaryWindow,
    delta: SummaryDelta,
    progress: ComparisonProgress,
    space: str | None,
    now: datetime,
) -> CandidateBatch:
    """Check exclusions and observations before reserving any optional calls."""
    offset = len(progress.decisions)
    earlier: list[Claim] = []
    candidates: dict[str, tuple[Claim, ...]] = {}
    comparisons: list[Comparison] = []
    vector_inputs: list[tuple[KnowledgeItem, ...]] = []
    with index.read_connection() as conn:
        conn.execute("BEGIN")
        excluded = excluded_facts(conn, window, delta)
        for position, fact in enumerate(delta.facts[: offset + BATCH]):
            claim = Claim.proposed(fact, delta, window)
            original = observation(conn, window, delta, fact, index.summary_person_for_claim, now)
            if (
                fact.fact_id in excluded
                or conn.execute(
                    "SELECT 1 FROM memory_fact_supports WHERE observation=?", (original.key,)
                ).fetchone()
            ):
                if position < offset:
                    continue
                comparisons.append(Comparison(claim, (), FactDecision(fact.fact_id, "keep")))
                vector_inputs.append(())
                continue
            if position < offset:
                earlier.append(claim)
                continue
            i = position - offset
            if claim.owner not in candidates:
                candidates[claim.owner] = _verified(conn, index, window, claim.owner)
            recent = candidates[claim.owner]
            by_id = {row.identifier: row for row in recent}
            ranked = (
                tuple(by_id[key] for key in progress.vector_ids[i] if key in by_id)
                if progress.vector_ids and progress.space == space
                else ()
            )
            entry = compare(claim, recent, ranked, earlier)
            comparisons.append(entry)
            vector_inputs.append(
                _vector_items(
                    conn, space, tuple(row for row in recent if row.identity() == claim.identity())
                )
                if space and not progress.vector_ids and not entry.fixed
                else ()
            )
            earlier.append(claim)
    return CandidateBatch(tuple(comparisons), tuple(vector_inputs))


def rank_candidates(
    index: "MemoryIndex",
    batch: CandidateBatch,
    space: str,
    vectors: tuple[tuple[float, ...], ...],
) -> tuple[tuple[int, ...], ...]:
    """Recheck stored fingerprints and rank only compatible current knowledge vectors."""
    rows: list[tuple[int, ...]] = []
    inputs = iter(vectors)
    with index.read_connection() as conn:
        conn.execute("BEGIN")
        for items in batch.vector_inputs:
            if not items:
                rows.append(())
                continue
            hits = find_vectors(
                conn,
                space,
                next(inputs),
                items,
                BATCH,
                summaries=lambda _: (),
                summary_kinds=set(),
            )
            rows.append(tuple(key for hit, _ in hits if isinstance(key := hit.source.key[0], int)))
    return tuple(rows)


def current_candidates(
    conn: Connection,
    index: "MemoryIndex",
    window: SummaryWindow,
    batch: CandidateBatch,
) -> bool:
    """Recheck all supplied revisions, including authorized cross-conversation matches."""
    for entry in batch.comparisons:
        selected = {
            option.identifier: option
            for option in entry.options
            if isinstance(option.identifier, int)
        }
        if selected:
            current = _verified(conn, index, window, entry.fact.owner, tuple(selected))
            if {row.identifier: row for row in current} != selected:
                return False
    return True
