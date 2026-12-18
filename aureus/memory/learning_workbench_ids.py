"""学习工作台整数编号：只记录权威条目的命名空间和稳定键，不复制资料。"""

import json
import logging
import threading
from collections.abc import Iterable
from sqlite3 import Connection
from typing import Literal

from aureus.memory.sqlite import execute_script

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS learning_workbench_ids (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    entry_key TEXT NOT NULL,
    UNIQUE (kind, entry_key)
);
CREATE TABLE IF NOT EXISTS learning_workbench_metadata (
    kind TEXT NOT NULL,
    entry_key TEXT NOT NULL,
    origin_scope TEXT,
    created_at REAL NOT NULL,
    PRIMARY KEY (kind, entry_key)
);
"""

# 启动整理完成前，缺编号是升级前资料的正常状态；整理完成后仍缺才说明某个入库路径
# 漏分配（D208 第五条），这时读路径才记 ERROR，避免每次启动预热都误报。
_backfill_finished = threading.Event()

WorkbenchOrder = Literal["id", "created", "activity"]


def page_order(order_by: WorkbenchOrder, ascending: bool) -> str:
    """Use identical stable ordering before slicing and when returning the page."""
    direction = "ASC" if ascending else "DESC"
    tie = f"id {direction}"
    if order_by == "id":
        return tie
    stamp = "created_at" if order_by == "created" else "coalesce(active_at, created_at)"
    return f"{stamp} {direction} NULLS LAST, {tie}"


def activity_sql(kind: Literal["expression", "jargon"]) -> str:
    """Combine imported activity with actual usage and the latest review, excluding restores."""
    return f"""(
        SELECT max(stamp) FROM (
            SELECT visible.import_activity AS stamp
            UNION ALL
            SELECT unixepoch(last_used_at, 'subsec') FROM language_usage
             WHERE entry_key = visible.entry_key AND use_count > 0
               AND last_used_at GLOB '????-??-??*'
            UNION ALL
            SELECT unixepoch((SELECT recorded_at FROM language_{kind}_reviews
                 WHERE entry_key = visible.entry_key AND recorded_at GLOB '????-??-??*'
                 ORDER BY id DESC LIMIT 1), 'subsec')
        ) WHERE visible.created_at IS NULL OR stamp >= visible.created_at
    )"""


def _page_parameters(offset: int, limit: int) -> dict[str, int]:
    """Bind an empty page beyond SQLite's signed integer range while retaining both counts."""
    if offset >= 2**63:
        return {"offset": 0, "limit": 0}
    return {"offset": offset, "limit": limit}


def selected_parameters(entry_keys: Iterable[str], import_table: str) -> dict[str, str]:
    """Group language keys by the source table's native primary key for point reads."""
    keys: dict[str, list[object]] = {
        name: [] for name in ("observed", "manual", "online", "package", import_table)
    }
    for key in set(entry_keys):
        if key.startswith("["):
            origin, *parts = json.loads(key)
            keys[origin].append(parts if origin == import_table else parts[0])
        else:
            origin, value = key.split(":", 1)
            keys[origin].append(value)
    return {name: json.dumps(values) for name, values in keys.items()}


def _existing(connection: Connection, kind: str, keys: set[str]) -> dict[str, int]:
    """只查询这些键已有的编号；缺编号的键不出现在结果里。"""
    if not keys:
        return {}
    return {
        row["entry_key"]: row["id"]
        for row in connection.execute(
            """SELECT entry_key, id FROM learning_workbench_ids
               WHERE kind = ? AND entry_key IN (SELECT value FROM json_each(?))""",
            (kind, json.dumps(sorted(keys))),
        )
    }


def identify(connection: Connection, kind: str, keys: Iterable[str]) -> dict[str, int]:
    """写事务内为这些键分配编号（已有的沿用），只查询这些键。"""
    entries = set(keys)
    if not entries:
        return {}
    known = _existing(connection, kind, entries)
    for key in sorted(entries - known.keys()):
        row = connection.execute(
            "INSERT INTO learning_workbench_ids (kind, entry_key) VALUES (?, ?) "
            "ON CONFLICT(kind, entry_key) DO NOTHING RETURNING id",
            (kind, key),
        ).fetchone()
        if row is None:
            row = connection.execute(
                "SELECT id FROM learning_workbench_ids WHERE kind = ? AND entry_key = ?",
                (kind, key),
            ).fetchone()
        known[key] = row["id"]
    return {key: known[key] for key in entries}


def lookup(connection: Connection, kind: str, keys: Iterable[str]) -> dict[str, int]:
    """只读查询已有编号；缺编号的键不在结果里。"""
    return _existing(connection, kind, set(keys))


def resolve(connection: Connection, kind: str, identifiers: Iterable[int]) -> dict[int, str]:
    """反查既有编号；调用方仍须复验条目存在及当前访问边界。"""
    return {
        identifier: row["entry_key"]
        for identifier in set(identifiers)
        if (
            row := connection.execute(
                "SELECT entry_key FROM learning_workbench_ids WHERE kind = ? AND id = ?",
                (kind, identifier),
            ).fetchone()
        )
        is not None
    }


def mark_backfill_finished() -> None:
    """启动整理任务成功后允许读路径报告缺编号条目（D208 第五条）。"""
    _backfill_finished.set()


def backfill_finished() -> bool:
    """启动整理任务是否已经成功完成。"""
    return _backfill_finished.is_set()


def report_missing(kind: str, count: int) -> None:
    """整理完成后读路径仍缺编号：这些条目不显示，说明入库路径漏分配（D208 第五条）。"""
    if count > 0 and backfill_finished():
        logger.error("学习工作台编号缺失 kind=%s count=%s", kind, count)


def initialize(connection: Connection) -> None:
    """创建工作台编号表；它只保存命名空间与稳定键。"""
    execute_script(connection, SCHEMA)
