"""单个数据库的事务队列：按优先级挑选尚未开始的写入（D245）。"""

import contextlib
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import replace
from enum import IntEnum
from itertools import count
from pathlib import Path
from queue import PriorityQueue
from sqlite3 import Connection
from sqlite3 import Error as SqliteError
from threading import Lock, Thread, current_thread
from time import monotonic

from aureus.common import sqlite as _sqlite
from aureus.common.sqlite import WriteTiming, ensure_not_in_write_transaction, write_transaction


class WritePriority(IntEnum):
    """队列等待者的顺序，不抢占已经开始的工作。"""

    USER = 0
    FOREGROUND = 1
    BACKGROUND = 2


class DatabaseWriteQueue:
    """专用线程执行本库事务；未迁移的写者仍通过同库门闩互斥。"""

    def __init__(self, database: Path) -> None:
        self._database = database.resolve()
        self._pending: PriorityQueue[tuple[int, int, Callable[[], None] | None]] = PriorityQueue()
        self._order = count()
        self._lock = Lock()
        self._closed = False
        self._submitted: dict[int, float] = {}
        self._connection: Connection | None = None
        self._opened_before = False
        self._worker = Thread(target=self._run, name="aureus-db-writes")
        self._worker.start()

    @property
    def database(self) -> Path:
        """此队列接受写入的数据库路径。"""
        return self._database

    def is_worker_thread(self) -> bool:
        """回调可用它避免等待同一个写线程。"""
        return current_thread() is self._worker

    def pending_snapshot(self) -> tuple[int, float | None]:
        """Return outstanding receipts (including the active one) and oldest age in seconds."""
        with self._lock:
            if not self._submitted:
                return 0, None
            return len(self._submitted), monotonic() - min(self._submitted.values())

    def submit[Result](
        self,
        operation: str,
        priority: WritePriority,
        change: Callable[[Connection], Result],
        *,
        after_commit: Callable[[Result], None] | None = None,
    ) -> Future[Result]:
        """入队并返回回执；只有尚未开始时，回执才可取消事务。

        提交后回调在同一写线程执行，下一项事务开始前完成。
        """
        queued_at = monotonic()
        ensure_not_in_write_transaction(self._database, operation)
        if self.is_worker_thread():
            raise RuntimeError("SQLite 写队列不能等待自身完成写入。")
        receipt: Future[Result] = Future()

        def settled(done: Future[Result]) -> None:
            with self._lock:
                del self._submitted[order]
            if done.cancelled() and _sqlite._write_timing_observers:
                # A cancelled item might stay in the heap until a much later pickup.
                _sqlite._notify_write_timing(
                    WriteTiming(
                        operation,
                        self._database,
                        0.0,
                        0.0,
                        "cancelled",
                        queued=True,
                        priority=int(priority),
                    ),
                    queued_at,
                    monotonic(),
                )

        def execute() -> Result:
            picked_up = monotonic()
            waited = picked_up - queued_at
            mode = (
                "reuse"
                if self._connection is not None
                else ("reopen" if self._opened_before else "cold")
            )
            samples: list[WriteTiming] = []
            ready: float | None = None
            success = False
            try:
                connection = self._ensure_connection()
                ready = monotonic()
                with write_transaction(
                    self._database,
                    operation=operation,
                    queue_waited_seconds=waited,
                    connection=connection,
                    _capture_timing=samples.append,
                ) as active_connection:
                    result = change(active_connection)
                if after_commit is not None:
                    after_commit(result)
                success = True
                return result
            except SqliteError:
                self._discard_connection()
                raise
            finally:
                if _sqlite._write_timing_observers:
                    completed = monotonic()
                    sample = (
                        samples[0]
                        if samples
                        else WriteTiming(
                            operation,
                            self._database,
                            0.0,
                            0.0,
                            "setup_error" if ready is None else "error",
                            waited,
                            queued=True,
                        )
                    )
                    callback_failed = sample.result == "committed" and not success
                    _sqlite._notify_write_timing(
                        replace(
                            sample,
                            priority=int(priority),
                            setup_seconds=(ready if ready is not None else completed) - picked_up,
                            connection_mode=mode,
                            caller_result="callback_error" if callback_failed else sample.result,
                        ),
                        queued_at,
                        completed,
                    )

        def write() -> None:
            if not receipt.set_running_or_notify_cancel():
                return
            try:
                result = execute()
            except BaseException as error:
                receipt.set_exception(error)
            else:
                receipt.set_result(result)

        with self._lock:
            if self._closed:
                raise RuntimeError("数据库写队列已关闭。")
            order = next(self._order)
            self._submitted[order] = queued_at
            receipt.add_done_callback(settled)
            self._pending.put((priority, order, write))
        return receipt

    def close(self) -> None:
        """停止接单，等所有已接纳且未取消的事务结束。"""
        ensure_not_in_write_transaction(self._database, "queue.close")
        if self.is_worker_thread():
            raise RuntimeError("SQLite 写队列不能等待自身关闭。")
        with self._lock:
            if not self._closed:
                self._closed = True
                self._pending.put((WritePriority.BACKGROUND + 1, next(self._order), None))
        self._worker.join()

    def _ensure_connection(self) -> Connection:
        """Reuse a single worker-owned writable connection across queued transactions."""
        if self._connection is None:
            self._connection = _sqlite.open_connection(self._database)
            self._opened_before = True
        return self._connection

    def _discard_connection(self) -> None:
        if self._connection is not None:
            with contextlib.suppress(Exception):
                self._connection.close()
            self._connection = None

    def _run(self) -> None:
        try:
            while True:
                _, _, write = self._pending.get()
                if write is None:
                    return
                write()
        finally:
            self._discard_connection()
