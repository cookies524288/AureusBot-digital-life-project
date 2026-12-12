"""保留迁移 0013 的自主未完之事结构（D343）。"""

OPEN_LOOP_OBJECTS = {
    ("table", "open_loops"): """CREATE TABLE open_loops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
            kind TEXT NOT NULL CHECK(kind IN ('follow_up', 'curiosity', 'share', 'personal')),
            detail TEXT NOT NULL CHECK(length(detail) <= 600),
            target_scope TEXT,
            passion REAL NOT NULL CHECK(passion BETWEEN 0 AND 1),
            source TEXT NOT NULL CHECK(source IN ('exploration', 'reflection', 'subagent')),
            status TEXT NOT NULL CHECK(status IN ('open', 'done', 'dropped')),
            created_at TEXT NOT NULL,
            due_at TEXT,
            last_touched_at TEXT NOT NULL,
            closed_at TEXT,
            CHECK((status = 'open') = (closed_at IS NULL))
        )""",
    ("index", "uq_open_loops_active"): """CREATE UNIQUE INDEX uq_open_loops_active
        ON open_loops(title, coalesce(target_scope, ''))
        WHERE status = 'open'""",
}


CURIOSITY_FINDINGS_TABLE = """CREATE TABLE findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, interest_id INTEGER,
    text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 200),
    page_title TEXT NOT NULL CHECK(length(page_title) <= 200),
    page_url TEXT NOT NULL, created_at TEXT NOT NULL,
    shared_at TEXT, shared_record_id INTEGER,
    open_loop_id INTEGER REFERENCES open_loops(id),
    CHECK((interest_id IS NULL) != (open_loop_id IS NULL)),
    CHECK((shared_at IS NULL) = (shared_record_id IS NULL))
)"""

THOUGHT_TODO_COLUMNS = (
    "intent TEXT CHECK(intent IN ('say', 'ask'))",
    "importance INTEGER NOT NULL DEFAULT 3 CHECK(importance BETWEEN 1 AND 5)",
    "thought_record_id INTEGER CHECK(intent IS NULL OR thought_record_id IS NOT NULL)",
)
THOUGHT_TODO_OBJECTS = {
    ("table", "open_loops"): OPEN_LOOP_OBJECTS["table", "open_loops"].replace(
        "closed_at TEXT,", "closed_at TEXT, " + ", ".join(THOUGHT_TODO_COLUMNS) + ","
    ),
    ("index", "uq_open_loops_active"): """CREATE UNIQUE INDEX uq_open_loops_active
        ON open_loops(title, coalesce(target_scope, ''), coalesce(intent, ''))
        WHERE status = 'open'""",
}

INTERNAL_THOUGHT_COLUMN = "internal_only INTEGER NOT NULL DEFAULT 0 CHECK(internal_only IN (0, 1))"
INTERNAL_THOUGHT_OBJECTS = {
    ("table", "open_loops"): THOUGHT_TODO_OBJECTS["table", "open_loops"].replace(
        "CHECK((status = 'open')", INTERNAL_THOUGHT_COLUMN + ", CHECK((status = 'open')"
    ),
    ("index", "uq_open_loops_active"): """CREATE UNIQUE INDEX uq_open_loops_active
        ON open_loops(title, coalesce(target_scope, ''), coalesce(intent, ''), internal_only)
        WHERE status = 'open'""",
}

CURIOSITY_FINDINGS_TRIGGER = """CREATE TRIGGER no_rewrite_findings BEFORE UPDATE ON findings
    WHEN OLD.shared_at IS NOT NULL OR NEW.shared_at IS NULL
      OR OLD.id IS NOT NEW.id OR OLD.interest_id IS NOT NEW.interest_id
      OR OLD.open_loop_id IS NOT NEW.open_loop_id
      OR OLD.text IS NOT NEW.text OR OLD.page_title IS NOT NEW.page_title
      OR OLD.page_url IS NOT NEW.page_url OR OLD.created_at IS NOT NEW.created_at
    BEGIN SELECT RAISE(ABORT, 'Findings are immutable'); END"""
