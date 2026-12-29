"""Read-only production totals over the operator's current sources and grants."""

import json
from dataclasses import dataclass
from sqlite3 import Connection

from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.index import MemoryIndex
from aureus.memory.summary_store import (
    SummaryVisibilityChangedError,
    authorized_summary_scopes,
    summary_catalog,
)


@dataclass(frozen=True)
class StageCounts:
    """Sources, windows and facts are distinct units and never form a conversion rate."""

    eligible: int | None
    reserved: int
    accepted: int
    rejected: int
    held: int
    disabled: int | None
    recallable: int | None


def _fact_counts(
    conn: Connection, index: MemoryIndex, allows: ScopeCheck
) -> tuple[int | None, int | None]:
    if not (access := index._summary_access(allows)):
        return None, None
    visible, check = access
    scopes = authorized_summary_scopes(conn, visible)
    historical: set[int] = set()
    catalog = summary_catalog(conn, scopes, check, now=index._clock.now(), historical=historical)
    current = [(key, key not in historical and status == "active") for key, status in catalog]
    disabled, recallable = conn.execute(
        """SELECT count(*) FILTER (WHERE NOT edit.is_enabled),
                  count(*) FILTER (WHERE (row.value->>1) AND coalesce(edit.is_enabled,1))
             FROM json_each(?) row
             LEFT JOIN memory_edits edit ON edit.kind='summary' AND edit.entry_id=(row.value->>0)
            WHERE NOT coalesce(edit.is_removed,0) AND NOT coalesce(edit.is_bundle_removed,0)""",
        (json.dumps(current),),
    ).fetchone()
    if scopes != authorized_summary_scopes(conn, visible):
        raise SummaryVisibilityChangedError()
    return disabled, recallable


def stage_counts(index: MemoryIndex, allows: ScopeCheck) -> StageCounts:
    """Include accepted parts of unresolved windows once, even after compaction."""
    with index.read_connection() as conn:
        conn.execute("BEGIN")
        eligible = index.eligible_count(conn, allows) if index.eligible_count else None
        rows = conn.execute(
            """SELECT route,visibility FROM memory_summary_work
               UNION SELECT route,visibility FROM memory_summary_progress
               UNION SELECT route,visibility FROM memory_person_receipts
               UNION SELECT route,visibility FROM memory_history_windows"""
        )
        scopes = [(row[0], row[1]) for row in rows if allows((row[0], row[1]))]
        counts = conn.execute(
            """WITH visible(route,visibility) AS (
                   SELECT value->>0,value->>1 FROM json_each(?)
               ), open_work AS (
                   SELECT * FROM memory_summary_work JOIN visible USING(route,visibility)
                   WHERE state IN ('pending','paused')
               )
               SELECT count(*) + (
                   SELECT count(*) FROM memory_history_windows w
                   JOIN visible USING(route,visibility) JOIN memory_history_jobs j USING(job_key)
                   WHERE w.state='pending' AND j.state IN ('running','paused')
                     AND w.work_key IS NULL
               ), coalesce(sum(accepted_count),0)
                    + (SELECT coalesce(sum(accepted),0) FROM memory_summary_progress
                       JOIN visible USING(route,visibility))
                    + (SELECT coalesce(sum(accepted_count),0) FROM memory_person_receipts
                       JOIN visible USING(route,visibility) WHERE completed_at IS NOT NULL),
               count(*) FILTER (WHERE reason NOT IN ('','reviewed','dispatched')),
               count(*) FILTER (WHERE state='paused' OR accepted_count>0)
               FROM open_work""",
            (json.dumps(scopes),),
        ).fetchone()
        disabled, recallable = _fact_counts(conn, index, allows)
        if not all(allows(scope) for scope in scopes):
            raise SummaryVisibilityChangedError()
        reserved, accepted, rejected, held = counts
        return StageCounts(eligible, reserved, accepted, rejected, held, disabled, recallable)
