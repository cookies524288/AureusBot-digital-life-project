"""D295 关系账本的迁移和真实互动统计。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command

from aureus.core.migration_schema import POST_BASELINE_OBJECTS, _normalize_sql
from aureus.core.migrations import _alembic_config

_PREVIOUS = "0004_hybrid_memory"
_CURRENT = "0005_people_social_ledger"
_ADDED = {
    "person_threads",
    "person_interaction_stats",
    "person_social_edges",
    "idx_person_threads_open",
}


@pytest.mark.parametrize("existing", [False, True])
def test_migration_0005_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    database = tmp_path / "people.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    if existing:
        command.upgrade(config, _PREVIOUS)
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute("INSERT INTO people VALUES (1, 'contact', 'Test', '2026-12-05')")
    command.upgrade(config, _CURRENT)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (_CURRENT,)
        for kind, name, statement in conn.execute("SELECT type, name, sql FROM sqlite_master"):
            if name in _ADDED:
                assert _normalize_sql(statement) == _normalize_sql(
                    POST_BASELINE_OBJECTS[kind, name]
                )
        assert _ADDED <= {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    command.downgrade(config, _PREVIOUS)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (_PREVIOUS,)
        assert conn.execute("SELECT name FROM people").fetchall() == (
            [("Test",)] if existing else []
        )
        assert _ADDED.isdisjoint(row[0] for row in conn.execute("SELECT name FROM sqlite_master"))
