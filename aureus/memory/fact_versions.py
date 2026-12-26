"""Effective source order and unresolved corrections for verified claims (D516)."""

import json
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection, Row

from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    PersonForClaim,
    ScopeCheck,
    fact_revision,
    observations,
)
from aureus.memory.summary_protocol import SummaryWindow, source_revision


def dependent_revision(conn: Connection, kind: str, entry: int) -> str | None:
    """Bind a preview to all affected paragraphs, edits and independent source groups."""
    if kind not in ("summary", "summary_delta"):
        return None
    deltas = (
        """SELECT delta_id FROM memory_summary_facts WHERE id=?1
        UNION SELECT delta_id FROM memory_fact_dependencies WHERE fact_id=?1"""
        if kind == "summary"
        else "SELECT ?1"
    )
    rows = conn.execute(
        f"""
        WITH affected(delta_id) AS ({deltas}), members(delta_id,fact_id) AS (
            SELECT delta_id,id FROM memory_summary_facts JOIN affected USING(delta_id)
            UNION SELECT delta_id,fact_id FROM memory_fact_dependencies
            JOIN affected USING(delta_id)
        )
        SELECT d.id,d.summary,d.relations,d.entities,de.edited_content,coalesce(de.revision,0),
          coalesce(de.is_removed,0),coalesce(de.is_enabled,1),f.id,f.superseded_by,fe.edited_content,
          coalesce(fe.is_removed,0),coalesce(fe.is_enabled,1),coalesce(fe.revision,0),
          s.observation,dep.unit,dep.revision
        FROM members m JOIN memory_summary_deltas d ON d.id=m.delta_id
        JOIN memory_summary_facts f ON f.id=m.fact_id
        LEFT JOIN memory_fact_supports s ON s.fact_id=f.id
        LEFT JOIN memory_fact_dependencies dep ON dep.delta_id=d.id AND dep.fact_id=f.id
        LEFT JOIN memory_edits de ON de.kind='summary_delta' AND de.entry_id=d.id
        LEFT JOIN memory_edits fe ON fe.kind='summary' AND fe.entry_id=f.id
        ORDER BY d.id,f.id,s.observation,dep.unit""",
        (entry,),
    )
    digest = sha256()
    for row in rows:
        digest.update(json.dumps(tuple(row), ensure_ascii=False).encode())
    return digest.hexdigest()


def visible_links(
    conn: Connection, row: Row, allows: ScopeCheck
) -> tuple[tuple[int, ...], int | None]:
    """Authorize each end before exposing even a storage ID."""

    def visible(identifier: int) -> bool:
        target = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (identifier,)).fetchone()
        return bool(
            target
            and not target["is_removed"]
            and not target["is_bundle_removed"]
            and any(allows(group.scope) for group in observations(conn, target))
        )

    possible = tuple(
        identifier
        for (identifier,) in conn.execute(
            "SELECT possible_id FROM memory_fact_candidates WHERE fact_id=? ORDER BY possible_id",
            (row["id"],),
        )
        if visible(identifier)
    )
    successor = row["superseded_by"]
    return possible, successor if successor and successor != row["id"] and visible(
        successor
    ) else None


def update_disputes(
    conn: Connection, window: SummaryWindow, person_for_claim: PersonForClaim | None
) -> None:
    """Retain source pointers only. Editing a statement or author invalidates its objection."""
    if not window.work:
        return
    key = window.work.key
    conn.execute("DELETE FROM memory_fact_disputes WHERE work_key=?", (key,))
    originals = {item.sequence: item for item in window.messages}
    prior = {old.identifier: old for old in window.previous_facts}
    for error in window.pending:
        if error.reason != "conflict" or error.sequence is None:
            continue
        source = originals.get(error.sequence)
        if source is None or not source.is_human:
            continue
        for identifier in error.disputed:
            old = prior.get(identifier)
            if not old or (old.sender_id and old.sender_id != source.sender_id):
                continue
            row = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (identifier,)).fetchone()
            if not row or row["edited_content"] is not None or row["superseded_by"] is not None:
                continue
            if row["valid_from"] and (
                not source.observed_at
                or source.observed_at < datetime.fromisoformat(row["valid_from"])
            ):
                continue
            person = (
                person_for_claim(conn, window.scope, source.sender_id) if person_for_claim else None
            )
            conn.execute(
                """INSERT OR IGNORE INTO memory_fact_disputes
                (work_key,fact_id,sequence,message_id,revision,sender_id,person_id,observed_at,fact_revision)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    identifier,
                    source.sequence,
                    source.message_id,
                    source_revision(source),
                    source.sender_id,
                    person,
                    source.observed_at.isoformat() if source.observed_at else None,
                    fact_revision(row),
                ),
            )
