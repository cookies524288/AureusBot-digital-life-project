"""用临时 WAL 库验证专用写队列的顺序、取消和回滚。"""

from concurrent.futures import CancelledError
from contextlib import closing
from logging import ERROR, WARNING
from pathlib import Path
from sqlite3 import Connection
from threading import Event, Thread

import pytest

from aureus.common import sqlite as sqlite_support
from aureus.common import write_queue as write_queue_support
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    open_connection,
    remove_write_timing_observer,
)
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


def test_queue_timing_separates_wait_from_sqlite_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    database = tmp_path / "timing.db"
    with closing(open_connection(database)) as connection, connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("CREATE TABLE accepted (name TEXT)")

    now = 0.0
    monkeypatch.setattr(write_queue_support, "monotonic", lambda: now)
    monkeypatch.setattr(sqlite_support, "monotonic", lambda: now)
    preparing = Event()
    release = Event()

    def open_for_write(
        path: Path, *, busy_timeout: float | None = None, create: bool = True
    ) -> Connection:
        nonlocal now
        now += 0.5
        if not preparing.is_set():
            preparing.set()
            assert release.wait(timeout=5)
        return open_connection(path, busy_timeout=busy_timeout, create=create)

    monkeypatch.setattr(sqlite_support, "open_connection", open_for_write)
    timings: list[WriteTiming] = []
    observer = timings.append

    def short_write(connection: Connection) -> str:
        nonlocal now
        connection.execute("INSERT INTO accepted VALUES ('short')")
        now += 0.25
        return "short"

    def long_failure(connection: Connection) -> None:
        nonlocal now
        connection.execute("INSERT INTO accepted VALUES ('rolled back')")
        now += 0.375
        raise ValueError("合成长事务失败")

    queue = DatabaseWriteQueue(database)
    add_write_timing_observer(observer)
    try:
        blocker = queue.submit("synthetic.preparing", WritePriority.BACKGROUND, lambda _: None)
        assert preparing.wait(timeout=5)
        short = queue.submit("synthetic.long_queue_wait", WritePriority.USER, short_write)
        now += 2.0
        release.set()
        assert blocker.result(timeout=5) is None
        assert short.result(timeout=5) == "short"
        failure = queue.submit("synthetic.long_hold", WritePriority.USER, long_failure)
        with pytest.raises(ValueError, match="合成长事务失败"):
            failure.result(timeout=5)
    finally:
        release.set()
        queue.close()
        remove_write_timing_observer(observer)

    assert [
        (timing.queue_waited_seconds, timing.waited_seconds, timing.held_seconds, timing.result)
        for timing in timings
    ] == [
        (0.0, 0.0, 0.0, "committed"),
        (2.0, 0.0, 0.25, "committed"),
        (0.0, 0.0, 0.375, "error"),
    ]
    assert all(timing.queued for timing in timings)
    assert [timing.phases for timing in timings] == [
        sqlite_support.WritePhases(0, 0, 0, 0, 0),
        sqlite_support.WritePhases(0, 0, 0.25, 0, 0),
        sqlite_support.WritePhases(0, 0, 0.375, 0, 0),
    ]
    assert [
        (record.levelno, record.getMessage().split("operation=")[1].split()[0])
        for record in caplog.records
        if record.name == sqlite_support.__name__
    ] == [(WARNING, "synthetic.long_queue_wait"), (ERROR, "synthetic.long_hold")]
    with closing(open_connection(database, read_only=True)) as reader:
        assert [row[0] for row in reader.execute("SELECT name FROM accepted")] == ["short"]


def test_write_queue_reuses_persistent_connection_and_reopens_on_sqlite_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "persistent.db"
    with closing(open_connection(database)) as connection, connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("CREATE TABLE accepted (name TEXT)")

    opened_connections: list[Connection] = []
    real_open = open_connection

    def tracked_open(
        path: Path, *, busy_timeout: float | None = None, create: bool = True
    ) -> Connection:
        conn = real_open(path, busy_timeout=busy_timeout, create=create)
        opened_connections.append(conn)
        return conn

    monkeypatch.setattr(sqlite_support, "open_connection", tracked_open)
    queue = DatabaseWriteQueue(database)
    try:
        queue.submit(
            "synthetic.first",
            WritePriority.USER,
            lambda conn: conn.execute("INSERT INTO accepted VALUES ('a')"),
        ).result(timeout=5)
        queue.submit(
            "synthetic.second",
            WritePriority.USER,
            lambda conn: conn.execute("INSERT INTO accepted VALUES ('b')"),
        ).result(timeout=5)
        assert len(opened_connections) == 1

        def broken_sql(conn: Connection) -> None:
            conn.execute("INSERT INTO missing_table VALUES ('x')")

        import sqlite3

        with pytest.raises(sqlite3.OperationalError):
            queue.submit("synthetic.sql_error", WritePriority.USER, broken_sql).result(timeout=5)

        queue.submit(
            "synthetic.third",
            WritePriority.USER,
            lambda conn: conn.execute("INSERT INTO accepted VALUES ('c')"),
        ).result(timeout=5)
        assert len(opened_connections) == 2
        assert opened_connections[1] is not opened_connections[0]
    finally:
        queue.close()

    import sqlite3

    for conn in opened_connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            conn.execute("SELECT 1")
    with closing(open_connection(database, read_only=True)) as reader:
        assert [row[0] for row in reader.execute("SELECT name FROM accepted ORDER BY rowid")] == [
            "a",
            "b",
            "c",
        ]
