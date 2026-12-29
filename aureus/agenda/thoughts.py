"""Short-term autonomous thoughts with capacity cap and clock decay (D343, D501)."""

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

type ThoughtKind = Literal["follow_up", "curiosity", "share", "personal"]
type ThoughtSource = Literal["exploration", "reflection", "subagent"]
type ThoughtStatus = Literal["open", "done", "dropped"]

MAX_THOUGHT_TITLE = 120
MAX_THOUGHT_DETAIL = 600
MIN_THOUGHT_PASSION = 0.15
THOUGHT_DUE_GRACE = timedelta(hours=24)
# Lower initial passion keeps idle associative thoughts from crowding out outreach (D501).
ASSOCIATIVE_THOUGHT_PASSION = 0.55


@dataclass(frozen=True)
class ThoughtDraft:
    """Candidate short-term thought produced by an automatic mechanism."""

    title: str
    kind: ThoughtKind
    source: ThoughtSource
    detail: str = ""
    target_scope: str | None = None
    passion: float = 0.7
    due_at: datetime | None = None
    thought_record_id: int | None = None


@dataclass(frozen=True)
class Thought:
    """Snapshot of an active or settled thought including decayed passion."""

    id: int
    title: str
    kind: ThoughtKind
    source: ThoughtSource
    detail: str
    target_scope: str | None
    passion: float
    status: ThoughtStatus
    created_at: datetime
    due_at: datetime | None
    last_touched_at: datetime
    closed_at: datetime | None
    thought_record_id: int | None = None

    @property
    def explorable(self) -> bool:
        """Only unscoped, active curiosity thoughts can be settled by exploration (D344)."""
        return self.kind == "curiosity" and self.status == "open" and self.target_scope is None


class ThoughtStore:
    """Store short-term thoughts in the legacy open_loops table (D343, D501)."""

    def __init__(
        self,
        path: Path,
        clock: Clock,
        *,
        enabled: bool = True,
        max_active: int = 8,
        decay_hours: float = 48.0,
    ) -> None:
        self._path, self._clock = path, clock
        self.enabled = enabled
        self._max_active = max_active
        self._half_life = timedelta(hours=decay_hours)

    def list_active(
        self,
        *,
        scope: str | None = None,
        all_scopes: bool = False,
    ) -> tuple[Thought, ...]:
        """Rank active thoughts by decayed passion, expiring stale rows before projection."""
        if not self.enabled:
            return ()
        now = self._clock.now()
        with closing(open_connection(self._path)) as conn:
            items, stale = self._read_active(conn, now)
        if stale:
            with write_transaction(self._path, operation="thoughts.expire") as conn:
                items = self._active(conn, now)
        return tuple(item for item in items if all_scopes or item.target_scope in (None, scope))

    @staticmethod
    def completed_curiosity(connection: Connection, item_id: int) -> bool:
        """Check whether an unscoped curiosity thought completed without legacy intent columns."""
        row = connection.execute(
            "SELECT * FROM open_loops WHERE id = ? AND status = 'done' "
            "AND kind = 'curiosity' AND target_scope IS NULL",
            (item_id,),
        ).fetchone()
        if row is None:
            return False
        item = dict(row)
        return item.get("intent") is None and not item.get("internal_only")

    def current_curiosity(self, connection: Connection, selected: Thought) -> bool:
        """Validate the selected thought inside the transaction admitting exploration."""
        if not self.enabled or not selected.explorable:
            return False
        if not connection.in_transaction or not self._path.samefile(
            connection.execute("PRAGMA database_list").fetchone()[2]
        ):
            raise ValueError("Curiosity admission needs the thought database transaction")
        active, _ = self._read_active(connection, self._clock.now())
        return any(
            item.id == selected.id and item.title == selected.title and item.explorable
            for item in active
        )

    def add_thought(
        self,
        draft: ThoughtDraft,
        *,
        authorized: Callable[[], bool] = lambda: True,
    ) -> Thought | None:
        """Record a new thought or refresh an active thought with the same title and scope."""
        if not self.enabled:
            return None
        title = " ".join(draft.title.split())
        if not 1 <= len(title) <= MAX_THOUGHT_TITLE:
            raise ValueError("念头标题长度无效")
        now = self._clock.now()
        due_at = stamp(draft.due_at) if draft.due_at is not None else None
        scope = draft.target_scope or None
        with write_transaction(self._path, operation="thoughts.add") as conn:
            if not authorized():
                return None
            items = self._active(conn, now)
            previous = next(
                (item for item in items if item.title == title and item.target_scope == scope),
                None,
            )
            if previous is None:
                cursor = conn.execute(
                    """INSERT INTO open_loops
                       (title, kind, detail, target_scope, passion, source, status, created_at,
                        due_at, last_touched_at, intent, importance, thought_record_id,
                        internal_only)
                       VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, NULL, 3, ?, 0)""",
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
                        draft.thought_record_id,
                    ),
                )
                item_id = cursor.lastrowid
                for item in items[self._max_active - 1 :]:
                    self._close(conn, item.id, "dropped", now)
            else:
                item_id = previous.id
                conn.execute(
                    "UPDATE open_loops SET passion = ?, last_touched_at = ?, "
                    "detail = COALESCE(NULLIF(?, ''), detail), due_at = COALESCE(?, due_at), "
                    "thought_record_id = COALESCE(?, thought_record_id) "
                    "WHERE id = ?",
                    (
                        max(previous.passion, draft.passion),
                        stamp(now),
                        draft.detail,
                        due_at,
                        draft.thought_record_id,
                        item_id,
                    ),
                )
            row = conn.execute("SELECT * FROM open_loops WHERE id = ?", (item_id,)).fetchone()
            return _from_row(row)

    def close_thought(
        self,
        item_id: int,
        status: Literal["done", "dropped"],
        *,
        scope: str | None,
        curiosity_only: bool = False,
        authorized: Callable[[], bool] = lambda: True,
    ) -> bool:
        """Close an active thought visible to the given conversation scope."""
        if not self.enabled:
            return False
        now = self._clock.now()
        with write_transaction(self._path, operation="thoughts.close") as conn:
            if not authorized():
                return False
            for item in self._active(conn, now):
                if (
                    item.id == item_id
                    and (not curiosity_only or item.explorable)
                    and item.target_scope in (None, scope)
                ):
                    self._close(conn, item.id, status, now)
                    return True
        return False

    def _active(self, conn: Connection, now: datetime) -> list[Thought]:
        active, stale = self._read_active(conn, now)
        for item in stale:
            self._close(conn, item.id, "dropped", now)
        return active

    def _read_active(self, conn: Connection, now: datetime) -> tuple[list[Thought], list[Thought]]:
        active: list[Thought] = []
        stale: list[Thought] = []
        for row in conn.execute(
            "SELECT * FROM open_loops "
            "WHERE status = 'open' AND intent IS NULL AND internal_only = 0"
        ):
            item = _from_row(row)
            age = max(timedelta(), now - item.last_touched_at)
            passion = item.passion * 0.5 ** (age / self._half_life)
            expired = item.due_at is not None and now > item.due_at + THOUGHT_DUE_GRACE
            if passion < MIN_THOUGHT_PASSION or expired:
                stale.append(item)
            else:
                active.append(replace(item, passion=passion))
        active.sort(
            key=lambda item: (item.passion, item.last_touched_at, item.id),
            reverse=True,
        )
        return active, stale

    @staticmethod
    def _close(conn: Connection, item_id: int, status: str, now: datetime) -> None:
        conn.execute(
            "UPDATE open_loops SET status = ?, closed_at = ? WHERE id = ? AND status = 'open'",
            (status, stamp(now), item_id),
        )


def _from_row(row: Row) -> Thought:
    created_at, touched_at = parse(row["created_at"]), parse(row["last_touched_at"])
    assert created_at is not None and touched_at is not None
    return Thought(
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
        row["thought_record_id"],
    )
