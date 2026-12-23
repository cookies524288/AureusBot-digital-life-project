"""One eligibility boundary for Qzone observations and their derived views (D499)."""

import json
from collections.abc import Iterable
from sqlite3 import Connection

type Thread = tuple[str, str]


def unavailable_threads_sql(connection: Connection) -> str:
    """Return a relation of account/feed pairs, including confirmed own-post deletions."""
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('qzone_private_posts','timeline')"
        )
    }
    sources: list[str] = []
    if "qzone_private_posts" in tables:
        sources.append("SELECT account_id, feed_id FROM qzone_private_posts")
    if "timeline" in tables:
        sources.append(
            "SELECT json_extract(metadata,'$.account_id') AS account_id, "
            "json_extract(metadata,'$.target_id') AS feed_id FROM timeline "
            "WHERE event_type='qzone_action' AND json_extract(metadata,'$.action')='delete' "
            "AND json_extract(metadata,'$.outcome')='success' "
            "AND json_extract(metadata,'$.target_id')<>'' "
            "AND json_extract(metadata,'$.account_id')<>''"
        )
    return " UNION ALL ".join(sources) or "SELECT NULL AS account_id, NULL AS feed_id WHERE 0"


def unavailable_threads(connection: Connection, threads: Iterable[Thread]) -> frozenset[Thread]:
    """Check only touched threads in one query, never individual authors or nicknames."""
    keys = set(threads)
    if not keys:
        return frozenset()
    rows = connection.execute(
        f"SELECT account_id, feed_id FROM ({unavailable_threads_sql(connection)}) "
        "WHERE (account_id, feed_id) IN (SELECT json_extract(value,'$[0]'), "
        "json_extract(value,'$[1]') FROM json_each(?))",
        (json.dumps(list(keys)),),
    )
    return frozenset((row[0], row[1]) for row in rows)
