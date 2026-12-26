"""Scoped episode projections over authorized, independently versioned sources (D518)."""

from sqlite3 import Connection

EPISODE_OBJECTS = {
    ("table", "memory_episode_inputs"): """CREATE TABLE memory_episode_inputs (
        id INTEGER PRIMARY KEY, route TEXT NOT NULL, visibility TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('summary','summary_delta')),
        entry_id INTEGER NOT NULL, observation TEXT NOT NULL, observed_at REAL NOT NULL,
        next_check REAL, attempts INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL DEFAULT '', fingerprint TEXT NOT NULL DEFAULT '',
        UNIQUE(kind,entry_id,observation)
    )""",
    ("index", "ix_episode_due"): """CREATE INDEX ix_episode_due
        ON memory_episode_inputs(next_check,id) WHERE next_check IS NOT NULL""",
    ("index", "ix_episode_scope"): """CREATE INDEX ix_episode_scope
        ON memory_episode_inputs(route,visibility,observed_at,id)
        WHERE next_check IS NOT NULL""",
    ("table", "memory_conversation_episodes"): """CREATE TABLE memory_conversation_episodes (
        delta_id INTEGER PRIMARY KEY REFERENCES memory_summary_deltas(id),
        episode_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL, signature TEXT NOT NULL,
        participants TEXT NOT NULL, starts_at REAL NOT NULL, ends_at REAL NOT NULL,
        CHECK(starts_at<=ends_at)
    )""",
    ("index", "ix_episode_time"): """CREATE INDEX ix_episode_time
        ON memory_conversation_episodes(ends_at DESC,delta_id DESC)""",
    ("table", "memory_episode_members"): """CREATE TABLE memory_episode_members (
        delta_id INTEGER NOT NULL REFERENCES memory_conversation_episodes(delta_id)
            ON DELETE CASCADE,
        position INTEGER NOT NULL, input_id INTEGER NOT NULL REFERENCES memory_episode_inputs(id),
        revision TEXT NOT NULL, PRIMARY KEY(delta_id,position), UNIQUE(delta_id,input_id)
    )""",
    ("index", "ix_episode_source"): """CREATE INDEX ix_episode_source
        ON memory_episode_members(input_id,delta_id)""",
}


def open_conversation_episodes(conn: Connection) -> None:
    """Only new publications may add eligible work. Never organize a legacy home at open."""
    for (kind, _), sql in EPISODE_OBJECTS.items():
        prefix = f"CREATE {kind.upper()}"
        conn.execute(sql.replace(prefix, f"{prefix} IF NOT EXISTS", 1))
