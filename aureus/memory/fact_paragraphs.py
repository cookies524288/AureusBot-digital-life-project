"""Bind each published paragraph or graph edge to every effective supporting fact (D516)."""

import json
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from sqlite3 import Connection, Row

from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    EvidenceCheck,
    Observation,
    ScopeCheck,
    fact_revision,
    normalized_fact,
    scope_of,
    valid_groups,
)
from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.memory.summary_exclusions import message_key
from aureus.memory.summary_protocol import SummaryDelta, SummaryScope, SummaryWindow
from aureus.memory.token_index import refresh_tokens

type Edge = tuple[str, str, str]


def _store_unit(
    conn: Connection,
    window: SummaryWindow,
    text: str,
    relation: Edge | None,
    members: dict[int, str],
    sources: list[str],
    timestamp: datetime,
) -> None:
    """A standalone delta keeps manual editing, removal and embedding identity stable."""
    key = message_key(window.scope, sources)
    if (
        text
        and conn.execute(
            "SELECT 1 FROM memory_exclusions WHERE kind='summary_delta' AND source_key=?", (key,)
        ).fetchone()
    ):
        return
    edges = (
        "[]"
        if not relation
        else json.dumps(
            [dict(zip(("subject", "predicate", "object"), relation, strict=True))],
            ensure_ascii=False,
        )
    )
    # Retry can use a different set of local fact IDs, but must not duplicate the unit.
    for (existing,) in conn.execute(
        """SELECT d.id FROM memory_fact_dependencies link
           JOIN memory_summary_deltas d ON d.id=link.delta_id
           WHERE link.fact_id=? AND d.route=? AND d.visibility=?
             AND d.summary=? AND d.relations=?""",
        (next(iter(members)), *window.scope, text, edges),
    ):
        if (
            dict(
                conn.execute(
                    "SELECT fact_id,revision FROM memory_fact_dependencies WHERE delta_id=?",
                    (existing,),
                )
            )
            == members
        ):
            return
    delta = conn.execute(
        """INSERT INTO memory_summary_deltas
           (route,visibility,summary,entities,relations,recorded_at)
           VALUES(?,?,?,'[]',?,?) RETURNING id""",
        (*window.scope, text, edges, timestamp.isoformat()),
    ).fetchone()[0]
    refresh_tokens(conn, "summary_delta", delta)
    conn.executemany(
        "INSERT INTO memory_fact_dependencies VALUES(?,?,?,?,?)",
        [
            (delta, identifier, 0 if relation else -1, revision, key)
            for identifier, revision in members.items()
        ],
    )


def publish_units(
    conn: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    targets: dict[str, int],
    timestamp: datetime,
    check: EvidenceCheck,
) -> None:
    """Ignore dependent material of excluded facts. No ungrounded batch fallback."""
    if window.protocol < 2 or window.targets or not (window.units or delta.relations):
        return
    sources = {fact.fact_id: fact.source.message_id for fact in delta.facts}
    members: dict[int, Row] = {}
    for row in conn.execute(
        RESOURCE_ROWS + " WHERE fact.id IN (SELECT value FROM json_each(?))",
        (json.dumps(tuple(set(targets.values()))),),
    ):
        if _effective(conn, row, window.scope, check):
            members[row["id"]] = row

    def publish(labels: tuple[str, ...], text: str, relation: Edge | None) -> None:
        if not labels or any(targets.get(label) not in members for label in labels):
            return
        ids = {targets[label] for label in labels}
        if (
            text
            and len(ids) == 1
            and normalized_fact(text) == normalized_fact(members[next(iter(ids))]["text"])
        ):
            return
        if relation and not any(
            relation[0] in members[i]["text"] and relation[2] in members[i]["text"] for i in ids
        ):
            return
        if relation and len(ids) == 1:
            # Pre-D516 deltas attach verified edges to their inline facts.
            member = members[next(iter(ids))]
            if scope_of(member) == window.scope and any(
                (edge["subject"], edge["predicate"], edge["object"]) == relation
                for edge in json.loads(member["relations"])
            ):
                return
        _store_unit(
            conn,
            window,
            text,
            relation,
            {i: fact_revision(members[i]) for i in ids},
            [sources[label] for label in labels],
            timestamp,
        )

    for unit in window.units:
        publish(unit.supports, unit.text, None)
    for edge in delta.relations:
        publish(tuple(edge.supports), "", (edge.subject, edge.predicate, edge.object))


def _effective(
    conn: Connection,
    row: Row,
    scope: SummaryScope,
    check: EvidenceCheck,
    eligible: Callable[[Observation], bool] | None = None,
) -> Observation | None:
    if (
        row["superseded_by"] is not None
        or row["is_removed"]
        or row["is_bundle_removed"]
        or not row["is_enabled"]
        or row["edited_content"] is not None
    ):
        return None
    return next(
        valid_groups(conn, row, check, lambda candidate: candidate == scope, eligible=eligible),
        None,
    )


def _verified(
    conn: Connection,
    delta: Row,
    check: EvidenceCheck,
    eligible: Callable[[Observation], bool] | None = None,
) -> dict[int, tuple[Row, Observation]]:
    """A missing member invalidates the whole unit, including its edited variant."""
    result: dict[int, tuple[Row, Observation]] = {}
    for key, revision in conn.execute(
        "SELECT fact_id,revision FROM memory_fact_dependencies WHERE delta_id=?",
        (delta["id"],),
    ):
        row = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (key,)).fetchone()
        if (
            not row
            or fact_revision(row) != revision
            or not (group := _effective(conn, row, scope_of(delta), check, eligible))
        ):
            return {}
        result[key] = (row, group)
    return result


def bound_paragraphs(
    conn: Connection,
    check: EvidenceCheck,
    allows: ScopeCheck,
    delta_ids: set[int] | None,
    since: datetime | None = None,
    through: datetime | None = None,
    include_inactive: bool = False,
    eligible: Callable[[Observation], bool] | None = None,
) -> Iterator[HistoricalMemory]:
    """Read bound paragraphs separately from legacy parent deltas with inline facts."""
    if delta_ids is not None and not delta_ids:
        return
    where = ["d.summary<>''", "EXISTS(SELECT 1 FROM memory_fact_dependencies WHERE delta_id=d.id)"]
    args = []
    if delta_ids is not None:
        where.append("d.id IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(tuple(delta_ids)))
    if since and through:
        where.append("d.recorded_at BETWEEN ? AND ?")
        args.extend((since.isoformat(), through.isoformat()))
    for row in conn.execute(
        """SELECT d.*,e.edited_content,coalesce(e.is_enabled,1) AS enabled,
                  coalesce(e.is_removed,0) AS removed
           FROM memory_summary_deltas d LEFT JOIN memory_edits e
           ON e.kind='summary_delta' AND e.entry_id=d.id
           WHERE NOT coalesce(e.is_bundle_removed,0) AND """
        + " AND ".join(where),
        args,
    ):
        enabled, removed = bool(row["enabled"]), bool(row["removed"])
        if not allows(scope_of(row)) or (not include_inactive and (not enabled or removed)):
            continue
        if not (members := _verified(conn, row, check, eligible)) or not allows(scope_of(row)):
            continue
        yield HistoricalMemory(
            MemorySource("aureus", "memory", "summary_deltas", (row["id"],)),
            row["edited_content"] or row["summary"],
            "会话摘要",
            recorded_at=(
                max((g.observed_at for _, g in members.values() if g.observed_at), default=None)
                if eligible
                else datetime.fromisoformat(row["recorded_at"])
            ),
            entry_id=row["id"],
            evidence=tuple(dict.fromkeys(e for _, g in members.values() for e in g.evidence())),
            is_enabled=enabled,
            is_removed=removed,
            is_recallable=enabled and not removed,
            original_text=row["summary"] if row["edited_content"] is not None else None,
        )


def bound_edges(
    conn: Connection,
    check: EvidenceCheck,
    allows: ScopeCheck,
    potential_seed: Callable[[str], bool],
    delta_ids: Sequence[int],
    eligible: Callable[[Observation], bool] | None = None,
    owner_key_of: Callable[[Observation], str | None] | None = None,
) -> Iterator[tuple[SummaryScope, Edge, HistoricalMemory]]:
    """Only a grounded fact containing both endpoints can represent a verified edge."""
    for row in conn.execute(
        """SELECT * FROM memory_summary_deltas d WHERE id IN (SELECT value FROM json_each(?))
            AND relations<>'[]' AND EXISTS(
                SELECT 1 FROM memory_fact_dependencies WHERE delta_id=d.id
            ) ORDER BY id DESC""",
        (json.dumps(delta_ids),),
    ):
        scope = scope_of(row)
        if not allows(scope):
            continue
        [relation] = json.loads(row["relations"])
        subject, target = relation["subject"], relation["object"]
        if not (potential_seed(subject) or potential_seed(target)):
            continue
        members = _verified(conn, row, check, eligible)
        for identifier, (fact, group) in members.items():
            if subject in fact["text"] and target in fact["text"] and allows(scope):
                yield (
                    scope,
                    (subject, relation["predicate"], target),
                    HistoricalMemory(
                        MemorySource("aureus", "memory", "summary_facts", (identifier,)),
                        fact["text"],
                        "会话事实",
                        recorded_at=group.observed_at,
                        person_key=owner_key_of(group) if owner_key_of else None,
                        is_shared_fact=not group.assertion.sender_id,
                        evidence=group.evidence(),
                    ),
                )
                break
