"""Effective source order and unresolved corrections for verified claims (D516)."""

import json
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection, Row

from aureus.memory.episode_changes import affected_events
from aureus.memory.fact_dependencies import PendingFact
from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    EvidenceCheck,
    Observation,
    PersonForClaim,
    ScopeCheck,
    fact_revision,
    normalized_fact,
    observations,
    previous_fact,
    valid_groups,
)
from aureus.memory.image_link_changes import rekey_support
from aureus.memory.summary_protocol import (
    SummaryDelta,
    SummaryFact,
    SummaryWindow,
    claim_subject,
    resolve_corrections,
    source_revision,
    validate_delta,
)


def correction_history(
    conn: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    changes: dict[str, tuple[str, ...]],
    check: EvidenceCheck,
    allows: ScopeCheck,
    person_for_claim: PersonForClaim | None,
) -> SummaryWindow:
    """Search authorized history only for the exact property a human changed."""
    prior = {old.identifier: old for old in window.previous_facts}
    slots = {(fact.claim_owner, fact.predicate) for fact in delta.facts if fact.fact_id in changes}
    for sender, predicate in slots:
        owner = (
            person_for_claim(conn, window.scope, sender) if sender and person_for_claim else None
        )
        rows = conn.execute(
            RESOURCE_ROWS
            + """
            WHERE fact.predicate=? AND fact.superseded_by IS NULL AND
            ((delta.route=? AND delta.visibility=? AND fact.sender_id=?) OR
                fact.id IN (SELECT fact_id FROM memory_fact_supports
                  WHERE (route=? AND visibility=? AND sender_id=?) OR person_id=?))
            AND coalesce(edit.is_enabled,1) AND NOT coalesce(edit.is_removed,0)
            AND NOT coalesce(edit.is_bundle_removed,0)""",
            (predicate, *window.scope, sender, *window.scope, sender, owner),
        )
        for row in rows:
            if row["id"] in prior:
                continue
            for group in valid_groups(conn, row, check, allows, include_disputed=True):
                actor = group.assertion.sender_id
                if not (group.scope == window.scope and actor == sender) and not (
                    owner is not None
                    and actor
                    and person_for_claim
                    and person_for_claim(conn, group.scope, actor) == owner
                ):
                    continue
                prior[row["id"]] = replace(previous_fact(row, group), sender_id=sender)
                break
    return replace(window, previous_facts=tuple(prior.values()))


def hold_ambiguous(
    window: SummaryWindow, delta: SummaryDelta, changes: dict[str, tuple[str, ...]]
) -> tuple[SummaryWindow, SummaryDelta] | None:
    """A collision beyond the reference limit cannot cancel unrelated V2 facts."""
    if window.protocol < 2 or window.work is None:
        return None
    failures: dict[str, PendingFact] = {}
    for fact in delta.facts:
        if fact.fact_id not in changes:
            continue
        subject = claim_subject(fact, delta)
        old = tuple(
            o.identifier
            for o in window.previous_facts
            if (o.sender_id, o.subject, o.predicate) == (fact.claim_owner, subject, fact.predicate)
        )
        sample = SummaryDelta(
            facts=[fact], entities=[subject] if subject else [], relations=[], summary=fact.text
        )
        try:
            validate_delta(resolve_corrections(sample, window, changes), window)
        except ValueError:
            source = next(m for m in window.messages if m.message_id == fact.source.message_id)
            failures[fact.fact_id] = PendingFact(
                fact.fact_id, "conflict", "facts", False, old, source.sequence
            )
    if not failures:
        return None
    available = [fact for fact in delta.facts if fact.fact_id not in failures]
    units = tuple(u for u in window.units if not any(label in failures for label in u.supports))
    repaired = replace(
        window,
        pending=window.pending + tuple(failures.values()),
        units=units,
        decisions=tuple(d for d in window.decisions if d.local_id not in failures),
    )
    partial = SummaryDelta(
        facts=available,
        entities=[name for name in delta.entities if any(name in f.text for f in available)],
        relations=[
            r for r in delta.relations if not any(label in failures for label in r.supports)
        ],
        summary=" ".join(u.text for u in units) or (available[0].text if available else ""),
    )
    return repaired, resolve_corrections(partial, repaired, changes)


def _owner(group: Observation, subject: str) -> str:
    person = group.assertion.person_id
    owner = (
        ("person", person)
        if person is not None
        else (group.scope, group.assertion.sender_id, subject)
    )
    return json.dumps((owner, group.time), ensure_ascii=False, separators=(",", ":"))


def bind_initial_person(conn: Connection, original: str, group: Observation) -> None:
    """A receipt can be the first verified account binding for an already observed original."""
    identifier = conn.execute(
        """UPDATE memory_fact_supports SET observation=?,meaning=?,person_id=?
           WHERE observation=? AND person_id IS NULL RETURNING fact_id""",
        (group.key, group.meaning, group.assertion.person_id, original),
    ).fetchone()[0]
    rekey_support(conn, identifier, original, group.key)
    conn.execute(
        "UPDATE memory_fact_versions SET owner_key=? WHERE fact_id=?",
        (_owner(group, ""), identifier),
    )


def _precedes(group: Observation, other: Observation) -> bool:
    if group.observed_at is not None and other.observed_at is not None:
        if group.observed_at != other.observed_at:
            return group.observed_at < other.observed_at
    elif group.origin == "historical":
        return True
    if group.family != other.family:
        return True
    return group.assertion.locations[0][0] <= other.assertion.locations[0][0]


def later_revision(
    conn: Connection,
    group: Observation,
    fact: SummaryFact,
    delta: SummaryDelta,
    check: EvidenceCheck,
    allows: ScopeCheck,
) -> int | None:
    """Find a later effective change. Simultaneous compatible statements can coexist."""
    if fact.replaces is not None:
        rows = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (fact.replaces,))
    else:
        rows = conn.execute(
            RESOURCE_ROWS
            + """
            WHERE fact.id IN (SELECT fact_id FROM memory_fact_versions
              WHERE owner_key=? AND predicate=? AND assertion='correction')
              AND fact.superseded_by IS NULL AND fact.value<>?
            ORDER BY version.valid_from, fact.id""",
            (
                _owner(group, claim_subject(fact, delta)),
                normalized_fact(fact.predicate),
                fact.value,
            ),
        )
    for row in rows:
        for other in valid_groups(conn, row, check, allows, include_disputed=True):
            if _precedes(group, other):
                return row["id"]
    return None


def record_version(
    conn: Connection,
    identifier: int,
    group: Observation,
    fact: SummaryFact,
    subject: str,
    later: int | None,
) -> None:
    """Close an interval at the source time, never at extraction or backfill time."""
    stamp = group.observed_at.isoformat() if group.observed_at else None
    assertion = "correction" if fact.replaces is not None else "statement"
    conn.execute(
        """INSERT INTO memory_fact_versions
        (fact_id,owner_key,subject,predicate,assertion,observed_at,valid_from,valid_to)
        VALUES(?,?,?,?,?,?,?,(SELECT valid_from FROM memory_fact_versions WHERE fact_id=?))""",
        (
            identifier,
            _owner(group, subject),
            subject,
            normalized_fact(fact.predicate),
            assertion,
            stamp,
            stamp,
            later,
        ),
    )
    if later is not None:
        conn.execute(
            "UPDATE memory_summary_facts SET superseded_by=? WHERE id=?", (later, identifier)
        )
    elif fact.replaces is not None:
        conn.execute(
            "UPDATE memory_fact_versions SET valid_to=? WHERE fact_id=?", (stamp, fact.replaces)
        )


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
    for episode in affected_events(conn, kind, entry):
        digest.update(json.dumps(tuple(episode), ensure_ascii=False).encode())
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
