"""Stable message references for summary replay after permanent removal (D457)."""

import json
from hashlib import sha256
from sqlite3 import Connection

from aureus.memory.summary_protocol import SummaryDelta, SummaryScope, SummaryWindow


def message_key(scope: SummaryScope, messages: list[str]) -> str:
    """Keep only a digest of the scoped source IDs, never the selected text."""
    return sha256(json.dumps([scope, sorted(set(messages))]).encode()).hexdigest()


def excluded_facts(conn: Connection, window: SummaryWindow, delta: SummaryDelta) -> set[str]:
    """Exclude a removed fact even if a later proposal paraphrases its source."""
    return {
        fact.fact_id
        for fact in delta.facts
        if conn.execute(
            """SELECT 1 FROM memory_exclusions WHERE kind='summary' AND source_key=?1
               UNION ALL SELECT 1 FROM memory_support_exclusions WHERE source_key=?1""",
            (message_key(window.scope, [fact.source.message_id]),),
        ).fetchone()
    }


def paragraph_text(conn: Connection, window: SummaryWindow, delta: SummaryDelta) -> str:
    """Replaying the same evidence cannot recreate a retired paragraph."""
    key = message_key(window.scope, [f.source.message_id for f in delta.facts])
    return (
        ""
        if conn.execute(
            "SELECT 1 FROM memory_exclusions WHERE kind='summary_delta' AND source_key=?", (key,)
        ).fetchone()
        else delta.summary
    )
