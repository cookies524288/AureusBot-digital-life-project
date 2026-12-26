"""Plan exact reuse and publish only after checking all source and ownership constraints.

Adapted from A_Memorix 2.0.0 FactDeduplicator.commit (AGPL-3.0,
src/A_memorix/core/utils/fact_deduplication.py). The existing SQLite writer
settles observations, edits, correction audit and the receipt in one transaction.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection, Row

from aureus.memory.correction import record_correction
from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    Observation,
    PersonForClaim,
    legacy_observation,
    normalized_fact,
    observation,
    subject_of,
)
from aureus.memory.summary_exclusions import excluded_facts, paragraph_text
from aureus.memory.summary_protocol import (
    SummaryDelta,
    SummaryFact,
    SummaryWindow,
    claim_subject,
    source_revision,
)


def current_targets(
    conn: Connection,
    window: SummaryWindow,
    person_for_claim: PersonForClaim | None,
) -> bool:
    """Bind even an empty person result to its originally verified recipient."""
    if not window.work or window.work.purpose != "person":
        return not window.targets
    if not window.targets or person_for_claim is None:
        return False
    receipts = conn.execute(
        """SELECT sequence,revision,person_id FROM memory_person_receipts
           WHERE work_key=? AND bound=1 AND completed_at IS NULL ORDER BY sequence""",
        (window.work.key,),
    ).fetchall()
    material = {item.sequence: item for item in window.messages}
    return tuple(r[0] for r in receipts) == window.targets and all(
        (target := material.get(sequence)) is not None
        and target.is_human
        and source_revision(target) == revision
        and person_for_claim(conn, window.scope, target.sender_id) == person
        for sequence, revision, person in receipts
    )


@dataclass(frozen=True)
class ExactPlan:
    """Hold all changes until correction and dependency checks have passed."""

    new: dict[str, Observation]
    additions: list[tuple[int | str, Observation]]


def _legacy_match(
    conn: Connection,
    group: Observation,
    fact: SummaryFact,
    delta: SummaryDelta,
) -> Row | None:
    if group.time:
        return None
    rows = conn.execute(
        RESOURCE_ROWS
        + """ WHERE delta.route=? AND delta.visibility=?
            AND fact.sender_id=? AND fact.predicate=? AND fact.value=?
            AND fact.superseded_by IS NULL
            AND NOT EXISTS(SELECT 1 FROM memory_fact_supports WHERE fact_id=fact.id)""",
        (*group.scope, fact.claim_owner, fact.predicate, fact.value),
    )
    return next(
        (
            row
            for row in rows
            if subject_of(row) == claim_subject(fact, delta)
            and normalized_fact(row["text"]) == normalized_fact(fact.text)
        ),
        None,
    )


def plan_exact(
    conn: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    timestamp: datetime,
    person_for_claim: PersonForClaim | None,
) -> ExactPlan:
    """A reprocessed assertion and a genuinely independent confirmation differ."""
    excluded = excluded_facts(conn, window, delta)
    plan = ExactPlan({}, [])
    seen: set[str] = set()
    targets: dict[str, int | str | None] = {}
    for fact in delta.facts:
        if fact.fact_id in excluded:
            continue
        group = observation(conn, window, delta, fact, person_for_claim, timestamp)
        if (
            group.key in seen
            or conn.execute(
                "SELECT 1 FROM memory_fact_supports WHERE observation=?", (group.key,)
            ).fetchone()
        ):
            continue
        seen.add(group.key)
        if group.meaning in targets:
            if (existing := targets[group.meaning]) is not None:
                plan.additions.append((existing, group))
            continue
        row = conn.execute(
            RESOURCE_ROWS
            + """ WHERE fact.id IN (
               SELECT fact_id FROM memory_fact_supports WHERE meaning=?)
               AND fact.superseded_by IS NULL ORDER BY fact.id LIMIT 1""",
            (group.meaning,),
        ).fetchone()
        is_legacy = row is None
        if is_legacy:
            row = _legacy_match(conn, group, fact, delta)
        if row is not None:
            if (
                not row["is_enabled"]
                or row["is_removed"]
                or row["is_bundle_removed"]
                or row["edited_content"] is not None
            ):
                targets[group.meaning] = None
                continue
            if is_legacy:
                legacy = legacy_observation(row, group.meaning)
                if legacy.assertion.locations[:1] == group.assertion.locations[:1]:
                    continue
                plan.additions.append((row["id"], legacy))
            targets[group.meaning] = row["id"]
            plan.additions.append((row["id"], group))
        else:
            plan.new[fact.fact_id] = group
            targets[group.meaning] = fact.fact_id
    return plan


def mark_profile_fact(connection: Connection, owner: int, timestamp: datetime) -> None:
    """D414 keeps one pending ordinary refresh per owner, outside correction audit IDs."""
    connection.execute(
        """INSERT INTO memory_stale_marks (target_kind,target_key,reason,operation_id,marked_at)
           VALUES ('profile',?,'new_personal_fact','personal_facts',?)
           ON CONFLICT(target_kind,target_key,operation_id) DO UPDATE SET
           marked_at=excluded.marked_at,resolved_at=NULL""",
        (str(owner), timestamp.isoformat()),
    )


def publish_exact(
    connection: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    plan: ExactPlan,
    timestamp: datetime,
    audit: bool,
) -> tuple[int, ...]:
    """Reuse a canonical fact without marking an unchanged profile dirty again."""
    for target, group in plan.additions:
        if isinstance(target, int):
            group.attach(connection, target)
    if not delta.facts:
        return ()
    fast = bool(window.targets)
    delta_id = connection.execute(
        """INSERT INTO memory_summary_deltas (route,visibility,summary,entities,relations,
           recorded_at) VALUES(?,?,?,?,?,?) RETURNING id""",
        (
            *window.scope,
            "" if fast else paragraph_text(connection, window, delta),
            "[]" if fast else json.dumps(delta.entities, ensure_ascii=False),
            "[]"
            if fast
            else json.dumps(
                [r.model_dump(exclude_defaults=True) for r in delta.relations], ensure_ascii=False
            ),
            timestamp.isoformat(),
        ),
    ).fetchone()["id"]
    identifiers = []
    published: dict[str, int] = {}
    changed_people: set[int] = set()
    for fact in delta.facts:
        group = plan.new[fact.fact_id]
        identifier = connection.execute(
            """INSERT INTO memory_summary_facts (id,delta_id,local_id,text,predicate,value,
               sender_id,evidence)
               VALUES (max(coalesce((SELECT max(id) FROM memory_summary_facts),0),
               coalesce((SELECT max(entry_id) FROM memory_exclusions WHERE kind='summary'),0))+1,
               ?,?,?,?,?,?,?) RETURNING id""",
            (
                delta_id,
                fact.fact_id,
                fact.text,
                fact.predicate,
                fact.value,
                fact.claim_owner,
                json.dumps(group.assertion.locations, ensure_ascii=False),
            ),
        ).fetchone()["id"]
        identifiers.append(identifier)
        published[fact.fact_id] = identifier
        group.attach(connection, identifier)
        person = group.assertion.person_id
        if fact.replaces is not None:
            connection.execute(
                "UPDATE memory_summary_facts SET superseded_by=? WHERE id=?",
                (identifier, fact.replaces),
            )
            if audit:
                record_correction(connection, fact.replaces, identifier, timestamp, person)
        elif audit and person is not None:
            changed_people.add(person)
    for target, group in plan.additions:
        if isinstance(target, str):
            group.attach(connection, published[target])
    if (
        changed_people
        and connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='people_profile_refresh_versions'"
        ).fetchone()
    ):
        for owner in changed_people:
            mark_profile_fact(connection, owner, timestamp)
    return tuple(identifiers)
