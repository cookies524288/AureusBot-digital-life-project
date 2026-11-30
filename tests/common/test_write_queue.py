"""用临时 WAL 库验证专用写队列的顺序、取消和回滚。"""

from concurrent.futures import CancelledError
from contextlib import closing
from pathlib import Path
from sqlite3 import Connection
from threading import Event, Thread

import pytest

from aureus.common.sqlite import open_connection
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority


def test_write_queue_prioritizes_only_pending_transactions_and_rolls_back_errors(
    tmp_path: Path,
) -> None:
    database = tmp_path / "queue.db"
    with closing(open_connection(database)) as connection, connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("CREATE TABLE accepted (name TEXT)")
    started = Event()
    release = Event()
    queue = DatabaseWriteQueue(database)

    def insert(connection: Connection, name: str) -> str:
        connection.execute("INSERT INTO accepted VALUES (?)", (name,))
        return name

    def blocked(connection: Connection) -> str:
        name = insert(connection, "started")
        started.set()
        assert release.wait(timeout=5)
        return name

    def failed(connection: Connection) -> str:
        insert(connection, "failed")
        raise ValueError("合成失败")

    try:
        running = queue.submit("synthetic.running", WritePriority.BACKGROUND, blocked)
        assert started.wait(timeout=5)
        backlog = queue.submit(
            "synthetic.backlog",
            WritePriority.BACKGROUND,
            lambda connection: insert(connection, "backlog"),
        )
        foreground = queue.submit(
            "synthetic.foreground",
            WritePriority.FOREGROUND,
            lambda connection: insert(connection, "foreground"),
        )
        cancelled = queue.submit(
            "synthetic.cancel",
            WritePriority.USER,
            lambda connection: insert(connection, "cancelled"),
        )
        user_first = queue.submit(
            "synthetic.first", WritePriority.USER, lambda connection: insert(connection, "first")
        )
        failure = queue.submit("synthetic.failure", WritePriority.USER, failed)
        user_second = queue.submit(
            "synthetic.second", WritePriority.USER, lambda connection: insert(connection, "second")
        )
        assert cancelled.cancel()
        assert not running.cancel()
        assert not user_first.done()
        with closing(open_connection(database, read_only=True)) as reader:
            assert reader.execute("SELECT name FROM accepted").fetchall() == []
        release.set()
        with pytest.raises(CancelledError):
            cancelled.result(timeout=5)
        with pytest.raises(ValueError, match="合成失败"):
            failure.result(timeout=5)
        assert [
            receipt.result(timeout=5)
            for receipt in (running, user_first, user_second, foreground, backlog)
        ] == ["started", "first", "second", "foreground", "backlog"]
    finally:
        release.set()
        queue.close()
    with closing(open_connection(database, read_only=True)) as reader:
        assert [row[0] for row in reader.execute("SELECT name FROM accepted ORDER BY rowid")] == [
            "started",
            "first",
            "second",
            "foreground",
            "backlog",
        ]


def test_close_drains_accepted_writes_and_rejects_new_work(tmp_path: Path) -> None:
    database = tmp_path / "close.db"
    with closing(open_connection(database)) as connection, connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("CREATE TABLE accepted (name TEXT)")
    started = Event()
    release = Event()
    queue = DatabaseWriteQueue(database)

    def blocked(connection: Connection) -> str:
        connection.execute("INSERT INTO accepted VALUES ('drained')")
        started.set()
        assert release.wait(timeout=5)
        return "drained"

    accepted = queue.submit("synthetic.close", WritePriority.USER, blocked)
    assert started.wait(timeout=5)
    closer = Thread(target=queue.close)
    closer.start()
    assert closer.is_alive()
    release.set()
    closer.join(timeout=5)
    assert not closer.is_alive()
    assert accepted.result(timeout=5) == "drained"
    with pytest.raises(RuntimeError, match="已关闭"):
        queue.submit("synthetic.closed", WritePriority.USER, lambda _connection: None)
    with closing(open_connection(database, read_only=True)) as reader:
        assert [row[0] for row in reader.execute("SELECT name FROM accepted")] == ["drained"]
