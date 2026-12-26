"""Independent fact evidence groups and first delivery receipts (D516)."""

from sqlite3 import Connection

FACT_SUPPORT_OBJECTS = {
    ("table", "memory_fact_supports"): """CREATE TABLE memory_fact_supports (
        observation TEXT PRIMARY KEY NOT NULL,
        fact_id INTEGER NOT NULL REFERENCES memory_summary_facts(id),
        meaning TEXT NOT NULL, family TEXT NOT NULL,
        route TEXT NOT NULL, visibility TEXT NOT NULL, sender_id TEXT NOT NULL,
        person_id INTEGER, locations TEXT NOT NULL, revisions TEXT NOT NULL,
        origin TEXT NOT NULL CHECK(origin IN ('person','summary','historical','legacy')),
        time_qualifier TEXT NOT NULL DEFAULT '',
        observed_at TEXT, recorded_at TEXT NOT NULL
    )""",
    ("index", "ix_fact_support_fact"): """CREATE INDEX ix_fact_support_fact
        ON memory_fact_supports(fact_id, observed_at DESC)""",
    ("index", "ix_fact_support_meaning"): """CREATE INDEX ix_fact_support_meaning
        ON memory_fact_supports(meaning, fact_id)""",
    ("index", "ix_fact_support_scope"): """CREATE INDEX ix_fact_support_scope
        ON memory_fact_supports(route, visibility, fact_id DESC)""",
    ("index", "ix_fact_support_account"): """CREATE INDEX ix_fact_support_account
        ON memory_fact_supports(sender_id, fact_id DESC)""",
    ("table", "memory_support_exclusions"): """CREATE TABLE memory_support_exclusions (
        source_key TEXT PRIMARY KEY NOT NULL
    )""",
    ("table", "memory_person_receipts"): """CREATE TABLE memory_person_receipts (
        reply_id TEXT PRIMARY KEY NOT NULL, family TEXT NOT NULL,
        route TEXT NOT NULL, visibility TEXT NOT NULL, person_id INTEGER NOT NULL,
        sequence INTEGER NOT NULL, revision TEXT NOT NULL,
        work_key TEXT NOT NULL, bound INTEGER NOT NULL DEFAULT 0,
        completed_at REAL, accepted_count INTEGER,
        UNIQUE(family,sequence,revision)
    )""",
    ("index", "ix_person_receipts_work"): """CREATE INDEX ix_person_receipts_work
        ON memory_person_receipts(work_key,sequence)""",
    ("index", "ix_person_receipts_next"): """CREATE INDEX ix_person_receipts_next
        ON memory_person_receipts(family,route,visibility,person_id,sequence)
        WHERE bound=0""",
    ("index", "ix_person_receipts_visible"): """CREATE INDEX ix_person_receipts_visible
        ON memory_person_receipts(route,visibility,accepted_count)
        WHERE completed_at IS NOT NULL""",
}


def open_fact_supports(conn: Connection) -> None:
    """Match the Core migration when the Memory store is opened standalone."""
    for (kind, _), sql in FACT_SUPPORT_OBJECTS.items():
        prefix = f"CREATE {kind.upper()}"
        conn.execute(sql.replace(prefix, f"{prefix} IF NOT EXISTS", 1))
