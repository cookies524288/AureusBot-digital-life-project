"""Long-term manually maintained memos with LRU capacity eviction (D501)."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from sqlite3 import Connection, Row
from threading import RLock

from aureus.agenda.store import parse, stamp
from aureus.common import Clock
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.sqlite import open_connection, write_transaction

MAX_MEMO_CONTENT = 200
DEFAULT_MEMO_MAX_ITEMS = 20
logger = logging.getLogger(__name__)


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


@dataclass(frozen=True)
class MemoCapacityPreview:
    """Current and proposed limits plus the exact oldest-first removals (D508)."""

    active_limit: int
    target_limit: int
    count: int
    candidates: tuple[Memo, ...]


class MemoUnavailable(RuntimeError):  # noqa: N818 - R146 settings contract
    """The running store cannot expose the rows needed for review."""


class MemoCleanupError(RuntimeError):
    """The new limit is active, but removal of the reviewed batch rolled back."""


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
        self._lock = RLock()

    @property
    def max_items(self) -> int:
        """Configured maximum number of retained memos."""
        return self._max_items

    def list_memos(self) -> tuple[Memo, ...]:
        """Return retained memos ordered by most recently updated first."""
        return self.snapshot().items

    def snapshot(self) -> MemoSnapshot:
        """Read without pruning, including after a limit change or import."""
        with self._lock:
            if not self.enabled:
                return MemoSnapshot(max_items=self._max_items)
            with closing(open_connection(self._path, read_only=True)) as conn:
                return MemoSnapshot(enabled=True, max_items=self._max_items, items=_read_rows(conn))

    def preview_capacity(self, max_items: int) -> MemoCapacityPreview:
        """Compute a consistent, read-only preview for settings changes and cleanup."""
        if type(max_items) is not int or not 1 <= max_items <= 100:
            raise ValueError("备忘录条数上限须为 1 至 100 的整数。")
        snapshot = self.snapshot()
        if not snapshot.enabled:
            raise MemoUnavailable("备忘录未开启，无法核对清单。")
        return _preview(snapshot.items, snapshot.max_items, max_items)

    def apply_capacity(
        self,
        max_items: int,
        *,
        save: Callable[[MemoCapacityPreview], None],
        cleanup: bool,
    ) -> MemoCapacityPreview:
        """Serialize review and activation with writes, taking the SQLite gate only for removal."""
        with self._lock:
            preview = self.preview_capacity(max_items)
            if cleanup and max_items > preview.active_limit:
                raise ValueError("调高备忘录上限时须保留全部条目。")
            save(preview)
            # The file now owns the effective limit even if SQLite rolls back (D507).
            self._max_items = max_items
            if cleanup and preview.candidates:
                self._remove_reviewed(preview)
            return preview

    def _remove_reviewed(self, preview: MemoCapacityPreview) -> None:
        committed = False

        def record_commit(success: bool) -> None:
            nonlocal committed
            committed = success

        try:
            with write_transaction(
                self._path, operation="memos.cleanup", transaction_ended=record_commit
            ) as conn:
                current = _preview(_read_rows(conn), preview.active_limit, preview.target_limit)
                if not self.enabled or current != preview:
                    raise RuntimeError("待清理的备忘录清单有变化。")
                deleted = conn.executemany(
                    "DELETE FROM memos WHERE id = ? AND revision = ?",
                    [(row.id, row.revision) for row in preview.candidates],
                )
                if deleted.rowcount != len(preview.candidates):
                    raise RuntimeError("部分备忘录未能删除，已撤销整批清理。")
        except Exception as error:
            if not committed:
                raise MemoCleanupError("备忘录清理失败，请重新预览后清理。") from error
            logger.error("备忘录清理已提交，收尾失败（%s）", type(error).__name__)

    def add_memo(self, content: str) -> Memo:
        """Replace one existing row at capacity and reject additions above it."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        text = _normalize_content(content)
        now = stamp(self._clock.now())
        with self._lock, write_transaction(self._path, operation="memos.add") as conn:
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
        with self._lock, write_transaction(self._path, operation="memos.update") as conn:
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
        with self._lock, write_transaction(self._path, operation="memos.delete") as conn:
            cursor = conn.execute(
                "DELETE FROM memos WHERE id = ? AND revision = ?", (memo_id, revision)
            )
            if not cursor.rowcount:
                _check_conflict(conn, memo_id)
        return bool(cursor.rowcount)


def _read_rows(conn: Connection) -> tuple[Memo, ...]:
    rows = conn.execute("SELECT * FROM memos ORDER BY updated_at DESC, id DESC")
    return tuple(_from_row(row) for row in rows)


def _preview(items: tuple[Memo, ...], active: int, target: int) -> MemoCapacityPreview:
    return MemoCapacityPreview(active, target, len(items), tuple(reversed(items[target:])))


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
