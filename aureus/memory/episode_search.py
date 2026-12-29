"""Rank episode projections without treating a relationship as an event.

Adapted from A_Memorix core/utils/episode_retrieval_service.py::
_rank_projected_rows and _fuse_branches (AGPL-3.0). Use Aureus RRF once
for direct, textual and relationship evidence. Never add an episode twice
within a branch.
"""

from collections.abc import Sequence
from datetime import datetime
from sqlite3 import Connection

from aureus.memory.episode_store import visible_episodes
from aureus.memory.fact_supports import EvidenceCheck, PersonForClaim, ScopeCheck
from aureus.memory.graph_recall import search_graph_relations
from aureus.memory.history import (
    HistoricalMemory,
    MemorySource,
    active_history_knowledge,
    search_history,
)
from aureus.memory.index_store import MAX_HIT_CHARS, MemoryHit
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.sparse import ranked_matches
from aureus.memory.token_index import episode_link


def _direct(
    conn: Connection,
    terms: Sequence[str],
    limit: int,
    criteria: RecallConstraints,
    check: EvidenceCheck,
    allows: ScopeCheck,
) -> list[MemoryHit]:
    hits = []
    matches = ranked_matches(terms, "summary_delta")
    source = matches.source("memory_conversation_episodes e", "e.delta_id")
    rows = conn.execute(
        matches.prefix
        + f"""SELECT e.delta_id,{matches.scores}
        FROM {source} ORDER BY relevance DESC,sparse_score,e.ends_at DESC,e.delta_id DESC""",
        matches.parameters,
    )
    for identifier, score, rank in rows:
        for event in visible_episodes(conn, (allows, check), {identifier}, constraints=criteria):
            hits.append(MemoryHit.from_knowledge(event, score, rank))
            if len(hits) == limit:
                return hits
    return hits


def _local_inputs(
    conn: Connection,
    terms: Sequence[str],
    limit: int,
) -> list[MemorySource]:
    inputs = []
    for kind, table in (("summary", "summary_facts"), ("summary_delta", "summary_deltas")):
        matches = ranked_matches(terms, kind)
        if not matches.prefix:
            continue
        inputs.extend(
            MemorySource("aureus", "memory", table, (identifier,))
            for (identifier,) in conn.execute(
                matches.prefix
                + """SELECT entry_id FROM matches
                WHERE EXISTS(SELECT 1 FROM memory_episode_inputs i
                    WHERE i.kind=? AND i.entry_id=matches.entry_id)
                ORDER BY relevance DESC,sparse_score,entry_id DESC LIMIT ?""",
                (*matches.parameters, kind, limit),
            )
        )
    return inputs


def _projected(
    conn: Connection,
    now: datetime,
    criteria: RecallConstraints,
    proofs: Sequence[MemorySource],
    check: EvidenceCheck | None,
    allows: ScopeCheck | None,
    limit: int,
) -> list[MemoryHit]:
    ranked: dict[str, tuple[HistoricalMemory, list[int]]] = {}
    for rank, proof in enumerate(dict.fromkeys(proofs)):
        projected = []
        if check and allows and proof.table in ("summary_facts", "summary_deltas"):
            kind = "summary" if proof.table == "summary_facts" else "summary_delta"
            ids = {
                row[0]
                for row in conn.execute(
                    """SELECT m.delta_id FROM memory_episode_inputs i
                JOIN memory_episode_members m ON m.input_id=i.id WHERE i.kind=? AND i.entry_id=?""",
                    (kind, proof.key[0]),
                )
            }
            projected.extend(visible_episodes(conn, (allows, check), ids, constraints=criteria))
        elif proof.table == "paragraphs":
            sources = tuple(
                MemorySource.decode(key)
                for (key,) in conn.execute(
                    """
                SELECT h.source_key FROM memory_token_fts CROSS JOIN memory_token_documents d
                ON memory_token_fts.rowid=d.id JOIN memory_token_coverage c
                ON c.kind=d.kind AND c.generation=d.generation
                JOIN memory_history h ON h.id=d.entry_id
                WHERE d.kind='history' AND memory_token_fts MATCH ?""",
                    ('"' + episode_link(proof.encode()) + '"',),
                )
            )
            if sources:
                projected.extend(
                    record
                    for record in active_history_knowledge(conn, now, source=sources)
                    if criteria.check_history(record.person_key, record.recorded_at)
                    and any(e.source == proof for e in record.evidence)
                )
        for event in projected:
            if event.recorded_at is None and not criteria.in_interval(None):
                continue
            ranked.setdefault(event.source.encode(), (event, []))[1].append(rank)
    order = sorted(
        ranked,
        key=lambda key: (
            ranked[key][1][0],
            -len(ranked[key][1]),
            -date.timestamp() if (date := ranked[key][0].recorded_at) else float("inf"),
            key,
        ),
    )
    return [MemoryHit.from_knowledge(ranked[key][0], 1) for key in order[:limit]]


def episode_branches(
    conn: Connection,
    keywords: Sequence[str],
    criteria: RecallConstraints,
    limit: int,
    *,
    now: datetime,
    check: EvidenceCheck | None,
    allows: ScopeCheck | None,
    resolve: PersonForClaim | None,
    graph_enabled: bool,
) -> tuple[list[MemoryHit], list[MemoryHit], list[MemoryHit]]:
    """Rank verified dated reports and imported episodes. Never include an action receipt."""
    people = tuple(criteria.person_keys) if criteria.person_keys is not None else None

    def imported(only: bool) -> list[tuple[HistoricalMemory, int, float]]:
        return search_history(
            conn,
            keywords,
            limit,
            now=now,
            person_keys=people,
            window_person_keys=criteria.window_person_keys,
            since=criteria.since,
            before=criteria.before,
            episode_only=only,
        )

    direct = [
        MemoryHit.from_knowledge(item, relevance, bm25) for item, relevance, bm25 in imported(True)
    ]
    if check and allows:
        direct.extend(_direct(conn, keywords, limit, criteria, check, allows))
    direct.sort(
        key=lambda h: (
            h.relevance,
            h.recorded_at.timestamp() if h.recorded_at else float("-inf"),
            -h.sparse_score,
        ),
        reverse=True,
    )
    if not keywords:
        return direct[:limit], [], []
    paragraphs = [
        item.source for item, _, _ in imported(False) if item.source.table == "paragraphs"
    ]
    if check and allows:
        paragraphs.extend(_local_inputs(conn, keywords, limit))
    relations = []
    if graph_enabled:
        for item in search_graph_relations(
            conn,
            keywords,
            limit,
            now=now,
            max_chars=MAX_HIT_CHARS,
            check=check,
            allows=allows,
            constraints=criteria,
            person_for_claim=resolve,
        ):
            if item.source.table == "summary_facts":
                relations.append(item.source)
            else:
                relations.extend(e.source for e in item.evidence if e.source)
    return (
        direct[:limit],
        _projected(conn, now, criteria, paragraphs, check, allows, limit),
        _projected(conn, now, criteria, relations, check, allows, limit),
    )
