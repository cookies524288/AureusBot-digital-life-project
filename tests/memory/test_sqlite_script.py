"""验证记忆 schema 脚本保持调用方写事务原子性。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.sqlite import execute_script


def test_schema_script_preserves_trigger_body_and_rolls_back(tmp_path: Path) -> None:
    database = tmp_path / "synthetic.db"
    schema = """
    CREATE TABLE records(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE record_changes(record_id INTEGER NOT NULL, action TEXT NOT NULL);
    CREATE TRIGGER records_insert AFTER INSERT ON records BEGIN
        INSERT INTO record_changes VALUES (new.id, 'insert');
        UPDATE records SET value = upper(new.value) WHERE id = new.id;
    END;
    """

    with (
        pytest.raises(ValueError, match="rollback fixture"),
        write_transaction(database, operation="test.memory.schema_rollback") as connection,
    ):
        execute_script(connection, schema)
        connection.execute("INSERT INTO records(value) VALUES ('fixture')")
        raise ValueError("rollback fixture")

    with write_transaction(database, operation="test.memory.schema_commit") as connection:
        assert (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='records'"
            ).fetchone()
            is None
        )
        execute_script(connection, schema)
        connection.execute("INSERT INTO records(value) VALUES ('fixture')")

    with closing(open_connection(database, read_only=True)) as connection:
        assert connection.execute("SELECT value FROM records").fetchone()[0] == "FIXTURE"
        rows = tuple(
            tuple(row) for row in connection.execute("SELECT record_id, action FROM record_changes")
        )
        assert rows == ((1, "insert"),)


def test_schema_script_rejects_incomplete_sql(tmp_path: Path) -> None:
    with (
        pytest.raises(sqlite3.OperationalError, match="未完成语句"),
        write_transaction(
            tmp_path / "synthetic.db", operation="test.memory.bad_schema"
        ) as connection,
    ):
        execute_script(connection, "CREATE TABLE incomplete (id INTEGER")
