"""长期记忆的派生数据迁移和混合召回。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command

from aureus.core.migration_schema import POST_BASELINE_OBJECTS, _normalize_sql
from aureus.core.migrations import _alembic_config

_PREVIOUS_REVISION = "0003_expression_runtime_versions"
_HYBRID_REVISION = "0004_hybrid_memory"


@pytest.mark.parametrize("existing", [False, True])
def test_migration_0004_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    database = tmp_path / "memory.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    saved_index = ("synthetic", 8)
    if existing:
        command.upgrade(config, _PREVIOUS_REVISION)
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute(
                "INSERT INTO expression_runtime_active_versions VALUES (?, ?)", saved_index
            )

    command.upgrade(config, _HYBRID_REVISION)
    with closing(sqlite3.connect(database)) as connection, connection:
        for key, expected_sql in POST_BASELINE_OBJECTS.items():
            actual = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = ? AND name = ?", key
            ).fetchone()
            assert actual is not None
            assert _normalize_sql(actual[0]) == _normalize_sql(expected_sql)
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            _HYBRID_REVISION,
        )
        for table in (
            "memory_knowledge_vectors",
            "memory_correction_audits",
            "memory_stale_marks",
            "memory_reinforcement",
        ):
            assert connection.execute(f"SELECT * FROM {table}").fetchall() == []
        assert connection.execute(
            "SELECT * FROM expression_runtime_active_versions"
        ).fetchall() == ([saved_index] if existing else [])
        connection.execute(
            "INSERT INTO memory_knowledge_vectors VALUES (?, ?, ?, ?, ?, ?)",
            ("space", "fact", "synthetic:1", "fingerprint", b"\x00\x00\x80\x3f", 1.0),
        )

    command.downgrade(config, _PREVIOUS_REVISION)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            _PREVIOUS_REVISION,
        )
        assert connection.execute(
            "SELECT * FROM expression_runtime_active_versions"
        ).fetchall() == ([saved_index] if existing else [])
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name IN "
                "('memory_knowledge_vectors', 'memory_correction_audits', 'memory_stale_marks', "
                "'memory_reinforcement', 'ix_memory_correction_old_fact', "
                "'ix_memory_correction_new_fact', 'ix_memory_stale_operation')"
            ).fetchall()
            == []
        )
    command.upgrade(config, _HYBRID_REVISION)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT * FROM memory_knowledge_vectors").fetchall() == []
