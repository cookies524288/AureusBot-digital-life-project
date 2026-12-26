"""Confirmed historical selections (D518). Read-only previews never create these rows."""

from sqlite3 import Connection

HISTORY_JOB_OBJECTS = {
    ("table", "memory_history_jobs"): """CREATE TABLE memory_history_jobs (
        job_key TEXT PRIMARY KEY NOT NULL, reference TEXT NOT NULL UNIQUE,
        mode TEXT NOT NULL CHECK(mode IN ('priority','selected','all')), person_id INTEGER,
        state TEXT NOT NULL CHECK(state IN
            ('preparing','running','paused','cancelled','completed')),
        revision INTEGER NOT NULL DEFAULT 1, eligible INTEGER NOT NULL,
        excluded INTEGER NOT NULL, windows INTEGER NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL
    )""",
    ("index", "ix_history_jobs_state"): """CREATE INDEX ix_history_jobs_state
        ON memory_history_jobs(state,created_at)""",
    ("table", "memory_history_windows"): """CREATE TABLE memory_history_windows (
        job_key TEXT NOT NULL REFERENCES memory_history_jobs(job_key) ON DELETE CASCADE,
        position INTEGER NOT NULL, family TEXT NOT NULL, route TEXT NOT NULL,
        visibility TEXT NOT NULL, start_seq INTEGER NOT NULL, end_seq INTEGER NOT NULL,
        through_seq INTEGER NOT NULL, refs TEXT NOT NULL, earlier TEXT NOT NULL,
        source_count INTEGER NOT NULL CHECK(source_count>0),
        work_key TEXT REFERENCES memory_summary_work(work_key),
        state TEXT NOT NULL DEFAULT 'pending'
            CHECK(state IN ('pending','committed','invalidated','cancelled')),
        CHECK(start_seq<end_seq AND end_seq<=through_seq),
        PRIMARY KEY(job_key,position)
    )""",
    ("index", "ix_history_window_scope"): """CREATE INDEX ix_history_window_scope
        ON memory_history_windows(family,route,visibility,start_seq,end_seq)""",
    ("index", "ix_history_window_work"): """CREATE INDEX ix_history_window_work
        ON memory_history_windows(work_key) WHERE work_key IS NOT NULL""",
    ("index", "ix_history_window_queue"): """CREATE INDEX ix_history_window_queue
        ON memory_history_windows(job_key,state,position)""",
}


def open_history_jobs(conn: Connection) -> None:
    """Prepare a standalone store. Restart recovery is an explicit writer operation."""
    for (kind, _), sql in HISTORY_JOB_OBJECTS.items():
        prefix = f"CREATE {kind.upper()}"
        conn.execute(sql.replace(prefix, f"{prefix} IF NOT EXISTS", 1))
