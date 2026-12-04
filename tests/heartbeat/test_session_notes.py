"""会话规则迁移保持此前的数据（D298）。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command

from aureus.core.migration_schema import POST_BASELINE_OBJECTS, _normalize_sql
from aureus.core.migrations import _alembic_config

_PREVIOUS = "0006_curation_memes"
_CURRENT = "0007_session_prompts_notes"


@pytest.mark.parametrize("existing", [False, True])
def test_migration_0007_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    database = tmp_path / "sessions.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    if existing:
        command.upgrade(config, _PREVIOUS)
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute("INSERT INTO people VALUES (1, 'contact', 'Test', '2026-12-05')")
    command.upgrade(config, _CURRENT)
    objects = {
        key: sql
        for key, sql in POST_BASELINE_OBJECTS.items()
        if key[1].startswith(("session_", "ix_session_"))
    }
    assert len(objects) == 5
    with closing(sqlite3.connect(database)) as conn, conn:
        for (kind, name), expected in objects.items():
            actual = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type=? AND name=?", (kind, name)
            ).fetchone()
            assert actual is not None
            assert _normalize_sql(actual[0]) == _normalize_sql(expected)
        conn.execute("INSERT INTO session_settings (scope_key, updated_at) VALUES ('scope', '')")
        assert conn.execute("SELECT enabled, notes_locked FROM session_settings").fetchall() == [
            (1, 0)
        ]
    command.downgrade(config, _PREVIOUS)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [(_PREVIOUS,)]
        assert conn.execute("SELECT name FROM people").fetchall() == (
            [("Test",)] if existing else []
        )
        assert objects.keys().isdisjoint(conn.execute("SELECT type, name FROM sqlite_master"))
