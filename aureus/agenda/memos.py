"""Long-term manually maintained memos with LRU capacity eviction (D501)."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from sqlite3 import Connection, Row

from aureus.agenda.store import parse, stamp
from aureus.common import Clock
from aureus.common.sqlite import open_connection, write_transaction

MAX_MEMO_CONTENT = 200
DEFAULT_MEMO_MAX_ITEMS = 20


@dataclass(frozen=True)
class Memo:
    """One persistent memo entry shared across lobby and conversations."""

    id: int
    content: str
    created_at: datetime
    updated_at: datetime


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
        if not self.enabled:
            return ()
        with closing(open_connection(self._path)) as conn:
            rows = conn.execute(
                "SELECT id, content, created_at, updated_at FROM memos "
                "ORDER BY updated_at DESC, id DESC"
            ).fetchall()
        if len(rows) > self._max_items:
            with write_transaction(self._path, operation="memos.prune") as conn:
                self._prune_overflow(conn)
                rows = conn.execute(
                    "SELECT id, content, created_at, updated_at FROM memos "
                    "ORDER BY updated_at DESC, id DESC"
                ).fetchall()
        return tuple(_from_row(row) for row in rows)

    def add_memo(self, content: str) -> Memo:
        """Insert a new memo and evict least recently updated overflow entries."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        text = _normalize_content(content)
        now = stamp(self._clock.now())
        with write_transaction(self._path, operation="memos.add") as conn:
            cursor = conn.execute(
                "INSERT INTO memos (content, created_at, updated_at) VALUES (?, ?, ?)",
                (text, now, now),
            )
            memo_id = cursor.lastrowid
            self._prune_overflow(conn)
            row = conn.execute(
                "SELECT id, content, created_at, updated_at FROM memos WHERE id = ?",
                (memo_id,),
            ).fetchone()
        assert row is not None
        return _from_row(row)

    def update_memo(self, memo_id: int, content: str) -> Memo | None:
        """Update memo content and bump updated_at so actively edited memos are kept."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        text = _normalize_content(content)
        now = stamp(self._clock.now())
        with write_transaction(self._path, operation="memos.update") as conn:
            cursor = conn.execute(
                "UPDATE memos SET content = ?, updated_at = ? WHERE id = ?",
                (text, now, memo_id),
            )
            if not cursor.rowcount:
                return None
            row = conn.execute(
                "SELECT id, content, created_at, updated_at FROM memos WHERE id = ?",
                (memo_id,),
            ).fetchone()
        assert row is not None
        return _from_row(row)

    def delete_memo(self, memo_id: int) -> bool:
        """Explicitly delete one memo by ID."""
        if not self.enabled:
            raise RuntimeError("备忘录未开启")
        with write_transaction(self._path, operation="memos.delete") as conn:
            cursor = conn.execute("DELETE FROM memos WHERE id = ?", (memo_id,))
        return bool(cursor.rowcount)

    def _prune_overflow(self, conn: Connection) -> None:
        """Delete the least recently updated rows when total count exceeds max_items."""
        count = conn.execute("SELECT COUNT(*) FROM memos").fetchone()[0]
        overflow = count - self._max_items
        if overflow <= 0:
            return
        conn.execute(
            "DELETE FROM memos WHERE id IN ("
            "SELECT id FROM memos ORDER BY updated_at ASC, id ASC LIMIT ?"
            ")",
            (overflow,),
        )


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
        content=row["content"],
        created_at=created_at,
        updated_at=updated_at,
    )
