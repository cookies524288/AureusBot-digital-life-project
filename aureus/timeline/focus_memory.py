"""精选工作记忆与行为轨迹的追加存储。"""

import json
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Literal, NotRequired, TypedDict, TypeVar

from aureus.common.sqlite import open_connection, write_transaction

# D440/D500: only verified activity and receipt-linked attempts can reach later contexts.
TOOL_PROJECTION = "tool_v1"
LINKED_TOOL = "tool_v2"
ActivityKind = Literal["tool_v1", "monologue", "navigation", "action"]
FocusSourceKind = Literal["timeline", "inbox"]
FocusItemKey = tuple[FocusSourceKind, int]
_KeyT = TypeVar("_KeyT", int, FocusItemKey)


def _key(value: FocusItemKey | int) -> FocusItemKey:
    return value if isinstance(value, tuple) else ("timeline", value)


FOCUS_ITEM_COLUMNS = {
    "working_memory_focus_items": (
        "source TEXT NOT NULL, why TEXT NOT NULL, scope_label TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL"
    ),
    "working_memory_focus_seen": "seen_at TEXT NOT NULL",
    "working_memory_focus_archive": "summary_id INTEGER NOT NULL",
}
FOCUS_SOURCE_TABLES = {
    table: (
        f"CREATE TABLE {table} (source_kind TEXT NOT NULL DEFAULT 'timeline', "
        f"record_id INTEGER NOT NULL, {columns}, PRIMARY KEY (source_kind, record_id))"
    )
    for table, columns in FOCUS_ITEM_COLUMNS.items()
}


class FocusMemoryItemRow(TypedDict):
    """数据库中的精选消息入池记录。"""

    record_id: int
    source_kind: FocusSourceKind
    source: str
    why: str
    scope_label: str
    created_at: str


def focus_item_key(item: FocusMemoryItemRow) -> FocusItemKey:
    """取得已入池原件的完整编号。"""
    return item["source_kind"], item["record_id"]


class FocusActivityRow(TypedDict):
    """数据库中的自身行为轨迹记录。"""

    id: int
    timestamp: str
    kind: str
    summary: str
    scope_label: str | None
    receipt_id: NotRequired[int]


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
        self.generation = 0

    def open(self) -> None:
        """创建独立精选记忆表。"""
        with write_transaction(self.database_path, operation="focus_memory.schema") as connection:
            for statement in FOCUS_SOURCE_TABLES.values():
                connection.execute(
                    statement.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ")
                )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS working_memory_activity_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
                    kind TEXT NOT NULL, summary TEXT NOT NULL,
                    scope_label TEXT)"""
            )

    def _connection(self) -> sqlite3.Connection:
        return open_connection(self.database_path)

    def unseen(self, keys: Sequence[_KeyT]) -> list[_KeyT]:
        """筛出尚未交给 focus 审阅的编号。"""
        if not keys:
            return []
        normalized = [_key(key) for key in keys]
        with closing(self._connection()) as connection:
            seen = {
                (str(row["source_kind"]), int(row["record_id"]))
                for row in connection.execute(
                    "SELECT source_kind, record_id FROM working_memory_focus_seen "
                    "WHERE (source_kind, record_id) IN (SELECT json_extract(value, '$[0]'), "
                    "json_extract(value, '$[1]') FROM json_each(?))",
                    (json.dumps(normalized),),
                )
            }
        return [
            key
            for key, normalized_key in zip(keys, normalized, strict=True)
            if normalized_key not in seen
        ]

    def mark_seen(self, keys: Sequence[FocusItemKey | int], now: datetime) -> None:
        """标记编号已经审阅。"""
        with write_transaction(self.database_path, operation="focus_memory.seen") as connection:
            self._mark_seen(connection, [_key(key) for key in keys], now.isoformat())

    @staticmethod
    def _mark_seen(connection: sqlite3.Connection, keys: list[FocusItemKey], now: str) -> None:
        connection.executemany(
            "INSERT OR IGNORE INTO working_memory_focus_seen VALUES (?, ?, ?)",
            [(kind, record_id, now) for kind, record_id in keys],
        )

    def add_items(
        self,
        items: Sequence[tuple[FocusItemKey | int, str]],
        *,
        source: str,
        scope_label: str,
        now: datetime,
        seen_ids: Sequence[FocusItemKey | int] | None = None,
        generation: int | None = None,
        current: Callable[[], bool] | None = None,
        eligible: Callable[[sqlite3.Connection, FocusItemKey], bool] | None = None,
    ) -> None:
        """按原始编号幂等写入精选消息与审阅状态。"""
        with write_transaction(self.database_path, operation="focus_memory.items") as connection:
            self.add_items_in_transaction(
                connection,
                items,
                source=source,
                scope_label=scope_label,
                now=now,
                seen_ids=seen_ids,
                generation=generation,
                current=current,
                eligible=eligible,
            )

    def add_items_in_transaction(
        self,
        connection: sqlite3.Connection,
        items: Sequence[tuple[FocusItemKey | int, str]],
        *,
        source: str,
        scope_label: str,
        now: datetime,
        seen_ids: Sequence[FocusItemKey | int] | None = None,
        generation: int | None = None,
        current: Callable[[], bool] | None = None,
        eligible: Callable[[sqlite3.Connection, FocusItemKey], bool] | None = None,
    ) -> None:
        """Keep exact receipt IDs and their admission in one owner transaction."""
        # A cancelled page review can still be waiting for the SQLite writer (D433).
        if generation is not None and generation != self.generation:
            return
        if current is not None and not current():
            return
        timestamp = now.isoformat()
        connection.executemany(
            "INSERT OR IGNORE INTO working_memory_focus_items VALUES (?, ?, ?, ?, ?, ?)",
            [
                (*_key(key), source, why[:32], scope_label, timestamp)
                for key, why in items
                if eligible is None or eligible(connection, _key(key))
            ],
        )
        if seen_ids:
            self._mark_seen(connection, [_key(key) for key in seen_ids], timestamp)

    @staticmethod
    def clear_active(connection: sqlite3.Connection) -> None:
        """Drop pending selections, preserving seen markers and summary evidence."""
        connection.execute(
            """DELETE FROM working_memory_focus_items AS item WHERE NOT EXISTS (
                SELECT 1 FROM working_memory_focus_archive AS archive
                WHERE archive.source_kind = item.source_kind AND archive.record_id = item.record_id
            )"""
        )

    def add_activity(
        self,
        kind: ActivityKind,
        summary: str,
        *,
        scope_label: str | None,
        now: datetime,
        receipt_id: int | None = None,
    ) -> None:
        """Append a tool call, inner monologue, navigation, or action entry."""
        with write_transaction(self.database_path, operation="focus_memory.activity") as connection:
            self.add_activity_in_transaction(
                connection, kind, summary, scope_label=scope_label, now=now, receipt_id=receipt_id
            )

    @staticmethod
    def add_activity_in_transaction(
        connection: sqlite3.Connection,
        kind: ActivityKind,
        summary: str,
        *,
        scope_label: str | None,
        now: datetime,
        receipt_id: int | None = None,
    ) -> None:
        """Keep the safe attempt and exact optional receipt in the same commit."""
        if receipt_id is not None:
            if kind != TOOL_PROJECTION or type(receipt_id) is not int or receipt_id <= 0:
                raise ValueError("行动引用无效")
            summary = json.dumps(
                {"version": 2, "text": summary, "receipt_id": receipt_id}, ensure_ascii=False
            )
        connection.execute(
            "INSERT INTO working_memory_activity_log(timestamp, kind, summary, scope_label) "
            "VALUES (?, ?, ?, ?)",
            (now.isoformat(), LINKED_TOOL if receipt_id else kind, summary, scope_label),
        )

    def is_pending(self, key: FocusItemKey) -> bool:
        """Authorize a selected original by its full source key, excluding archived items."""
        with closing(self._connection()) as connection:
            return (
                connection.execute(
                    "SELECT 1 FROM working_memory_focus_items AS item "
                    "LEFT JOIN working_memory_focus_archive archive USING(source_kind,record_id) "
                    "WHERE item.source_kind=? AND item.record_id=? AND archive.record_id IS NULL",
                    key,
                ).fetchone()
                is not None
            )

    def items(
        self,
        limit: int = 100,
        *,
        oldest_first: bool = False,
        before: FocusMemoryItemRow | None = None,
    ) -> list[FocusMemoryItemRow]:
        """读取未压缩的精选条目，按入池时间从早到晚返回。"""
        order = "ASC" if oldest_first else "DESC"
        cursor = ""
        parameters: tuple[object, ...] = ()
        if before is not None:
            cursor = "AND (item.created_at, item.record_id, item.source_kind) < (?, ?, ?) "
            parameters = (before["created_at"], before["record_id"], before["source_kind"])
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT item.source_kind, item.record_id, item.source, item.why, "
                "item.scope_label, item.created_at "
                "FROM working_memory_focus_items AS item "
                "LEFT JOIN working_memory_focus_archive AS archive "
                "ON archive.source_kind = item.source_kind AND archive.record_id = item.record_id "
                f"WHERE archive.record_id IS NULL {cursor}ORDER BY item.created_at {order}, "
                f"item.record_id {order}, item.source_kind {order} LIMIT ?",
                (*parameters, limit),
            ).fetchall()
        return [
            FocusMemoryItemRow(
                record_id=int(row["record_id"]),
                source_kind="inbox" if row["source_kind"] == "inbox" else "timeline",
                source=str(row["source"]),
                why=str(row["why"]),
                scope_label=str(row["scope_label"]),
                created_at=str(row["created_at"]),
            )
            for row in (rows if oldest_first else reversed(rows))
        ]

    def activities(
        self, limit: int = 10, *, ids: Sequence[int] | None = None
    ) -> list[FocusActivityRow]:
        """Apply D440 before the retention limit. Unverified copies stay in the archive."""
        with closing(self._connection()) as connection:
            return self.read_activities(connection, limit, ids=ids)

    @staticmethod
    def read_activities(
        connection: sqlite3.Connection, limit: int = 10, *, ids: Sequence[int] | None = None
    ) -> list[FocusActivityRow]:
        """Use identical safety and receipt checks when sealing the frozen batch."""
        subset = "" if ids is None else "AND id IN (SELECT value FROM json_each(?))"
        bounds = (limit,) if ids is None else (json.dumps(list(ids)), len(ids))
        rows = connection.execute(
            "SELECT id, timestamp, kind, summary, scope_label "
            "FROM working_memory_activity_log "
            "WHERE kind IN (?, ?, 'monologue', 'navigation', 'action') "
            f"{subset} ORDER BY id DESC LIMIT ?",
            (TOOL_PROJECTION, LINKED_TOOL, *bounds),
        ).fetchall()
        activities: list[FocusActivityRow] = []
        links: set[int] = set()
        for row in reversed(rows):
            item = FocusActivityRow(
                id=row["id"],
                timestamp=row["timestamp"],
                kind=row["kind"],
                summary=row["summary"],
                scope_label=row["scope_label"],
            )
            if row["kind"] == LINKED_TOOL:
                data = json.loads(row["summary"])
                if (
                    not isinstance(data, dict)
                    or data.get("version") != 2
                    or type(data.get("receipt_id")) is not int
                    or data["receipt_id"] <= 0
                    or not isinstance(data.get("text"), str)
                ):
                    raise ValueError(f"无效的工具活动记录 {item['id']}")
                item["receipt_id"] = data["receipt_id"]
                links.add(data["receipt_id"])
                item["summary"] = data["text"]
            if row["kind"] in (TOOL_PROJECTION, LINKED_TOOL):
                item["kind"] = "tool"
            activities.append(item)
        if links:
            valid = {
                row[0]
                for row in connection.execute(
                    "SELECT id FROM timeline WHERE id IN (SELECT value FROM json_each(?)) "
                    "AND event_type='qzone_action' AND json_valid(metadata) "
                    "AND json_extract(metadata, '$.action_memory.version')=1 "
                    "AND json_extract(metadata,'$.action')="
                    "json_extract(metadata,'$.action_memory.action') "
                    "AND json_extract(metadata,'$.action') IN "
                    "('like','unlike','post','comment','delete') "
                    "AND json_extract(metadata,'$.account_id')="
                    "json_extract(metadata,'$.action_memory.account_id')",
                    (json.dumps(list(links)),),
                )
            }
            if links != valid:
                raise ValueError(f"无效的工具回执 {min(links - valid)}")
        return activities

    def summaries(self, limit: int = 20) -> list[FocusSummaryRow]:
        """读取精选工作记忆滚动摘要。"""
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT id, timestamp, content, metadata FROM timeline "
                "WHERE event_type='working_memory_summary' "
                "AND json_extract(metadata, '$.source')='focus' "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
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

    def archived_keys(self, summary_id: int) -> list[FocusItemKey]:
        """Recover the complete original batch even if capacity has since changed (D414)."""
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT source_kind, record_id FROM working_memory_focus_archive "
                "WHERE summary_id = ? ORDER BY rowid",
                (summary_id,),
            ).fetchall()
        return [(row["source_kind"], row["record_id"]) for row in rows]

    def archived_items(self, summary_id: int) -> list[FocusMemoryItemRow]:
        """Recover the original admission time, scope and reason in archive order."""
        with closing(self._connection()) as connection:
            rows = connection.execute(
                "SELECT a.source_kind, a.record_id, i.source, i.why, i.scope_label, i.created_at "
                "FROM working_memory_focus_archive a LEFT JOIN working_memory_focus_items i "
                "USING (source_kind, record_id) WHERE summary_id=? ORDER BY a.rowid",
                (summary_id,),
            ).fetchall()
        return [
            FocusMemoryItemRow(
                source_kind=row[0],
                record_id=row[1],
                source=row[2] or "",
                why=row[3] or "",
                scope_label=row[4] or "",
                created_at=row[5] or "",
            )
            for row in rows
        ]

    def cleared_inbox_ids(self, summary_id: int) -> frozenset[int]:
        """Only D433 clears after this archived selection can affect its recovery."""
        with closing(self._connection()) as connection:
            rows = connection.execute(
                """SELECT hidden.value FROM timeline AS checkpoint,
                       json_each(checkpoint.metadata, '$.cleared_inbox_ids') AS hidden
                   WHERE checkpoint.event_type = 'working_memory_checkpoint'
                     AND checkpoint.id > ? AND hidden.type = 'integer'""",
                (summary_id,),
            )
            return frozenset(row[0] for row in rows)

    def discard_missing_items(self, keys: list[FocusItemKey]) -> None:
        """移出已失去原件的待压缩引用，保留审阅记录及摘要。"""
        with write_transaction(self.database_path, operation="focus_memory.discard") as connection:
            connection.executemany(
                "DELETE FROM working_memory_focus_items WHERE source_kind=? AND record_id=?",
                keys,
            )

    def archive_items(self, keys: list[FocusItemKey | int], summary_id: int) -> None:
        """将本批已压缩的原文编号关联到摘要。"""
        with write_transaction(self.database_path, operation="focus_memory.compact") as connection:
            self._archive(connection, [_key(key) for key in keys], summary_id)

    def archive_for_appended_summary(
        self, connection: sqlite3.Connection, keys: list[FocusItemKey]
    ) -> None:
        """在时间线刚追加摘要的事务内归档该批原文。"""
        summary_id = connection.execute("SELECT last_insert_rowid()").fetchone()[0]
        self._archive(connection, [_key(key) for key in keys], summary_id)

    @staticmethod
    def _archive(connection: sqlite3.Connection, keys: list[FocusItemKey], summary_id: int) -> None:
        connection.executemany(
            "INSERT OR IGNORE INTO working_memory_focus_archive VALUES (?, ?, ?)",
            [(kind, record_id, summary_id) for kind, record_id in keys],
        )
