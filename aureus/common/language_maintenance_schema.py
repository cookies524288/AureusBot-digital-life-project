"""Standalone and migrated language stores share this small progress table."""

LANGUAGE_MAINTENANCE_SCHEMA = """CREATE TABLE language_maintenance (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    started_at TEXT NOT NULL,
    completed_at TEXT,
    expression_cursor TEXT,
    jargon_cursor TEXT
)"""
