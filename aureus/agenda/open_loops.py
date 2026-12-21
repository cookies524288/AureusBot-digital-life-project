"""有容量上限和时钟衰减的自主未完之事（D343）。"""

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Literal

from aureus.agenda.store import parse, stamp
from aureus.common import Clock
from aureus.common.sqlite import open_connection, write_transaction

type OpenLoopKind = Literal["follow_up", "curiosity", "share", "personal"]
type OpenLoopSource = Literal["exploration", "reflection", "subagent"]
type OpenLoopStatus = Literal["open", "done", "dropped"]
type ThoughtIntent = Literal["say", "ask"]

MAX_OPEN_LOOP_TITLE = 120
MAX_OPEN_LOOP_DETAIL = 600
MIN_OPEN_LOOP_PASSION = 0.15
OPEN_LOOP_DUE_GRACE = timedelta(hours=24)


@dataclass(frozen=True)
class OpenLoopDraft:
    """已验证来源产生的候选念头。"""

    title: str
    kind: OpenLoopKind
    source: OpenLoopSource
    detail: str = ""
    target_scope: str | None = None
    passion: float = 0.7
    due_at: datetime | None = None
    intent: ThoughtIntent | None = None
    importance: int = 3
    thought_record_id: int | None = None
    internal_only: bool = False


@dataclass(frozen=True)
class OpenLoop:
    """包含当前热情度的未完之事快照。"""

    id: int
    title: str
    kind: OpenLoopKind
    source: OpenLoopSource
    detail: str
    target_scope: str | None
    passion: float
    status: OpenLoopStatus
    created_at: datetime
    due_at: datetime | None
    last_touched_at: datetime
    closed_at: datetime | None
    intent: ThoughtIntent | None = None
    importance: int = 3
    thought_record_id: int | None = None
    internal_only: bool = False

    @property
    def explorable(self) -> bool:
        """Only unscoped, active curiosity can be settled by exploration (D344)."""
        return (
            self.kind == "curiosity"
            and self.status == "open"
            and self.target_scope is None
            and not self.internal_only
            and self.intent is None
        )


class OpenLoopStore:
    """Store open loops and prune pending thought to-dos separately (D395)."""

    def __init__(
        self,
        path: Path,
        clock: Clock,
        *,
        enabled: bool = True,
        max_active: int = 8,
        decay_hours: float = 48.0,
        thought_todo_retention_days: int = 3,
        thought_todo_max_pending: int = 30,
    ) -> None:
        self._path, self._clock = path, clock
        self.enabled = enabled
        self._max_active = max_active
        self._half_life = timedelta(hours=decay_hours)
        self._todo_retention = timedelta(days=thought_todo_retention_days)
        self._todo_max_pending = thought_todo_max_pending

    def list_active(
        self,
        *,
        scope: str | None = None,
        all_scopes: bool = False,
    ) -> tuple[OpenLoop, ...]:
        """按有效热情排序，清理衰减和过期条目后投影当前会话范围。"""
        if not self.enabled:
            return ()
        now = self._clock.now()
        with closing(open_connection(self._path)) as conn:
            items, stale = self._read_active(conn, now)
        if stale:
            with write_transaction(self._path, operation="open_loops.expire") as conn:
                items = self._active(conn, now)
        return tuple(
            item
            for item in items
            if all_scopes or (not item.internal_only and item.target_scope in (None, scope))
        )

    @staticmethod
    def completed_curiosity(connection: Connection, item_id: int) -> bool:
        """Older curiosity databases predate thought intents and internal-only rows."""
        row = connection.execute(
            "SELECT * FROM open_loops WHERE id = ? AND status = 'done' "
            "AND kind = 'curiosity' AND target_scope IS NULL",
            (item_id,),
        ).fetchone()
        if row is None:
            return False
        item = dict(row)
        return item.get("intent") is None and not item.get("internal_only")

    def current_curiosity(self, connection: Connection, selected: OpenLoop) -> bool:
        """Validate the selected item in the transaction admitting exploration."""
        if not self.enabled or not selected.explorable:
            return False
        if not connection.in_transaction or not self._path.samefile(
            connection.execute("PRAGMA database_list").fetchone()[2]
        ):
            raise ValueError("Curiosity admission needs the open-loop database transaction")
        active, _ = self._read_active(connection, self._clock.now())
        return any(
            item.id == selected.id and item.title == selected.title and item.explorable
            for item in active
        )

    def add(
        self,
        draft: OpenLoopDraft,
        *,
        authorized: Callable[[], bool] = lambda: True,
    ) -> OpenLoop | None:
        """登记或刷新同标题、同一个会话的念头。"""
        if not self.enabled:
            return None
        title = " ".join(draft.title.split())
        if not 1 <= len(title) <= MAX_OPEN_LOOP_TITLE:
            raise ValueError("未完之事标题长度无效")
        now = self._clock.now()
        due_at = stamp(draft.due_at) if draft.due_at is not None else None
        scope = draft.target_scope or None
        with write_transaction(self._path, operation="open_loops.add") as conn:
            if not authorized():
                return None
            items = self._active(conn, now)
            previous = next(
                (
                    item
                    for item in items
                    if item.title == title
                    and item.target_scope == scope
                    and item.intent == draft.intent
                    and item.internal_only == draft.internal_only
                ),
                None,
            )
            if previous is None:
                cursor = conn.execute(
                    """INSERT INTO open_loops
                       (title, kind, detail, target_scope, passion, source, status, created_at,
                        due_at, last_touched_at, intent, importance, thought_record_id,
                        internal_only)
                       VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        title,
                        draft.kind,
                        draft.detail,
                        scope,
                        draft.passion,
                        draft.source,
                        stamp(now),
                        due_at,
                        stamp(now),
                        draft.intent,
                        draft.importance,
                        draft.thought_record_id,
                        draft.internal_only,
                    ),
                )
                item_id = cursor.lastrowid
                if draft.intent is None:
                    ordinary = [item for item in items if item.intent is None]
                    for item in ordinary[self._max_active - 1 :]:
                        self._close(conn, item.id, "dropped", now)
            else:
                item_id = previous.id
                conn.execute(
                    "UPDATE open_loops SET passion = ?, last_touched_at = ?, "
                    "detail = COALESCE(NULLIF(?, ''), detail), due_at = COALESCE(?, due_at), "
                    "importance = max(importance, ?), "
                    "thought_record_id = COALESCE(?, thought_record_id) "
                    "WHERE id = ?",
                    (
                        max(previous.passion, draft.passion),
                        stamp(now),
                        draft.detail,
                        due_at,
                        draft.importance,
                        draft.thought_record_id,
                        item_id,
                    ),
                )
            row = conn.execute("SELECT * FROM open_loops WHERE id = ?", (item_id,)).fetchone()
            saved = _from_row(row)
            if previous is None and saved.intent is not None:
                todos = [item for item in items if item.intent is not None]
                todos.append(saved)
                _, overflow = self._split_todos(todos)
                for item in overflow:
                    self._delete_todo(conn, item.id)
                    if item.id == saved.id:
                        return None
            return saved

    def close(
        self,
        item_id: int,
        status: Literal["done", "dropped"],
        *,
        scope: str | None,
        curiosity_only: bool = False,
        authorized: Callable[[], bool] = lambda: True,
    ) -> bool:
        """结算当前作用域看得到的未完之事。"""
        if not self.enabled:
            return False
        now = self._clock.now()
        with write_transaction(self._path, operation="open_loops.close") as conn:
            if not authorized():
                return False
            for item in self._active(conn, now):
                if (
                    item.id == item_id
                    and (not curiosity_only or item.explorable)
                    and not item.internal_only
                    and item.target_scope in (None, scope)
                ):
                    self._close(conn, item.id, status, now)
                    return True
        return False

    def _active(self, conn: Connection, now: datetime) -> list[OpenLoop]:
        active, stale = self._read_active(conn, now)
        for item in stale:
            if item.intent is not None:
                self._delete_todo(conn, item.id)
            else:
                self._close(conn, item.id, "dropped", now)
        return active

    def _read_active(
        self, conn: Connection, now: datetime
    ) -> tuple[list[OpenLoop], list[OpenLoop]]:
        active = []
        stale = []
        todos = []
        for row in conn.execute("SELECT * FROM open_loops WHERE status = 'open'"):
            item = _from_row(row)
            if item.intent is not None:
                if now - item.created_at > self._todo_retention:
                    stale.append(item)
                else:
                    todos.append(item)
                continue
            age = max(timedelta(), now - item.last_touched_at)
            passion = item.passion * 0.5 ** (age / self._half_life)
            expired = item.due_at is not None and now > item.due_at + OPEN_LOOP_DUE_GRACE
            if passion < MIN_OPEN_LOOP_PASSION or expired:
                stale.append(item)
            else:
                active.append(replace(item, passion=passion))
        retained, overflow = self._split_todos(todos)
        stale.extend(overflow)
        active.extend(retained)
        active.sort(
            key=lambda item: (item.importance, item.passion, item.last_touched_at, item.id),
            reverse=True,
        )
        return active, stale

    def _split_todos(self, todos: list[OpenLoop]) -> tuple[list[OpenLoop], list[OpenLoop]]:
        """Keep the newest pending to-dos regardless of display priority or scope."""
        if len(todos) <= self._todo_max_pending:
            return todos, []
        newest = sorted(todos, key=lambda item: (item.created_at, item.id), reverse=True)
        return newest[: self._todo_max_pending], newest[self._todo_max_pending :]

    @staticmethod
    def _delete_todo(conn: Connection, item_id: int) -> None:
        conn.execute(
            "DELETE FROM open_loops WHERE id = ? AND status = 'open' AND intent IS NOT NULL",
            (item_id,),
        )

    @staticmethod
    def _close(conn: Connection, item_id: int, status: str, now: datetime) -> None:
        conn.execute(
            "UPDATE open_loops SET status = ?, closed_at = ? WHERE id = ? AND status = 'open'",
            (status, stamp(now), item_id),
        )


def _from_row(row: Row) -> OpenLoop:
    created_at, touched_at = parse(row["created_at"]), parse(row["last_touched_at"])
    assert created_at is not None and touched_at is not None
    return OpenLoop(
        row["id"],
        row["title"],
        row["kind"],
        row["source"],
        row["detail"],
        row["target_scope"],
        row["passion"],
        row["status"],
        created_at,
        parse(row["due_at"]),
        touched_at,
        parse(row["closed_at"]),
        row["intent"],
        row["importance"],
        row["thought_record_id"],
        bool(row["internal_only"]),
    )
