"""Short WAL reader, commit and crash-recovery checks for R157."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from aureus.common import sqlite as storage
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from scripts.bench_metrics import WriteStats
from scripts.bench_web_load import _sidecar_size


def _seed(database: Path) -> None:
    with closing(storage.open_connection(database)) as connection, connection:
        storage.enable_wal(connection)
        connection.execute("CREATE TABLE sources (id INTEGER PRIMARY KEY)")
        connection.execute(
            "CREATE TABLE samples (id INTEGER PRIMARY KEY, source INTEGER REFERENCES sources)"
        )
        connection.execute("INSERT INTO sources VALUES (1)")
        connection.execute("INSERT INTO samples VALUES (1, 1)")


def _ids(connection: sqlite3.Connection) -> list[int]:
    return [row[0] for row in connection.execute("SELECT id FROM samples ORDER BY id")]


def _verify(connection: sqlite3.Connection, expected: list[int]) -> None:
    assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    assert connection.execute("PRAGMA wal_autocheckpoint").fetchone()[0] > 0
    assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not connection.execute("PRAGMA foreign_key_check").fetchall()
    assert _ids(connection) == expected


def test_checkpoint_diagnostics_preserve_committed_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Distinguish passive observation from a deliberate, blocked FULL checkpoint."""
    database = tmp_path / "held-reader.db"
    _seed(database)
    statements: list[str] = []
    connect = sqlite3.connect

    def traced(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, "connect", traced)
    writes = WriteStats(database=database.resolve())
    observe = writes.record
    with (
        closing(storage.open_connection(database, read_only=True)) as reader,
        closing(storage.open_connection(database, busy_timeout=0)) as maintenance,
        closing(DatabaseWriteQueue(database)) as queue,
    ):
        reader.execute("BEGIN")
        assert _ids(reader) == [1]
        storage.add_write_timing_observer(observe)
        try:
            receipt = queue.submit(
                "test.observed",
                WritePriority.FOREGROUND,
                lambda writer: writer.execute("INSERT INTO samples VALUES (2, 1)").rowcount,
            )
            assert receipt.result(timeout=5) == 1
            evidence = writes.report()["test.observed"]
            assert evidence["count"] == evidence["committed_count"] == 1
            assert evidence["failed_count"] == 0
            assert _sidecar_size(database, "-wal") > 0
        finally:
            storage.remove_write_timing_observer(observe)
        assert not any("wal_checkpoint" in sql.lower() for sql in statements)
        assert _ids(reader) == [1] and _ids(maintenance) == [1, 2]

        # This single operation performs work. It is separate from benchmark sampling.
        busy, frames, copied = maintenance.execute("PRAGMA wal_checkpoint(FULL)").fetchone()
        assert busy == 1 and 0 <= copied < frames
        assert sum("wal_checkpoint" in sql.lower() for sql in statements) == 1
        assert _ids(reader) == [1]
        reader.rollback()
        assert _ids(reader) == [1, 2]
    assert queue.pending_snapshot() == (0, None)
    with closing(storage.open_connection(database, create=False)) as reopened:
        _verify(reopened, [1, 2])


_INTERRUPTED_WRITER = """
import os
import sys
from pathlib import Path

from aureus.common.sqlite import open_connection, write_transaction

path = Path(sys.argv[1])
# Keep the last connection alive until abrupt exit, retaining the committed WAL frames.
anchor = open_connection(path, create=False)
anchor.execute('SELECT id FROM samples').fetchall()
with write_transaction(path, operation="test.committed") as writer:
    writer.execute("INSERT INTO samples VALUES (2, 1)")
with write_transaction(path, operation="test.interrupted") as writer:
    writer.execute("INSERT INTO samples VALUES (3, 1)")
    if writer.in_transaction and writer.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 3:
        os._exit(73)
"""


def test_interrupted_writer_recovers_wal_then_rolls_back_and_closes(tmp_path: Path) -> None:
    """Recover with the original WAL in place, then verify the next rollback and commit."""
    database = tmp_path / "interrupted.db"
    _seed(database)
    before = database.read_bytes()
    child = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", _INTERRUPTED_WRITER, str(database)],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert child.returncode == 73, child.stderr
    assert database.read_bytes() == before
    assert _sidecar_size(database, "-wal") > 0
    with closing(storage.open_connection(database, create=False)) as recovered:
        _verify(recovered, [1, 2])
        recovered.execute("PRAGMA foreign_keys=ON")
        with (
            pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"),
            storage.write_transaction(
                database, operation="test.aborted", connection=recovered
            ) as writer,
        ):
            writer.execute("INSERT INTO samples VALUES (4, 1)")
            writer.execute("INSERT INTO samples VALUES (5, 99)")
        assert not recovered.in_transaction
        assert _ids(recovered) == [1, 2]
        with storage.write_transaction(database, operation="test.next") as writer:
            writer.execute("INSERT INTO samples VALUES (5, 1)")
        _verify(recovered, [1, 2, 5])
    with closing(storage.open_connection(database, create=False)) as reopened:
        _verify(reopened, [1, 2, 5])
