"""Limit edits, exclusion and dependency checks to directly affected projected events."""

from datetime import datetime
from sqlite3 import Connection, Row


def affected_inputs(conn: Connection, kind: str, entry: int) -> tuple[int, ...]:
    """Also cover paragraph members of a removed fact, including inline legacy deltas."""
    if kind not in ("summary", "summary_delta"):
        return ()
    sql = """SELECT id FROM memory_episode_inputs WHERE kind=?1 AND entry_id=?2"""
    if kind == "summary":
        sql += """ UNION SELECT id FROM memory_episode_inputs WHERE kind='summary_delta'
            AND entry_id IN (SELECT delta_id FROM memory_fact_dependencies WHERE fact_id=?2
            UNION SELECT delta_id FROM memory_summary_facts WHERE id=?2)"""
    return tuple(row[0] for row in conn.execute(sql, (kind, entry)))


def affected_events(conn: Connection, kind: str, entry: int) -> tuple[Row, ...]:
    """Pin event revisions and their edits for deletion and lifecycle confirmations."""
    events = {entry} if kind == "summary_delta" else set()
    for identifier in affected_inputs(conn, kind, entry):
        events.update(
            row[0]
            for row in conn.execute(
                "SELECT delta_id FROM memory_episode_members WHERE input_id=?", (identifier,)
            )
        )
    if not events:
        return ()
    return tuple(
        conn.execute(
            """SELECT e.delta_id,e.episode_key,e.fingerprint,d.summary,
        a.edited_content,coalesce(a.is_enabled,1),coalesce(a.is_removed,0),coalesce(a.revision,0)
        FROM memory_conversation_episodes e JOIN memory_summary_deltas d ON d.id=e.delta_id
        LEFT JOIN memory_edits a ON a.kind='summary_delta' AND a.entry_id=e.delta_id
        WHERE e.delta_id IN (SELECT value FROM json_each(?)) ORDER BY e.delta_id""",
            (str(sorted(events)),),
        )
    )


def requeue_changed(conn: Connection, kind: str, entry: int, now: datetime) -> None:
    """Only a new effective text can request another organization call."""
    if kind not in ("summary", "summary_delta"):
        return
    conn.execute(
        """UPDATE memory_episode_inputs SET next_check=?,attempts=0,
        reason='changed' WHERE kind=? AND entry_id=? AND reason<>'excluded'""",
        (now.timestamp(), kind, entry),
    )
