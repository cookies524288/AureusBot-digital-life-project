"""Promote confirmed historical windows atomically and invalidate interrupted work."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from sqlite3 import Connection

from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import HistoryAction, HistoryJob, HistorySelection
from aureus.memory.history_plans import ReviewedPlan
from aureus.memory.summary_work import StaleWorkError, _digest, get_work, invalidate_checkpoint


def read_job(conn: Connection, key: str, allows: ScopeCheck, *, full: bool = False) -> HistoryJob:
    """A narrowed grant preserves controls while hiding all counts for lost scopes."""
    row = conn.execute("SELECT * FROM memory_history_jobs WHERE job_key=?", (key,)).fetchone()
    if not row or row["state"] == "preparing":
        raise KeyError(key)
    totals: dict[str, int] = {}
    windows = 0
    permitted = set()
    for route, visibility, state, count, size in conn.execute(
        """SELECT route,visibility,state,sum(source_count),count(*) FROM memory_history_windows
            WHERE job_key=? GROUP BY route,visibility,state""",
        (key,),
    ):
        scope = route, visibility
        if not allows(scope):
            continue
        permitted.add(scope)
        totals[state] = totals.get(state, 0) + count
        windows += size
    complete = windows == row["windows"]
    if not permitted or (full and not complete) or not all(allows(scope) for scope in permitted):
        raise KeyError(key)
    # The preview can exclude entire conversations that have no confirmed
    # window to authorize here. Job counts describe confirmed sources only.
    return HistoryJob(
        key,
        row["revision"],
        row["mode"],
        row["state"],
        totals.get("committed", 0),
        totals.get("pending", 0),
        totals.get("invalidated", 0) + totals.get("cancelled", 0),
        windows,
        datetime.fromtimestamp(row["created_at"], UTC),
        datetime.fromtimestamp(row["updated_at"], UTC),
    )


def jobs(conn: Connection, allows: ScopeCheck, limit: int) -> Iterator[HistoryJob]:
    """Include every controllable job even when the recent history is full."""
    closed = 0
    for key, state in conn.execute("""SELECT job_key,state FROM memory_history_jobs
        WHERE state<>'preparing' ORDER BY state IN ('running','paused') DESC,
        updated_at DESC,job_key"""):
        terminal = state not in ("running", "paused")
        if terminal and closed >= limit:
            return
        try:
            job = read_job(conn, key, allows)
        except KeyError:
            continue
        if terminal:
            closed += 1
        yield job


def begin_job(conn: Connection, key: str, plan: ReviewedPlan, now: datetime) -> None:
    """Only one confirmation can prepare pages on this store. It is not runnable."""
    preview = plan.preview
    if conn.execute(
        """SELECT 1 FROM memory_history_jobs
        WHERE reference=? OR state='preparing'""",
        (preview.reference,),
    ).fetchone():
        raise StaleWorkError("Confirmation already in progress")
    conn.execute(
        """INSERT INTO memory_history_jobs
        (job_key,reference,mode,person_id,state,eligible,excluded,windows,created_at,updated_at)
        VALUES(?,?,?,?,'preparing',?,?,?,?,?)""",
        (
            key,
            preview.reference,
            preview.mode,
            plan.request.person_id,
            preview.eligible,
            preview.excluded,
            preview.windows,
            now.timestamp(),
            now.timestamp(),
        ),
    )


def stage_page(conn: Connection, key: str, page: HistorySelection, offset: int) -> None:
    """Reserve no model work until the complete selection fingerprint has matched."""
    for position, item in enumerate(page.windows, offset):
        identity = _digest(("history", item.partition.parameters, item.refs))
        row = conn.execute(
            """SELECT work_key FROM memory_summary_work
            WHERE work_key=? AND state='invalidated'""",
            (identity,),
        ).fetchone()
        conn.execute(
            """INSERT INTO memory_history_windows
            (job_key,position,family,route,visibility,start_seq,end_seq,
            through_seq,refs,earlier,source_count,work_key)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                position,
                item.partition.family,
                *item.partition.scope,
                item.start,
                item.until,
                item.through or item.until,
                json.dumps(item.refs),
                json.dumps(item.earlier),
                len(item.refs),
                row[0] if row else None,
            ),
        )


def abandon(conn: Connection, key: str) -> None:
    """A staging failure cannot leave a resumable job or occupy future selection space."""
    conn.execute(
        """DELETE FROM memory_history_windows WHERE job_key=? AND EXISTS(
        SELECT 1 FROM memory_history_jobs WHERE job_key=?1 AND state='preparing')""",
        (key,),
    )
    conn.execute("DELETE FROM memory_history_jobs WHERE job_key=? AND state='preparing'", (key,))


def activate(conn: Connection, key: str, allows: ScopeCheck, now: datetime) -> HistoryJob:
    """The admission point is the single transition out of the hidden preparing state."""
    stamp = now.timestamp()
    updated = conn.execute(
        """UPDATE memory_history_jobs SET state='running',updated_at=?
        WHERE job_key=? AND state='preparing' AND windows=(
            SELECT count(*) FROM memory_history_windows WHERE job_key=?2)""",
        (stamp, key),
    )
    if not updated.rowcount:
        raise StaleWorkError("Incomplete historical selection")
    conn.execute(
        """UPDATE memory_summary_work SET stage='pending',revision=revision+1,
        start_seq=(SELECT start_seq FROM memory_history_windows WHERE job_key=?1
            AND work_key=memory_summary_work.work_key),
        pending_count=1,reason='reselected',updated_at=?2,next_check=?2,
        state=CASE WHEN stage_attempts>=attempt_limit THEN 'paused' ELSE 'pending' END
        WHERE state='invalidated' AND work_key IN (
            SELECT work_key FROM memory_history_windows WHERE job_key=?1)""",
        (key, stamp),
    )
    return read_job(conn, key, allows, full=True)


def _suspend(conn: Connection, key: str, now: datetime, *, cancel: bool) -> None:
    for (work_key,) in conn.execute(
        """SELECT work_key FROM memory_history_windows
        WHERE job_key=? AND state='pending' AND work_key IS NOT NULL""",
        (key,),
    ):
        if cancel:
            invalidate_checkpoint(conn, get_work(conn, work_key), now, "cancelled")
            conn.execute(
                """UPDATE memory_summary_work SET state='invalidated',
                pending_count=0,next_check=NULL WHERE work_key=?""",
                (work_key,),
            )
        else:
            conn.execute(
                """UPDATE memory_summary_work SET revision=revision+1,
                updated_at=?,reason=CASE WHEN reason='dispatched'
                THEN 'interrupted' ELSE reason END WHERE work_key=?""",
                (now.timestamp(), work_key),
            )
    if cancel:
        conn.execute(
            """UPDATE memory_history_windows SET state='cancelled',
            work_key=NULL,refs='[]',earlier='[]' WHERE job_key=? AND state='pending'""",
            (key,),
        )


def control(
    conn: Connection,
    key: str,
    revision: int,
    action: HistoryAction,
    allows: ScopeCheck,
    now: datetime,
) -> HistoryJob:
    """Compare the displayed revision, including pause and restart transitions."""
    current = read_job(conn, key, allows)
    if (
        current.revision != revision
        or current.state not in ("running", "paused")
        or action not in ("pause", "resume", "cancel")
        or (action == "pause" and current.state != "running")
        or (action == "resume" and current.state != "paused")
    ):
        raise StaleWorkError("History job changed")
    state = {"pause": "paused", "resume": "running", "cancel": "cancelled"}[action]
    if action != "resume":
        _suspend(conn, key, now, cancel=action == "cancel")
    conn.execute(
        """UPDATE memory_history_jobs SET state=?,revision=revision+1,
        updated_at=? WHERE job_key=?""",
        (state, now.timestamp(), key),
    )
    return read_job(conn, key, allows)


def recover_interrupted(conn: Connection, now: datetime) -> None:
    """Only the Core startup owner performs recovery. Other readers never pause jobs."""
    conn.execute("""DELETE FROM memory_history_windows WHERE job_key IN
        (SELECT job_key FROM memory_history_jobs WHERE state='preparing')""")
    conn.execute("DELETE FROM memory_history_jobs WHERE state='preparing'")
    for (key,) in conn.execute("""SELECT job_key FROM memory_history_jobs
        WHERE state='running'""").fetchall():
        _suspend(conn, key, now, cancel=False)
    conn.execute(
        """UPDATE memory_history_jobs SET state='paused',revision=revision+1,
        updated_at=? WHERE state='running'""",
        (now.timestamp(),),
    )
