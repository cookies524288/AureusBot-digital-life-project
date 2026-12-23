"""探索收获存储：正文只记一句，分享标记只能写一次（D79）。"""

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aureus.agenda.open_loops import OpenLoopStore
from aureus.agenda.store import parse, stamp
from aureus.common import Clock
from aureus.common.limits import MAX_FINDING_CHARS
from aureus.common.sqlite import open_connection, write_transaction


@dataclass(frozen=True)
class Finding:
    """一条收获及其来源和分享记录。"""

    id: int
    interest_id: int | None
    text: str
    page_title: str
    page_url: str
    created_at: datetime
    shared_at: datetime | None
    shared_record_id: int | None
    open_loop_id: int | None = None


class FindingStore:
    """收获表只属于日程子系统。"""

    def __init__(self, db_path: Path, clock: Clock) -> None:
        self._db_path, self._clock = db_path, clock
        self._conn: sqlite3.Connection | None = None
        self.revision = 0

    def open(self, *, initialize: bool = True) -> None:
        """Open for normal use, or inspect an existing database without setup writes."""
        if self._conn is not None:
            return
        if not initialize:
            self._conn = open_connection(self._db_path, read_only=True)
            return
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with write_transaction(self._db_path, operation="findings.open") as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS findings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, interest_id INTEGER NOT NULL,
                    text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND {MAX_FINDING_CHARS}),
                    page_title TEXT NOT NULL CHECK(length(page_title) <= {MAX_FINDING_CHARS}),
                    page_url TEXT NOT NULL, created_at TEXT NOT NULL,
                    shared_at TEXT, shared_record_id INTEGER,
                    CHECK((shared_at IS NULL) = (shared_record_id IS NULL))
                )
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS no_delete_findings BEFORE DELETE ON findings
                BEGIN SELECT RAISE(ABORT, 'Findings cannot be deleted'); END
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS no_rewrite_findings BEFORE UPDATE ON findings
                WHEN OLD.shared_at IS NOT NULL OR NEW.shared_at IS NULL
                  OR OLD.id IS NOT NEW.id OR OLD.interest_id IS NOT NEW.interest_id
                  OR OLD.text IS NOT NEW.text OR OLD.page_title IS NOT NEW.page_title
                  OR OLD.page_url IS NOT NEW.page_url OR OLD.created_at IS NOT NEW.created_at
                BEGIN SELECT RAISE(ABORT, 'Findings are immutable'); END
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS no_replace_findings BEFORE INSERT ON findings
                WHEN EXISTS(SELECT 1 FROM findings WHERE id = NEW.id)
                BEGIN SELECT RAISE(ABORT, 'Findings cannot be replaced'); END
            """)
        self._conn = open_connection(self._db_path)

    def close(self) -> None:
        """关闭连接。"""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _require_open(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("收获表还没有打开")
        return self._conn

    def add(
        self,
        interest_id: int | None,
        text: str,
        page_title: str,
        page_url: str,
        *,
        open_loop_id: int | None = None,
    ) -> Finding:
        """保存一句收获，标题截到 200 字。"""
        self._require_open()
        with write_transaction(self._db_path, operation="findings.add") as conn:
            columns = "interest_id, text, page_title, page_url, created_at"
            if open_loop_id is not None:
                columns += ", open_loop_id"
            placeholders = ", ".join("?" for _ in columns.split(", "))
            cursor = conn.execute(
                f"INSERT INTO findings({columns}) VALUES ({placeholders})",
                (
                    interest_id,
                    text.strip(),
                    page_title[:MAX_FINDING_CHARS],
                    page_url,
                    stamp(self._clock.now()),
                    *((open_loop_id,) if open_loop_id is not None else ()),
                ),
            )
            row = conn.execute(
                "SELECT * FROM findings WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        self.revision += 1
        return _finding(row)

    def get(self, finding_id: int) -> Finding | None:
        """按编号取原文；不存在返回 None（D80 索引和日记材料）。"""
        self._require_open()
        with closing(open_connection(self._db_path, read_only=True)) as connection:
            row = connection.execute(
                "SELECT * FROM findings WHERE id = ?", (finding_id,)
            ).fetchone()
        return _finding(row) if row is not None else None

    def get_many(self, identifiers: Iterable[int]) -> dict[int, Finding]:
        """Fetch one immutable set for an index batch without sharing the writer connection."""
        self._require_open()
        keys = set(identifiers)
        if not keys:
            return {}
        with closing(open_connection(self._db_path, read_only=True)) as connection:
            rows = connection.execute(
                "SELECT * FROM findings WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(keys)),),
            )
            return {row["id"]: _finding(row) for row in rows}

    def recent(self, limit: int) -> list[Finding]:
        """最新收获在前。"""
        return [
            _finding(row)
            for row in self._require_open().execute(
                "SELECT * FROM findings ORDER BY id DESC LIMIT ?", (limit,)
            )
        ]

    def oldest_unshared(self, since: datetime, *, after_id: int = 0) -> Finding | None:
        """时间窗内最早的一条未分享收获。"""
        # A standalone interest store has no open_loops table or open_loop_id.
        connection = self._require_open()
        for row in connection.execute(
            "SELECT * FROM findings WHERE created_at >= ? AND shared_at IS NULL "
            "AND id > ? ORDER BY id",
            (stamp(since), after_id),
        ):
            finding = _finding(row)
            if finding.open_loop_id is None or OpenLoopStore.completed_curiosity(
                connection, finding.open_loop_id
            ):
                return finding
        return None

    def mark_shared(self, finding_id: int, record_id: int, at: datetime) -> bool:
        """只标记一次；已分享过或不存在返回 False。"""
        self._require_open()
        with write_transaction(self._db_path, operation="findings.mark_shared") as conn:
            cursor = conn.execute(
                "UPDATE findings SET shared_at = ?, shared_record_id = ?"
                " WHERE id = ? AND shared_at IS NULL",
                (stamp(at), record_id, finding_id),
            )
        if cursor.rowcount:
            self.revision += 1
        return bool(cursor.rowcount)


def _finding(row: sqlite3.Row) -> Finding:
    values = dict(row)
    values["created_at"] = datetime.fromisoformat(row["created_at"])
    values["shared_at"] = parse(row["shared_at"])
    return Finding(**values)
