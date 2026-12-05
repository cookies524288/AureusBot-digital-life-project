"""单个数据库的事务队列：按优先级挑选尚未开始的写入（D245）。"""

from collections.abc import Callable
from concurrent.futures import Future
from enum import IntEnum
from itertools import count
from pathlib import Path
from queue import PriorityQueue
from sqlite3 import Connection
from threading import Lock, Thread, current_thread
from time import monotonic

from aureus.common.sqlite import write_transaction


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
        self._worker = Thread(target=self._run, name="aureus-db-writes")
        self._worker.start()

    @property
    def database(self) -> Path:
        """此队列接受写入的数据库路径。"""
        return self._database

    def is_worker_thread(self) -> bool:
        """回调可用它避免等待同一个写线程。"""
        return current_thread() is self._worker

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
        receipt: Future[Result] = Future()

        def write() -> None:
            if not receipt.set_running_or_notify_cancel():
                return
            try:
                with write_transaction(
                    self._database,
                    operation=operation,
                    queue_waited_seconds=monotonic() - queued_at,
                ) as connection:
                    result = change(connection)
                if after_commit is not None:
                    after_commit(result)
            except BaseException as error:
                receipt.set_exception(error)
            else:
                receipt.set_result(result)

        with self._lock:
            if self._closed:
                raise RuntimeError("数据库写队列已关闭。")
            queued_at = monotonic()
            self._pending.put((priority, next(self._order), write))
        return receipt

    def close(self) -> None:
        """停止接单，等所有已接纳且未取消的事务结束。"""
        with self._lock:
            if not self._closed:
                self._closed = True
                self._pending.put((WritePriority.BACKGROUND + 1, next(self._order), None))
        self._worker.join()

    def _run(self) -> None:
        while True:
            _, _, write = self._pending.get()
            if write is None:
                return
            write()
