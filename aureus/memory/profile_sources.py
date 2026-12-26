"""Select supported personal facts and authoritative application times for profile refresh."""

import json
from collections.abc import Sequence
from datetime import datetime
from sqlite3 import Connection

from aureus.memory.fact_supports import RESOURCE_ROWS as _RESOURCE_ROWS
from aureus.memory.fact_supports import (
    EvidenceCheck,
    PersonForClaim,
    ScopeCheck,
    observations,
    valid_groups,
)
from aureus.memory.fact_supports import (
    scope_of as _scope,
)

_REFERENCE_LIMIT = 16


def profile_refresh_facts(
    connection: Connection,
    person_id: int,
    allows: ScopeCheck,
    evidence: EvidenceCheck,
    person_for_claim: PersonForClaim,
    fact_ids: tuple[int, ...] | None = None,
    *,
    historical: bool = False,
    accounts: Sequence[str] | None = None,
    now: datetime | None = None,
) -> tuple[tuple[int, str], ...]:
    """读取同一人物当前仍获准、有效且有证据的派生事实。"""
    where = """ WHERE fact.sender_id <> ''
        AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
        AND NOT coalesce(edit.is_bundle_removed, 0)"""
    if historical and fact_ids is not None:
        where += " AND (fact.superseded_by IS NULL OR fact.superseded_by <> fact.id)"
    else:
        where += " AND fact.superseded_by IS NULL"
    arguments: tuple[int | str, ...] = ()
    if fact_ids is not None:
        if not fact_ids:
            return ()
        where += " AND fact.id IN (" + ",".join("?" for _ in fact_ids) + ")"
        arguments = fact_ids
    elif accounts is not None:
        if not accounts:
            return ()
        # Filter in SQLite before translating the matching account on its actual platform.
        where += """ AND (fact.sender_id IN (SELECT value FROM json_each(?))
                      OR fact.id IN (SELECT fact_id FROM memory_fact_supports
                           WHERE sender_id IN (SELECT value FROM json_each(?))))"""
        arguments = (json.dumps(accounts), json.dumps(accounts))
    rows = connection.execute(_RESOURCE_ROWS + where + " ORDER BY fact.id DESC", arguments)
    facts = []
    for row in rows:
        for group in valid_groups(connection, row, evidence, allows, when=now):
            if person_for_claim(connection, group.scope, group.assertion.sender_id) != person_id:
                continue
            text = row["edited_content"] or row["text"]
            # Missing source dates can carry an internal revision suffix, never model input.
            qualifier = group.time.split("@", 1)[0]
            if qualifier and qualifier not in text:
                text = f"{text}（时间限定：{qualifier}）"
            facts.append((row["id"], text))
            break
        if len(facts) == _REFERENCE_LIMIT:
            break
    return tuple(facts)


def profile_source_withdrawn(
    connection: Connection,
    fact_ids: tuple[int, ...],
    allows: ScopeCheck,
    check: EvidenceCheck,
    person_id: int,
    resolve: PersonForClaim,
    now: datetime | None = None,
) -> bool:
    """Distinguish unavailable originals from temporary route restrictions and manual edits."""
    rows = connection.execute(
        _RESOURCE_ROWS + " WHERE fact.id IN (SELECT value FROM json_each(?))"
        " AND fact.superseded_by IS NULL",
        (json.dumps(fact_ids),),
    )
    for row in rows:
        if (
            row["is_enabled"]
            and not row["is_removed"]
            and not row["is_bundle_removed"]
            and not any(
                resolve(connection, group.scope, group.assertion.sender_id) == person_id
                for group in valid_groups(connection, row, check, allows, when=now)
            )
            and all(allows(group.scope) for group in observations(connection, row))
        ):
            return True
    return False


def profile_backfill_page(
    connection: Connection,
    before: int | None,
    limit: int,
    allows: ScopeCheck,
    person_for_claim: PersonForClaim,
) -> tuple[int, dict[int, list[int]]]:
    """Page legacy facts by primary key, including skipped rows in the scan limit."""
    rows = connection.execute(
        """SELECT fact.id, fact.sender_id, fact.superseded_by, delta.route, delta.visibility
           FROM memory_summary_facts fact JOIN memory_summary_deltas delta ON delta.id=fact.delta_id
           WHERE fact.id < ? ORDER BY fact.id DESC LIMIT ?""",
        (before if before is not None else 2**63 - 1, limit),
    ).fetchall()
    candidates: dict[int, list[int]] = {}
    for row in rows:
        if row["sender_id"] and row["superseded_by"] is None and allows(scope := _scope(row)):
            owner = person_for_claim(connection, scope, row["sender_id"])
            if owner is not None:
                candidates.setdefault(owner, []).append(row["id"])
    return (rows[-1]["id"] if len(rows) == limit else 0), candidates
