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
