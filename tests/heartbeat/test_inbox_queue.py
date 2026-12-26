"""Queue and transaction boundaries for actual intake, read cursors and cancellation."""

import asyncio
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    open_connection,
    remove_write_timing_observer,
)
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.heartbeat import inbox_store
from aureus.heartbeat.inbox_store import InboxStore

from .test_inbox_store import _clock, _message


@pytest.fixture(params=[False, True], ids=["standalone", "queued"])
def store(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[InboxStore]:
    path = tmp_path / "inbox.db"
    if request.param:
        with closing(DatabaseWriteQueue(path)) as queue:
            yield InboxStore(path, _clock(), write_queue=queue)
    else:
        yield InboxStore(path, _clock())


@contextmanager
def _timings() -> Iterator[list[WriteTiming]]:
    writes: list[WriteTiming] = []
    add_write_timing_observer(writes.append)
    try:
        yield writes
    finally:
        remove_write_timing_observer(writes.append)


def _heard(path: Path) -> list[int]:
    with closing(open_connection(path, read_only=True)) as reader:
        return [
            row[0] for row in reader.execute("SELECT message_id FROM inbox_heard ORDER BY rowid")
        ]


def test_queued_intake_matches_standalone_snapshot(store: InboxStore) -> None:
    first = store.add(_message(1))
    second = store.add(_message(2))
    third = store.add(_message(3))
    assert first and second and third
    key = first.conversation
    with _timings() as writes:
        assert store.read_latest_and_clear(key, limit=0) == []
        assert store.read_latest_and_clear(key, limit=1, through=0) == []
        store.note_heard(())
        assert writes == []
        assert store.read_latest_and_clear(key, limit=1, through=second.id) == [second]
        assert store.read_latest_and_clear(key, limit=5, through=second.id) == []
        store.note_heard(i for i in (second.id, first.id, first.id, 999))
        assert store.read_latest_and_clear(key, limit=3) == [third]
        assert store.read_latest_and_clear(key, limit=3) == []
    assert [w.operation for w in writes] == [
        "inbox.read_latest_and_clear",
        "inbox.heard",
        "inbox.read_latest_and_clear",
    ]
    queued = store._write_queue is not None
    for timing in writes:
        assert timing.queued is queued and timing.caller_result == "committed"
        assert timing.priority == (WritePriority.FOREGROUND if queued else None)
        assert timing.connection_mode == ("reuse" if queued else "direct")
    assert _heard(store.database_path) == [second.id, first.id]
    with closing(open_connection(store.database_path, read_only=True)) as reader:
        row = reader.execute(
            "SELECT first_read_id, last_read_id FROM inbox_conversations"
        ).fetchone()
        assert tuple(row) == (first.id, third.id)


def test_cursor_conversion_and_sql_failure_cannot_mark_unread_messages(
    store: InboxStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = store.add(_message(1))
    assert saved is not None
    failure = ValueError("synthetic conversion")

    def fail(_row: sqlite3.Row) -> None:
        raise failure

    with monkeypatch.context() as context:
        context.setattr(inbox_store, "_message", fail)
        with pytest.raises(ValueError) as raised:
            store.read_latest_and_clear(saved.conversation, limit=1)
        assert raised.value is failure
    assert store.list_unread(saved.conversation) == [saved]
    with closing(open_connection(store.database_path)) as database:
        database.execute("""CREATE TRIGGER fail_cursor AFTER UPDATE OF last_read_id
            ON inbox_conversations BEGIN SELECT RAISE(ABORT, 'cursor failed'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="cursor failed"):
            store.read_latest_and_clear(saved.conversation, limit=1)
        assert store.list_unread(saved.conversation) == [saved]
        database.execute("DROP TRIGGER fail_cursor")
    assert store.read_latest_and_clear(saved.conversation, limit=1) == [saved]


def test_heard_rolls_back_cleanup_and_caps_by_intake_order(store: InboxStore) -> None:
    path = store.database_path
    first = store.add(_message(1))
    assert first is not None
    with closing(open_connection(path)) as database:
        with database:
            database.executemany(
                """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id,
                    sender_name, content, visibility, trust, mentioned, timestamp)
                    SELECT ?, conversation_id, ?, sender_id, sender_name, content,
                        visibility, trust, mentioned, timestamp FROM inbox_messages WHERE id=1""",
                ((i, str(i)) for i in range(2, 1003)),
            )
            database.execute("""CREATE TRIGGER fail_cleanup BEFORE DELETE ON inbox_heard
                BEGIN SELECT RAISE(ABORT, 'cleanup failed'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="cleanup failed"):
            store.note_heard(range(1002, 0, -1))
        assert not _heard(path)
        database.execute("DROP TRIGGER fail_cleanup")
    store.note_heard(range(1002, 0, -1))
    store.note_heard([500, 501, 500])
    assert _heard(path) == list(range(1000, 0, -1))
    store.mark_recalled(first.conversation, "500")
    store.note_heard([500])
    assert _heard(path) == [i for i in range(1000, 0, -1) if i != 500]


class _PausedQueue(DatabaseWriteQueue):
    """Pause in after_commit so the gate stays available to a racing direct writer."""

    def __init__(self, path: Path) -> None:
        self.accepted = Event()
        self.release = Event()
        super().__init__(path)
        self.blocker = super().submit(
            "test.pause", WritePriority.USER, lambda _: None, after_commit=self._pause
        )

    def _pause(self, _result: None) -> None:
        assert self.release.wait(5)

    def submit[Result](
        self,
        operation: str,
        priority: WritePriority,
        change: Callable[[sqlite3.Connection], Result],
        *,
        after_commit: Callable[[Result], None] | None = None,
    ) -> Future[Result]:
        receipt = super().submit(operation, priority, change, after_commit=after_commit)
        self.accepted.set()
        return receipt

    def close(self) -> None:
        self.release.set()
        super().close()
        self.blocker.result(5)


def test_pending_read_rechecks_recall_and_retains_later_arrival(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    direct = InboxStore(path, _clock())
    first = direct.add(_message(1))
    second = direct.add(_message(2))
    assert first and second
    earlier = ManualClock(_clock().now() - timedelta(days=1))
    writer = InboxStore(path, earlier)
    with ThreadPoolExecutor(max_workers=1) as pool, closing(_PausedQueue(path)) as queue:
        reader = InboxStore(path, _clock(), write_queue=queue)
        future = pool.submit(
            reader.read_latest_and_clear, first.conversation, limit=2, through=second.id
        )
        assert queue.accepted.wait(5)
        direct.mark_recalled(first.conversation, "2")
        late = writer.add(_message(3))
        assert late and late.timestamp < first.timestamp
        queue.release.set()
        assert future.result(5) == [first]
    assert direct.list_unread(first.conversation) == [late]


@pytest.mark.asyncio
async def test_cancelled_awaiter_preserves_accepted_heard_write(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    direct = InboxStore(path, _clock())
    first, second = direct.add(_message(1)), direct.add(_message(2))
    assert first and second
    queue = _PausedQueue(path)
    try:
        consumer = InboxStore(path, _clock(), write_queue=queue)
        identifiers = [second.id, first.id]
        task = asyncio.create_task(consumer.async_note_heard(identifiers))
        assert await asyncio.to_thread(queue.accepted.wait, 5)
        identifiers.clear()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert _heard(path) == []
    finally:
        await asyncio.to_thread(queue.close)
    assert _heard(path) == [second.id, first.id]
    assert queue.pending_snapshot() == (0, None)


def test_foreground_writes_reject_wrong_path_and_closed_queue(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    other = tmp_path / "other.db"
    with closing(DatabaseWriteQueue(path)) as queue:
        with pytest.raises(ValueError):
            InboxStore(other, _clock(), write_queue=queue)
        assert not other.exists()
        store = InboxStore(path, _clock(), write_queue=queue)
        message = store.add(_message(1))
        assert message
    with pytest.raises(RuntimeError, match="已关闭"):
        store.read_latest_and_clear(message.conversation, limit=1)
    with pytest.raises(RuntimeError, match="已关闭"):
        store.note_heard([message.id])
    assert _heard(path) == []
    assert store.list_unread(message.conversation) == [message]
