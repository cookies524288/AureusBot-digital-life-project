"""Record completion in the same transaction as publication, never across a hole."""

from datetime import datetime
from sqlite3 import Connection


def finish_history_window(
    conn: Connection, key: str, position: int, now: datetime, *, committed: bool
) -> None:
    """A job completes after all selected windows either resolved or lost eligibility."""
    conn.execute(
        """UPDATE memory_history_windows SET state=?
        WHERE job_key=? AND position=? AND state='pending'""",
        ("committed" if committed else "invalidated", key, position),
    )
    conn.execute(
        """UPDATE memory_history_jobs SET updated_at=?,
        state=CASE WHEN EXISTS(SELECT 1 FROM memory_history_windows
            WHERE job_key=?2 AND state='pending') THEN 'running' ELSE 'completed' END
        WHERE job_key=?2 AND state='running'""",
        (now.timestamp(), key),
    )


def complete_history_work(conn: Connection, key: str, now: datetime, previous: int) -> int | None:
    """Return the resolved prefix for a confirmed job, or None for native legacy reservations."""
    row = conn.execute(
        """SELECT w.* FROM memory_history_windows w
        JOIN memory_history_jobs j USING(job_key)
        WHERE w.work_key=? AND w.state='pending' AND j.state='running'""",
        (key,),
    ).fetchone()
    if not row:
        return None
    finish_history_window(conn, row["job_key"], row["position"], now, committed=True)
    while True:
        # Each start is the preceding *eligible* sequence within the native scope,
        # so jumping physical gaps for other conversations never covers a missed original.
        end = conn.execute(
            """SELECT max(through_seq) FROM memory_history_windows
            WHERE family=? AND route=? AND visibility=? AND state='committed'
            AND start_seq<=?4 AND through_seq>?4""",
            (row["family"], row["route"], row["visibility"], previous),
        ).fetchone()[0]
        if end is None:
            return previous
        previous = end
