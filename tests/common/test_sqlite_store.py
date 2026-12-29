"""SQLite 存储基类的连接、事务和队列契约。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, get_ident

import pytest

from aureus.common import SqliteStoreBase
from aureus.common.sqlite import ReadOnlyConnectionPool, register_read_pool, unregister_read_pool
from aureus.common.write_queue import DatabaseWriteQueue


def test_read_connection_does_not_create_database_and_closes_on_exit(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    store = SqliteStoreBase(path)
    with pytest.raises(sqlite3.OperationalError), store.read_connection():
        pytest.fail("只读连接打开了不存在的数据库")
    assert not path.exists()

    with store.write_tx("test.create") as connection:
        connection.execute("CREATE TABLE items (number INTEGER)")
        connection.execute("INSERT INTO items VALUES (1)")
    with store.read_connection() as reader:
        assert reader.execute("PRAGMA query_only").fetchone()[0] == 1
        assert reader.execute("SELECT number FROM items").fetchone()["number"] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            reader.execute("INSERT INTO items VALUES (2)")
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        reader.execute("SELECT 1")


def test_write_tx_commits_rolls_back_and_refuses_same_database_nesting(tmp_path: Path) -> None:
    store = SqliteStoreBase(tmp_path / "data.sqlite3")
    with store.write_tx("test.create") as connection:
        connection.execute("CREATE TABLE items (number INTEGER)")
    with store.write_tx("test.commit") as connection:
        connection.execute("INSERT INTO items VALUES (1)")
    with (
        pytest.raises(RuntimeError, match="不可嵌套"),
        store.write_tx("test.rollback") as connection,
    ):
        connection.execute("INSERT INTO items VALUES (2)")
        with SqliteStoreBase(store.db_path).write_tx("test.nested"):
            pytest.fail("嵌套事务被执行")
    with store.read_connection() as connection:
        assert [row[0] for row in connection.execute("SELECT number FROM items")] == [1]


def test_queued_writes_run_once_in_a_serial_worker(tmp_path: Path) -> None:
    path = tmp_path / "data.sqlite3"
    queue = DatabaseWriteQueue(path)
    store = SqliteStoreBase(path, write_queue=queue)
    first_started, release_first = Event(), Event()

    def first(connection: sqlite3.Connection) -> int:
        connection.execute("INSERT INTO items VALUES (1)")
        first_started.set()
        assert release_first.wait(5)
        return get_ident()

    def second(connection: sqlite3.Connection) -> int:
        assert connection.execute("SELECT number FROM items").fetchone()[0] == 1
        connection.execute("INSERT INTO items VALUES (2)")
        return get_ident()

    try:
        with store.write_tx("test.create") as connection:
            connection.execute("CREATE TABLE items (number INTEGER)")
        with ThreadPoolExecutor(max_workers=2) as callers:
            first_receipt = callers.submit(store.run_queued_write, "test.first", first)
            try:
                assert first_started.wait(5)
                second_receipt = callers.submit(store.run_queued_write, "test.second", second)
            finally:
                release_first.set()
            assert first_receipt.result(5) == second_receipt.result(5) != get_ident()
        with store.read_connection() as connection:
            assert [
                row[0] for row in connection.execute("SELECT number FROM items ORDER BY number")
            ] == [1, 2]
        with pytest.raises(RuntimeError, match="不可嵌套"):
            store.run_queued_write(
                "test.outer", lambda _: store.run_queued_write("test.inner", lambda _: None)
            )
    finally:
        queue.close()


def test_read_connection_uses_registered_shared_pool(tmp_path: Path) -> None:
    path = tmp_path / "pooled.sqlite3"
    store = SqliteStoreBase(path)
    with store.write_tx("test.create") as connection:
        connection.execute("CREATE TABLE items (number INTEGER)")
        connection.execute("INSERT INTO items VALUES (42)")
    pool = ReadOnlyConnectionPool(path, max_connections=1)
    pool.open()
    register_read_pool(path, pool)
    try:
        with store.read_connection() as first:
            assert first.execute("SELECT number FROM items").fetchone()[0] == 42
        with store.read_connection() as second:
            assert second is first
    finally:
        unregister_read_pool(path, pool)
        pool.close()
