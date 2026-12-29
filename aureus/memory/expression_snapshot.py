"""记忆：复用当前表达空间已经解码的活动版本（D359）。"""

import json
from array import array
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from sqlite3 import Connection
from threading import Lock

from aureus.common.sqlite import open_connection

type Rows = dict[str, tuple[str, str, int, int]]
type Snapshot = dict[str, tuple[str, array[float], int]]


def read_active_version(connection: Connection, space: str) -> int | None:
    """读取当前空间发布的活动版本。"""
    row = connection.execute(
        "SELECT version FROM expression_runtime_active_versions WHERE space = ?",
        (space,),
    ).fetchone()
    return None if row is None else row["version"]


def read_generation(connection: Connection, space: str) -> int:
    """读取发布代号；旧库没有代号时视为 0（D210）。"""
    row = connection.execute(
        "SELECT generation FROM expression_runtime_generations WHERE space = ?", (space,)
    ).fetchone()
    return 0 if row is None else row["generation"]


class ExpressionSnapshotCache:
    """每次在同一只读事务确认活动版本和发布代号，只保存最近一个空间。"""

    def __init__(self) -> None:
        self._lock = Lock()
        self._key: tuple[str, int | None, int] | None = None
        self._vectors: Snapshot = {}

    def read(
        self,
        path: Path,
        space: str,
        read_rows: Callable[[Connection, str, int | None], Rows],
    ) -> Snapshot:
        """复用键仍匹配的快照，版本变化后原子替换。"""
        with self._lock, closing(open_connection(path, read_only=True)) as connection:
            connection.execute("BEGIN")
            version = read_active_version(connection, space)
            key = space, version, read_generation(connection, space)
            if key != self._key:
                rows = read_rows(connection, space, version)
                self._vectors = {
                    entry_key: (mark, array("d", json.loads(encoded)), cluster)
                    for entry_key, (mark, encoded, _, cluster) in rows.items()
                }
                self._key = key
            return self._vectors
