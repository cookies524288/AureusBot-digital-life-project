"""SQLite 只读连接池的租借和进程内生命周期。"""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event

import pytest

from aureus.common.sqlite import (
    SQLITE_CACHE_SIZE_KIB,
    ReadOnlyConnectionPool,
    open_connection,
    read_only_connection,
    register_read_pool,
    unregister_read_pool,
)


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "synthetic.db"
    with closing(open_connection(path)) as connection:
        connection.execute("CREATE TABLE samples (value INTEGER NOT NULL)")
        connection.execute("INSERT INTO samples VALUES (7)")
        connection.commit()
    yield path


def test_pool_reuses_bounded_connections_and_releases_after_errors(database: Path) -> None:
    pool = ReadOnlyConnectionPool(database, max_connections=1)
    pool.open()
    try:
        with pool.connection() as first:
            assert first.execute("SELECT value FROM samples").fetchone()[0] == 7
        assert pool._connection_count == 1
        with (
            pytest.raises(sqlite3.OperationalError, match="no such table"),
            pool.connection() as connection,
        ):
            assert connection is first
            connection.execute("SELECT * FROM missing_table").fetchall()
        assert pool._connection_count == 0
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            first.execute("SELECT 1")
        with pool.connection() as replacement:
            assert replacement.execute("SELECT value FROM samples").fetchone()[0] == 7
        with (
            pool.connection() as readonly,
            pytest.raises(sqlite3.OperationalError, match="readonly"),
        ):
            readonly.execute("INSERT INTO samples VALUES (8)")
    finally:
        pool.close()
    assert pool._connection_count == 0


def test_pool_limits_concurrent_leases_and_close_waits_for_return(database: Path) -> None:
    pool = ReadOnlyConnectionPool(database, max_connections=1)
    pool.open()
    leased = Event()
    release = Event()
    waiting = Event()
    close_started = Event()
    second_complete = Event()
    close_complete = Event()

    def first_reader() -> None:
        with pool.connection() as connection:
            connection.execute("SELECT value FROM samples").fetchone()
            leased.set()
            assert release.wait(2)

    def second_reader() -> None:
        waiting.set()
        with pool.connection() as connection:
            connection.execute("SELECT value FROM samples").fetchone()
        second_complete.set()

    def close_pool() -> None:
        with pool._condition:
            close_started.set()
            pool.close()
        close_complete.set()

    with ThreadPoolExecutor(max_workers=3) as executor:
        first = executor.submit(first_reader)
        assert leased.wait(2)
        second = executor.submit(second_reader)
        assert waiting.wait(2)
        assert pool._connection_count == 1
        assert not second_complete.is_set()
        closer = executor.submit(close_pool)
        assert close_started.wait(2)
        assert not close_complete.is_set()
        release.set()
        first.result(timeout=2)
        with pytest.raises(RuntimeError, match="还没有打开"):
            second.result(timeout=2)
        closer.result(timeout=2)
    assert close_complete.is_set()
    assert pool._connection_count == 0
    with pytest.raises(RuntimeError, match="还没有打开"), pool.connection():
        pass


def test_closing_pool_does_not_affect_another_data_root(database: Path, tmp_path: Path) -> None:
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_path = other_root / database.name
    with closing(open_connection(other_path)) as connection:
        connection.execute("CREATE TABLE samples (value INTEGER NOT NULL)")
        connection.execute("INSERT INTO samples VALUES (11)")
        connection.commit()
    first = ReadOnlyConnectionPool(database, max_connections=1)
    second = ReadOnlyConnectionPool(other_path, max_connections=1)
    first.open()
    second.open()
    try:
        with first.connection() as connection:
            assert connection.execute("SELECT value FROM samples").fetchone()[0] == 7
        with second.connection() as connection:
            assert connection.execute("SELECT value FROM samples").fetchone()[0] == 11
        first.close()
        with second.connection() as reused:
            assert reused is connection
            assert reused.execute("SELECT value FROM samples").fetchone()[0] == 11
        first.open()
        with first.connection() as connection:
            assert connection.execute("SELECT value FROM samples").fetchone()[0] == 7
        assert second._connection_count == 1
    finally:
        first.close()
        second.close()


def test_open_connection_sets_warm_cache_temp_store_and_query_only(database: Path) -> None:
    with closing(open_connection(database)) as writer:
        assert writer.execute("PRAGMA cache_size").fetchone()[0] == SQLITE_CACHE_SIZE_KIB
        assert writer.execute("PRAGMA temp_store").fetchone()[0] == 2  # MEMORY
        assert writer.execute("PRAGMA query_only").fetchone()[0] == 0
    with closing(open_connection(database, read_only=True)) as reader:
        assert reader.execute("PRAGMA cache_size").fetchone()[0] == SQLITE_CACHE_SIZE_KIB
        assert reader.execute("PRAGMA temp_store").fetchone()[0] == 2
        assert reader.execute("PRAGMA query_only").fetchone()[0] == 1


def test_shared_read_pool_registry_reuses_and_falls_back(database: Path) -> None:
    pool = ReadOnlyConnectionPool(database, max_connections=1)
    pool.open()
    register_read_pool(database, pool)
    try:
        with read_only_connection(database) as first:
            assert first.execute("SELECT value FROM samples").fetchone()[0] == 7
        with read_only_connection(database) as second:
            assert second is first
    finally:
        unregister_read_pool(database, pool)
        pool.close()

    with read_only_connection(database) as fallback:
        assert fallback.execute("SELECT value FROM samples").fetchone()[0] == 7
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        fallback.execute("SELECT 1")
