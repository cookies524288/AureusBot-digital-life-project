"""数据库导出和迁移阶段共用的进程间锁。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout


class DatabaseOperationBusyError(RuntimeError):
    """数据库正在由另一个操作导出或升级。"""


@contextmanager
def database_operation_lock(database_file: Path) -> Iterator[None]:
    """立即取得数据库操作锁，离开阶段时释放。"""
    lock_file = database_file.with_name(f".{database_file.name}.operation.lock")
    try:
        acquired = FileLock(lock_file).acquire(timeout=0)
    except Timeout as error:
        raise DatabaseOperationBusyError("数据库正忙，正在导出或升级，请稍后重试。") from error
    with acquired:
        yield
