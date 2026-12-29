"""Effective intervals, potential duplicates and bound paragraph dependencies (D516)."""

from sqlite3 import Connection

FACT_VERSION_OBJECTS = {
    ("index", "ix_fact_support_person"): """CREATE INDEX ix_fact_support_person
        ON memory_fact_supports(person_id, fact_id DESC)""",
    ("table", "memory_fact_versions"): """CREATE TABLE memory_fact_versions (
        fact_id INTEGER PRIMARY KEY REFERENCES memory_summary_facts(id),
        owner_key TEXT NOT NULL, subject TEXT NOT NULL, predicate TEXT NOT NULL,
        assertion TEXT NOT NULL, observed_at TEXT, valid_from TEXT, valid_to TEXT
    )""",
    ("index", "ix_fact_version_slot"): """CREATE INDEX ix_fact_version_slot
        ON memory_fact_versions(owner_key,predicate,valid_from DESC)""",
    ("table", "memory_fact_candidates"): """CREATE TABLE memory_fact_candidates (
        fact_id INTEGER NOT NULL REFERENCES memory_summary_facts(id),
        possible_id INTEGER NOT NULL REFERENCES memory_summary_facts(id),
        PRIMARY KEY(fact_id,possible_id)
    )""",
    ("table", "memory_fact_dependencies"): """CREATE TABLE memory_fact_dependencies (
        delta_id INTEGER NOT NULL REFERENCES memory_summary_deltas(id),
        fact_id INTEGER NOT NULL REFERENCES memory_summary_facts(id),
        unit INTEGER NOT NULL, revision TEXT NOT NULL, source_key TEXT NOT NULL,
        PRIMARY KEY(delta_id,unit,fact_id)
    )""",
    ("index", "ix_fact_dependency_original"): """CREATE INDEX ix_fact_dependency_original
        ON memory_fact_dependencies(fact_id,delta_id)""",
    ("table", "memory_fact_disputes"): """CREATE TABLE memory_fact_disputes (
        work_key TEXT NOT NULL REFERENCES memory_summary_work(work_key) ON DELETE CASCADE,
        fact_id INTEGER NOT NULL REFERENCES memory_summary_facts(id),
        sequence INTEGER NOT NULL, message_id TEXT NOT NULL, revision TEXT NOT NULL,
        sender_id TEXT NOT NULL, person_id INTEGER, observed_at TEXT, fact_revision TEXT NOT NULL,
        PRIMARY KEY(work_key, fact_id, sequence)
    )""",
    ("index", "ix_fact_dispute_original"): """CREATE INDEX ix_fact_dispute_original
        ON memory_fact_disputes(fact_id)""",
}


def open_fact_versions(conn: Connection) -> None:
    """Match the Core migration when the Memory store is opened standalone."""
    for (kind, _), sql in FACT_VERSION_OBJECTS.items():
        prefix = f"CREATE {kind.upper()}"
        conn.execute(sql.replace(prefix, f"{prefix} IF NOT EXISTS", 1))
