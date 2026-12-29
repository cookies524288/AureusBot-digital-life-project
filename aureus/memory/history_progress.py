"""Record completion in the same transaction as publication, never across a hole."""

import json
from datetime import datetime
from sqlite3 import Connection

_COMPACTION_LIMIT = 32


def finish_history_window(
    conn: Connection, key: str, position: int, now: datetime, *, committed: bool, sparse: str = "[]"
) -> None:
    """A job completes after all selected windows either resolved or lost eligibility."""
    conn.execute(
        """UPDATE memory_history_windows SET state=?,work_key=NULL,refs=?,earlier='[]'
        WHERE job_key=? AND position=? AND state='pending'""",
        ("committed" if committed else "invalidated", sparse, key, position),
    )
    conn.execute(
        """UPDATE memory_history_jobs SET updated_at=?,
        state=CASE WHEN EXISTS(SELECT 1 FROM memory_history_windows
            WHERE job_key=?2 AND state='pending') THEN 'running' ELSE 'completed' END
        WHERE job_key=?2 AND state='running'""",
        (now.timestamp(), key),
    )


def complete_history_work(
    conn: Connection, key: str, now: datetime, previous: int, scan: int
) -> int | None:
    """Return the resolved prefix for a confirmed job, or None for native legacy reservations."""
    row = conn.execute(
        """SELECT w.* FROM memory_history_windows w
        JOIN memory_history_jobs j USING(job_key)
        WHERE w.work_key=? AND w.state='pending' AND j.state='running'""",
        (key,),
    ).fetchone()
    if not row:
        return None
    # Job counters and selected bounds stay available. Only an out-of-order receipt
    # needs its source positions, and a settled receipt never needs source revisions.
    sparse = row["start_seq"] > previous
    positions = json.dumps([[ref[0]] for ref in json.loads(row["refs"])]) if sparse else "[]"
    finish_history_window(
        conn, row["job_key"], row["position"], now, committed=True, sparse=positions
    )
    if sparse:
        return previous
    prefix = max(previous, row["through_seq"])
    if prefix >= scan:
        return prefix
    # Non-overlapping windows are ordered by the preceding eligible source. Follow
    # a complete chain in one index walk instead of scanning every range per hop.
    following = conn.execute(
        """SELECT rowid,start_seq,through_seq FROM memory_history_windows
        WHERE family=? AND route=? AND visibility=? AND state='committed'
              AND start_seq>=? AND start_seq<? ORDER BY start_seq,end_seq""",
        (row["family"], row["route"], row["visibility"], prefix, scan),
    )
    compact = []
    for rowid, start, through in following:
        if start != prefix:
            break
        prefix = through
        if len(compact) < _COMPACTION_LIMIT - 1:
            compact.append((rowid,))
    following.close()
    conn.executemany("UPDATE memory_history_windows SET refs='[]' WHERE rowid=?", compact)
    return prefix
