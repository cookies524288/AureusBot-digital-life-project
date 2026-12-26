"""SQLite 存储共用的连接与事务入口（D312）。"""

from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from sqlite3 import Connection

from aureus.common.sqlite import (
    ensure_not_in_write_transaction,
    read_only_connection,
    write_transaction,
)
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority


class SqliteStoreBase:
    """复用 SQLite 的只读连接、写门闩以及同库写队列。"""

    def __init__(self, db_path: Path, *, write_queue: DatabaseWriteQueue | None = None) -> None:
        self.db_path = db_path.resolve()
        if write_queue is not None and write_queue.database != self.db_path:
            raise ValueError("SQLite 存储与写队列必须使用同一个数据库。")
        self._write_queue = write_queue

    @contextmanager
    def read_connection(self) -> Iterator[Connection]:
        """Borrow a shared read-only connection, or open a transient reader."""
        with read_only_connection(self.db_path) as connection:
            yield connection

    @contextmanager
    def write_tx(self, operation: str) -> Iterator[Connection]:
        """在当前线程执行一次持有同库写门闩的原子事务。"""
        if not operation.strip():
            raise ValueError("SQLite 写入操作名不能为空。")
        with write_transaction(self.db_path, operation=operation) as connection:
            yield connection

    def _submit_write[Result](
        self,
        operation: str,
        priority: WritePriority,
        fn: Callable[[Connection], Result],
        *,
        after_commit: Callable[[Result], None] | None = None,
    ) -> Future[Result]:
        """返回队列回执，异步调用方可直接等待并保留原有取消语义。"""
        if not operation.strip():
            raise ValueError("SQLite 写入操作名不能为空。")
        if self._write_queue is None:
            raise RuntimeError("SQLite 存储没有配置写队列。")
        return self._write_queue.submit(operation, priority, fn, after_commit=after_commit)

    def run_queued_write[Result](
        self,
        operation: str,
        fn: Callable[[Connection], Result],
        *,
        priority: WritePriority = WritePriority.FOREGROUND,
    ) -> Result:
        """Run directly without a queue, otherwise await one receipt at the requested priority."""
        if self._write_queue is None:
            with self.write_tx(operation) as connection:
                return fn(connection)
        ensure_not_in_write_transaction(self.db_path, operation)
        if self._write_queue.is_worker_thread():
            raise RuntimeError("SQLite 写队列不能等待自身完成写入。")
        return self._submit_write(operation, priority, fn).result()
