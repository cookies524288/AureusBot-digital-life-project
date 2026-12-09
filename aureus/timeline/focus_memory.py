"""精选工作记忆与行为轨迹的追加存储。"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict

from aureus.common.sqlite import open_connection, write_transaction


class FocusMemoryItemRow(TypedDict):
    """数据库中的精选消息入池记录。"""
    record_id: int
    source: str
    why: str
    scope_label: str
    created_at: str


class FocusActivityRow(TypedDict):
    """数据库中的自身行为轨迹记录。"""
    id: int
    timestamp: str
    kind: str
    summary: str
    scope_label: str | None


class FocusSummaryRow(TypedDict):
    """时间线中的精选工作记忆摘要记录。"""
    id: int
    timestamp: str
    content: str
    metadata: str


class FocusMemoryStore:
    """通过独立 SQLite 表保存选择结果，不改变只追加时间线。"""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def open(self) -> None:
        """创建独立精选记忆表。"""
        with write_transaction(self.database_path, operation="focus_memory.schema") as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS working_memory_focus_items (
                    record_id INTEGER PRIMARY KEY, source TEXT NOT NULL,
                    why TEXT NOT NULL, scope_label TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL)"""
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS working_memory_focus_archive "
                "(record_id INTEGER PRIMARY KEY, summary_id INTEGER NOT NULL)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS working_memory_focus_seen (
                    record_id INTEGER PRIMARY KEY, seen_at TEXT NOT NULL)"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS working_memory_activity_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
                    kind TEXT NOT NULL, summary TEXT NOT NULL,
                    scope_label TEXT)"""
            )

    def _connection(self) -> sqlite3.Connection:
        return open_connection(self.database_path)

    def unseen(self, record_ids: list[int]) -> list[int]:
        """筛出尚未交给 focus 审阅的编号。"""
        if not record_ids:
            return []
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT CAST(value AS INTEGER) FROM json_each(?) "
                "WHERE CAST(value AS INTEGER) NOT IN "
                "(SELECT record_id FROM working_memory_focus_seen)",
                (json.dumps(record_ids),),
            )
            return [int(row[0]) for row in rows]

    def mark_seen(self, record_ids: list[int], now: datetime) -> None:
        """标记编号已经审阅。"""
        with write_transaction(self.database_path, operation="focus_memory.seen") as connection:
            self._mark_seen(connection, record_ids, now.isoformat())

    @staticmethod
    def _mark_seen(connection: sqlite3.Connection, record_ids: list[int], now: str) -> None:
        connection.executemany(
            "INSERT OR IGNORE INTO working_memory_focus_seen VALUES (?, ?)",
            [(record_id, now) for record_id in record_ids],
        )

    def add_items(
        self,
        items: list[tuple[int, str]],
        *,
        source: str,
        scope_label: str,
        now: datetime,
        seen_ids: list[int] | None = None,
    ) -> None:
        """按原始编号幂等写入精选消息与审阅状态。"""
        with write_transaction(self.database_path, operation="focus_memory.items") as connection:
            timestamp = now.isoformat()
            connection.executemany(
                "INSERT OR IGNORE INTO working_memory_focus_items VALUES (?, ?, ?, ?, ?)",
                [
                    (record_id, source, why[:32], scope_label, timestamp)
                    for record_id, why in items
                ],
            )
            if seen_ids:
                self._mark_seen(connection, seen_ids, timestamp)

    def add_activity(
        self,
        kind: Literal["tool", "navigation", "state"],
        summary: str,
        *,
        scope_label: str | None,
        now: datetime,
    ) -> None:
        """追加自身工具、导航或状态活动。"""
        with write_transaction(self.database_path, operation="focus_memory.activity") as connection:
            connection.execute(
                "INSERT INTO working_memory_activity_log(timestamp, kind, summary, scope_label) "
                "VALUES (?, ?, ?, ?)",
                (now.isoformat(), kind, summary, scope_label),
            )

    def items(self, limit: int = 100, *, oldest_first: bool = False) -> list[FocusMemoryItemRow]:
        """读取未压缩的精选条目，按原文编号从早到晚返回。"""
        order = "ASC" if oldest_first else "DESC"
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT item.record_id, item.source, item.why, item.scope_label, item.created_at "
                "FROM working_memory_focus_items AS item "
                "LEFT JOIN working_memory_focus_archive AS archive "
                "ON archive.record_id = item.record_id "
                f"WHERE archive.record_id IS NULL ORDER BY item.record_id {order} LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            FocusMemoryItemRow(
                record_id=int(row["record_id"]),
                source=str(row["source"]),
                why=str(row["why"]),
                scope_label=str(row["scope_label"]),
                created_at=str(row["created_at"]),
            )
            for row in (rows if oldest_first else reversed(rows))
        ]

    def activities(self, limit: int = 15) -> list[FocusActivityRow]:
        """读取最近活动并按发生时间升序返回。"""
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT id, timestamp, kind, summary, scope_label "
                "FROM working_memory_activity_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            FocusActivityRow(
                id=int(row["id"]),
                timestamp=str(row["timestamp"]),
                kind=str(row["kind"]),
                summary=str(row["summary"]),
                scope_label=row["scope_label"],
            )
            for row in reversed(rows)
        ]

    def summaries(self) -> list[FocusSummaryRow]:
        """读取精选工作记忆滚动摘要。"""
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT id, timestamp, content, metadata FROM timeline "
                "WHERE event_type='working_memory_summary' "
                "AND json_extract(metadata, '$.source')='focus' "
                "ORDER BY id DESC LIMIT 20"
            ).fetchall()
        return [
            FocusSummaryRow(
                id=int(row["id"]),
                timestamp=str(row["timestamp"]),
                content=str(row["content"]),
                metadata=str(row["metadata"]),
            )
            for row in reversed(rows)
        ]

    def archive_items(self, record_ids: list[int], summary_id: int) -> None:
        """将本批已压缩的原文编号关联到摘要。"""
        with write_transaction(self.database_path, operation="focus_memory.compact") as connection:
            self._archive(connection, record_ids, summary_id)

    def archive_for_appended_summary(
        self, connection: sqlite3.Connection, record_ids: list[int]
    ) -> None:
        """在时间线刚追加摘要的事务内归档该批原文。"""
        summary_id = connection.execute("SELECT last_insert_rowid()").fetchone()[0]
        self._archive(connection, record_ids, summary_id)

    @staticmethod
    def _archive(
        connection: sqlite3.Connection, record_ids: list[int], summary_id: int
    ) -> None:
        connection.executemany(
            "INSERT OR IGNORE INTO working_memory_focus_archive VALUES (?, ?)",
            [(record_id, summary_id) for record_id in record_ids],
        )
