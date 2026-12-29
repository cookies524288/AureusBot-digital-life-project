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

# 0032 still creates MEMOS_TABLE. SQLite appends this column in place in 0033.
MEMO_REVISION_COLUMN = "revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1)"
VERSIONED_MEMOS_TABLE = f"{MEMOS_TABLE.removesuffix(')')}, {MEMO_REVISION_COLUMN})"
