"""Schema objects for long-term manually maintained memos (D501)."""

MEMOS_TABLE = """CREATE TABLE memos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL CHECK(length(content) BETWEEN 1 AND 200),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)"""

MEMOS_UPDATED_INDEX = """CREATE INDEX idx_memos_updated
    ON memos(updated_at DESC, id DESC)"""

MEMOS_OBJECTS: dict[tuple[str, str], str] = {
    ("table", "memos"): MEMOS_TABLE,
    ("index", "idx_memos_updated"): MEMOS_UPDATED_INDEX,
}
