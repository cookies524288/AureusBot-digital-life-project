"""Shared SQL for migration 0034 and standalone memory stores (D516)."""

from sqlite3 import Connection

SUMMARY_WORK_OBJECTS = {
    ("table", "memory_summary_cutover"): """CREATE TABLE memory_summary_cutover (
        family TEXT PRIMARY KEY CHECK(family IN ('inbox','timeline')),
        sequence INTEGER NOT NULL CHECK(sequence>=0)
    )""",
    ("table", "memory_summary_progress"): """CREATE TABLE memory_summary_progress (
        family TEXT NOT NULL REFERENCES memory_summary_cutover(family),
        route TEXT NOT NULL, visibility TEXT NOT NULL,
        lane TEXT NOT NULL CHECK(lane IN ('new','historical')),
        scan INTEGER NOT NULL, resolved INTEGER NOT NULL CHECK(resolved BETWEEN 0 AND scan),
        completed INTEGER NOT NULL DEFAULT 0, accepted INTEGER NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (family, route, visibility, lane)
    )""",
    ("table", "memory_summary_work"): """CREATE TABLE memory_summary_work (
        work_key TEXT PRIMARY KEY NOT NULL, purpose TEXT NOT NULL,
        family TEXT NOT NULL REFERENCES memory_summary_cutover(family),
        route TEXT NOT NULL, visibility TEXT NOT NULL,
        lane TEXT NOT NULL CHECK(lane IN ('new','historical')),
        start_seq INTEGER NOT NULL, end_seq INTEGER NOT NULL CHECK(end_seq>start_seq),
        quiet_tail INTEGER NOT NULL, refs TEXT NOT NULL,
        stage TEXT NOT NULL CHECK(stage IN
            ('pending','extracted','validated','deduplicated','committed')),
        state TEXT NOT NULL CHECK(state IN ('pending','paused','committed','invalidated')),
        revision INTEGER NOT NULL DEFAULT 1,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
        stage_attempts INTEGER NOT NULL DEFAULT 0 CHECK(stage_attempts>=0),
        attempt_limit INTEGER, reviewed INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL DEFAULT '', field TEXT NOT NULL DEFAULT '',
        pending_count INTEGER NOT NULL DEFAULT 1 CHECK(pending_count>=0),
        accepted_count INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, next_check REAL,
        checkpoint TEXT
    )""",
    ("index", "ix_summary_work_due"): """CREATE INDEX ix_summary_work_due
        ON memory_summary_work (state, next_check, created_at)""",
    ("index", "ix_summary_work_holes"): """CREATE INDEX ix_summary_work_holes
        ON memory_summary_work (family, route, visibility, lane, purpose, start_seq)
        WHERE state IN ('pending','paused')""",
    ("index", "ix_summary_work_recent"): """CREATE INDEX ix_summary_work_recent
        ON memory_summary_work (updated_at DESC, work_key)""",
    ("index", "ix_summary_work_terminal"): """CREATE INDEX ix_summary_work_terminal
        ON memory_summary_work (family, route, visibility, lane, purpose, state, end_seq)
        WHERE state IN ('committed','invalidated')""",
    ("index", "ix_summary_work_checkpoints"): """CREATE INDEX ix_summary_work_checkpoints
        ON memory_summary_work (route, visibility) WHERE checkpoint IS NOT NULL""",
}


def open_summary_work(conn: Connection) -> None:
    """Create an empty installation outside Core. Only a migration may set a real fence."""
    for (kind, _), sql in SUMMARY_WORK_OBJECTS.items():
        prefix = f"CREATE {kind.upper()}"
        conn.execute(sql.replace(prefix, f"{prefix} IF NOT EXISTS", 1))
    conn.execute(
        """INSERT INTO memory_summary_cutover VALUES ('inbox',0),('timeline',0)
           ON CONFLICT(family) DO NOTHING"""
    )
