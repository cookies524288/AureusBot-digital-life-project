"""Long-term manually maintained memos with LRU capacity eviction (D501)."""

import asyncio
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from sqlite3 import Connection, Row

from aureus.agenda.store import parse, stamp
from aureus.common import Clock
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.sqlite import open_connection, write_transaction

MAX_MEMO_CONTENT = 200
DEFAULT_MEMO_MAX_ITEMS = 20


@dataclass(frozen=True)
class Memo:
    """One persistent memo entry shared across lobby and conversations."""

    id: int
    revision: int
    content: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class MemoSnapshot:
    """All visible memos and their effective capacity at the time of the read."""

    enabled: bool = False
    max_items: int = DEFAULT_MEMO_MAX_ITEMS
    items: tuple[Memo, ...] = ()

    @property
    def over_capacity(self) -> bool:
        """Only existing overflow pauses additions (D507)."""
        return len(self.items) > self.max_items


class MemoOverCapacityError(RuntimeError):
    """Existing memos exceed the current limit and must be retained."""


class MemoRevisionConflict(RuntimeError):  # noqa: N818 - R144 public contract
    """Another writer changed the row since the caller read it."""

    def __init__(self, current: Memo) -> None:
        super().__init__("备忘录已更新，请核对最新内容后再操作。")
        self.current = current


async def write_memo[T: Memo | bool | None](
    write: Callable[[], T], on_change: Callable[[], None] | None
) -> T:
    """Finish a dispatched write and its loop-side notification even if the caller exits."""

    async def commit() -> T:
        result = await asyncio.to_thread(write)
        if result and on_change is not None:
            on_change()
        return result

    return await wait_for_cleanup(asyncio.create_task(commit()))


class MemoStore:
    """Store persistent memos in the memos table without time-based expiration."""

    def __init__(
        self,
        path: Path,
        clock: Clock,
        *,
        enabled: bool = True,
        max_items: int = DEFAULT_MEMO_MAX_ITEMS,
    ) -> None:
        if max_items < 1:
            raise ValueError("备忘录条数上限至少为 1")
        self._path = path
        self._clock = clock
        self.enabled = enabled
        self._max_items = max_items

    @property
    def max_items(self) -> int:
        """Configured maximum number of retained memos."""
        return self._max_items

    def list_memos(self) -> tuple[Memo, ...]:
        """Return retained memos ordered by most recently updated first."""
        return self.snapshot().items

    def snapshot(self) -> MemoSnapshot:
        """Read without pruning, including after a limit change or import."""
        if not self.enabled:
            return MemoSnapshot(max_items=self._max_items)
        with closing(open_connection(self._path, read_only=True)) as conn:
            rows = conn.execute("SELECT * FROM memos ORDER BY updated_at DESC, id DESC").fetchall()
        return MemoSnapshot(
            enabled=True, max_items=self._max_items, items=tuple(_from_row(row) for row in rows)
        )

    def add_memo(self, content: str) -> Memo:
        """Replace one existing row at capacity and reject additions above it."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        text = _normalize_content(content)
        now = stamp(self._clock.now())
        with write_transaction(self._path, operation="memos.add") as conn:
            count = conn.execute("SELECT COUNT(*) FROM memos").fetchone()[0]
            if count > self._max_items:
                raise MemoOverCapacityError(
                    "备忘录已超出上限，暂停新增。请删除部分条目或前往设置提高上限。"
                )
            if count == self._max_items:
                # Select among previous rows even when the clock moved backwards.
                conn.execute(
                    "DELETE FROM memos WHERE id = ("
                    "SELECT id FROM memos ORDER BY updated_at ASC, id ASC LIMIT 1)"
                )
            row = conn.execute(
                "INSERT INTO memos (content, created_at, updated_at) VALUES (?, ?, ?) RETURNING *",
                (text, now, now),
            ).fetchone()
        assert row is not None
        return _from_row(row)

    def update_memo(self, memo_id: int, content: str, *, revision: int) -> Memo | None:
        """Advance the reviewed revision once, even when the clock or content repeats."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        text = _normalize_content(content)
        now = stamp(self._clock.now())
        with write_transaction(self._path, operation="memos.update") as conn:
            row = conn.execute(
                "UPDATE memos SET content = ?, updated_at = ?, revision = revision + 1 "
                "WHERE id = ? AND revision = ? RETURNING *",
                (text, now, memo_id, revision),
            ).fetchone()
            if row is None:
                _check_conflict(conn, memo_id)
                return None
        return _from_row(row)

    def delete_memo(self, memo_id: int, *, revision: int) -> bool:
        """Delete only the exact revision reviewed by the caller."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        with write_transaction(self._path, operation="memos.delete") as conn:
            cursor = conn.execute(
                "DELETE FROM memos WHERE id = ? AND revision = ?", (memo_id, revision)
            )
            if not cursor.rowcount:
                _check_conflict(conn, memo_id)
        return bool(cursor.rowcount)


def _check_conflict(conn: Connection, memo_id: int) -> None:
    """Distinguish a changed memo from a missing one within the write transaction."""
    row = conn.execute("SELECT * FROM memos WHERE id = ?", (memo_id,)).fetchone()
    if row is not None:
        raise MemoRevisionConflict(_from_row(row))


def _normalize_content(content: str) -> str:
    text = content.strip()
    if not 1 <= len(text) <= MAX_MEMO_CONTENT:
        raise ValueError(f"备忘录内容长度须为 1 至 {MAX_MEMO_CONTENT} 字")
    return text


def _from_row(row: Row) -> Memo:
    created_at = parse(row["created_at"])
    updated_at = parse(row["updated_at"])
    assert created_at is not None and updated_at is not None
    return Memo(
        id=row["id"],
        revision=row["revision"],
        content=row["content"],
        created_at=created_at,
        updated_at=updated_at,
    )
