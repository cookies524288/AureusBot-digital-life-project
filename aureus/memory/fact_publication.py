"""Plan exact reuse and publish only after checking all source and ownership constraints.

Adapted from A_Memorix 2.0.0 FactDeduplicator.commit (AGPL-3.0,
src/A_memorix/core/utils/fact_deduplication.py). The existing SQLite writer
settles observations, edits, correction audit and the receipt in one transaction.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from sqlite3 import Connection, Row

from aureus.memory.correction import record_correction
from aureus.memory.fact_decision import FactDecision
from aureus.memory.fact_deduplication import Claim, can_reuse
from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    EvidenceCheck,
    Observation,
    PersonForClaim,
    ScopeCheck,
    candidate_facts,
    legacy_observation,
    normalized_fact,
    observation,
    subject_of,
    valid_groups,
)
from aureus.memory.fact_versions import bind_initial_person, later_revision, record_version
from aureus.memory.image_link_changes import supersede_assertions
from aureus.memory.summary_exclusions import excluded_facts, paragraph_text
from aureus.memory.summary_protocol import (
    SummaryDelta,
    SummaryFact,
    SummaryWindow,
    claim_subject,
    source_revision,
)
from aureus.memory.token_index import refresh_tokens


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

    new: dict[str, Observation] = field(default_factory=dict)
    additions: list[tuple[int | str, Observation]] = field(default_factory=list)
    targets: dict[str, int | str] = field(default_factory=dict)
    late: dict[str, int] = field(default_factory=dict)
    bindings: dict[str, Observation] = field(default_factory=dict)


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


def _current_decisions(
    conn: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    check: EvidenceCheck,
    allows: ScopeCheck,
    person_for_claim: PersonForClaim | None,
) -> bool:
    if not window.decisions:
        return True
    if [d.local_id for d in window.decisions] != [f.fact_id for f in delta.facts]:
        return False
    prior: dict[str, Claim] = {}
    for fact, decision in zip(delta.facts, window.decisions, strict=True):
        claim = Claim.proposed(fact, delta, window)
        if (decision.target is not None) != (decision.action == "reuse") or (
            bool(decision.possible) != (decision.action == "possible_duplicate")
        ):
            return False
        candidates = (decision.target,) if decision.target is not None else decision.possible
        for key in candidates:
            if isinstance(key, int):
                row = next(
                    candidate_facts(
                        conn,
                        window.scope,
                        fact.claim_owner,
                        check,
                        allows,
                        person_for_claim,
                        fact_ids=(key,),
                    ),
                    None,
                )
                candidate = Claim.verified(row, fact.claim_owner) if row else None
            else:
                candidate = prior.get(key)
            if not candidate or not can_reuse(claim, candidate):
                return False
            if decision.action == "reuse" and decision.revision != candidate.revision:
                return False
        prior[fact.fact_id] = claim
    return True


def _usable(row: Row) -> bool:
    return bool(
        row["is_enabled"]
        and not row["is_removed"]
        and not row["is_bundle_removed"]
        and row["edited_content"] is None
        and row["superseded_by"] is None
    )


def plan_exact(
    conn: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    timestamp: datetime,
    person_for_claim: PersonForClaim | None,
    check: EvidenceCheck,
    allows: ScopeCheck,
) -> ExactPlan | None:
    """Resolve decisions to effective claims. Nothing has been written at this point."""
    if not _current_decisions(conn, window, delta, check, allows, person_for_claim):
        return None
    excluded = excluded_facts(conn, window, delta)
    plan = ExactPlan()
    decisions = {item.local_id: item for item in window.decisions}
    targets: dict[str, int | str | None] = {}
    seen: dict[str, str] = {}
    for fact in delta.facts:
        local = fact.fact_id
        if local in excluded:
            continue
        group = observation(conn, window, delta, fact, person_for_claim, timestamp)
        if prior := seen.get(group.key):
            if prior in plan.targets:
                plan.targets[local] = plan.targets[prior]
            continue
        seen[group.key] = local
        if row := conn.execute(
            RESOURCE_ROWS
            + """ WHERE fact.id=(
             SELECT fact_id FROM memory_fact_supports WHERE observation=?)""",
            (group.key,),
        ).fetchone():
            if _usable(row) and next(valid_groups(conn, row, check, allows), None):
                plan.targets[local] = row["id"]
            continue
        if group.assertion.person_id is not None:
            initial = observation(conn, window, delta, fact, None, timestamp)
            if row := conn.execute(
                RESOURCE_ROWS
                + """ WHERE fact.id=(
                SELECT fact_id FROM memory_fact_supports WHERE observation=? AND person_id IS NULL)
                """,
                (initial.key,),
            ).fetchone():
                if _usable(row) and next(valid_groups(conn, row, check, allows), None):
                    plan.targets[local] = targets[group.meaning] = row["id"]
                    plan.bindings[initial.key] = group
                continue
        if fact.replaces is not None:
            older = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (fact.replaces,)).fetchone()
            if not older or not _usable(older):
                return None
        if later := later_revision(conn, group, fact, delta, check, allows):
            plan.new[local] = group
            plan.late[local] = later
            continue
        if group.meaning in targets:
            if (existing := targets[group.meaning]) is not None:
                plan.additions.append((existing, group))
                plan.targets[local] = existing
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
            if not _usable(row):
                targets[group.meaning] = None
                continue
            plan.targets[local] = targets[group.meaning] = row["id"]
            if is_legacy:
                legacy = legacy_observation(row, group.meaning)
                if legacy.assertion.locations[:1] == group.assertion.locations[:1]:
                    continue
                plan.additions.append((row["id"], legacy))
            plan.additions.append((row["id"], group))
            continue
        vote = decisions.get(local)
        if vote and vote.target is not None:
            actual = plan.targets.get(vote.target) if isinstance(vote.target, str) else vote.target
            if actual is None:
                return None
            if isinstance(actual, int):
                target = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (actual,)).fetchone()
                if not conn.execute(
                    "SELECT 1 FROM memory_fact_supports WHERE fact_id=?", (actual,)
                ).fetchone():
                    plan.additions.append((actual, legacy_observation(target)))
            plan.additions.append((actual, group))
            plan.targets[local] = targets[group.meaning] = actual
        else:
            plan.new[local] = group
            plan.targets[local] = targets[group.meaning] = local
    return plan


def resolved_targets(plan: ExactPlan, identifiers: tuple[int, ...]) -> dict[str, int]:
    """A held, removed or historical assertion cannot support current derived content."""
    published = dict(zip(plan.new, identifiers, strict=True))
    return {
        local: published[key] if isinstance(key, str) else key
        for local, key in plan.targets.items()
    }


def record_possible(
    conn: Connection, decisions: tuple[FactDecision, ...], targets: dict[str, int]
) -> None:
    """An ambiguous comparison is advisory only, never a supersession."""
    for vote in decisions:
        if vote.local_id in targets:
            for key in vote.possible:
                other = targets.get(key) if isinstance(key, str) else key
                if other is not None and other != targets[vote.local_id]:
                    conn.execute(
                        "INSERT OR IGNORE INTO memory_fact_candidates VALUES(?,?)",
                        (targets[vote.local_id], other),
                    )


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
    for original, group in plan.bindings.items():
        bind_initial_person(connection, original, group)
    for target, group in plan.additions:
        if isinstance(target, int):
            group.attach(connection, target)
    if not delta.facts:
        return ()
    fast = bool(window.targets) or window.protocol >= 2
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
    refresh_tokens(connection, "summary_delta", delta_id)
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
        later = plan.late.get(fact.fact_id)
        record_version(connection, identifier, group, fact, claim_subject(fact, delta), later)
        refresh_tokens(connection, "summary", identifier)
        if later is not None:
            continue
        person = group.assertion.person_id
        if fact.replaces is not None:
            connection.execute(
                "UPDATE memory_summary_facts SET superseded_by=? WHERE id=?",
                (identifier, fact.replaces),
            )
            refresh_tokens(connection, "summary", fact.replaces)
            supersede_assertions(connection, fact.replaces)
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
