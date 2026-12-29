"""Queue and transaction boundaries for actual intake, read cursors and cancellation."""

import asyncio
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Event
from typing import cast

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    ensure_not_in_write_transaction,
    open_connection,
    remove_write_timing_observer,
)
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.heartbeat import inbox_store
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.perception import (
    ForwardLayer,
    ForwardMediaSlot,
    MediaReference,
    MessageComponent,
    VisibilityScope,
)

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


def test_component_conversion_scope_and_forward_round_trip(
    store: InboxStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    convert = inbox_store.asdict
    seen: list[str] = []

    def observe(
        component: MessageComponent,
        *,
        dict_factory: Callable[[list[tuple[str, object]]], dict[str, object]],
    ) -> dict[str, object]:
        if component.kind == "reply":
            with pytest.raises(RuntimeError, match="不可嵌套"):
                ensure_not_in_write_transaction(store.database_path, "test.reply")
        else:
            ensure_not_in_write_transaction(store.database_path, "test.independent")
        seen.append(component.kind)
        return convert(component, dict_factory=dict_factory)

    monkeypatch.setattr(inbox_store, "asdict", observe)
    independent = replace(
        _message(1),
        sender_id="original",
        attachments=(MediaReference("image", "synthetic", name="picture"),),
        components=(
            MessageComponent("text", 0, text="synthetic"),
            MessageComponent("image", 1, attachment_index=0),
            MessageComponent(
                "forward",
                2,
                text="forward",
                forward_id="root",
                attachment_indices=(0,),
                forward_children=(
                    ForwardLayer("nested", "child"),
                    ForwardLayer(
                        "[图片·附件 1]",
                        "picture-child",
                        media_slots=(ForwardMediaSlot(0, len("[图片·附件 1]"), 0),),
                    ),
                ),
            ),
        ),
        source_timestamp=int(_clock().now().timestamp()) - 60,
    )
    saved = store.add(independent)
    assert saved and saved.perception == independent
    assert store.get_message_by_id(saved.id) == saved
    assert saved.timestamp == _clock().now() - timedelta(seconds=60)
    assert saved.received_at == _clock().now()
    assert store.add(replace(_message(1, "2"), sender_id="different"))
    assert store.add(replace(_message(2), visibility=VisibilityScope.PRIVATE))
    reply = (
        MessageComponent("reply", 0, target_message_id="1"),
        MessageComponent("reply", 1, target_message_id="2"),
    )
    quoted = store.add(replace(_message(3), components=reply))
    assert quoted and quoted.perception.components == (
        replace(reply[0], target_account_id="original"),
        reply[1],
    )
    store.mark_recalled(saved.conversation, "1")
    recalled = store.add(replace(_message(4), components=reply))
    assert recalled and recalled.perception.components == reply
    assert seen == ["text", "image", "forward", "reply", "reply", "reply", "reply"]


def test_exclusion_still_precedes_invalid_components_and_duplicate_check(store: InboxStore) -> None:
    first = store.add(_message(1), conversation_name="initial")
    assert first is not None
    invalid = (MessageComponent("text", 0, text=cast(str, object())),)
    store.mark_recalled(first.conversation, "2")
    assert store.add(replace(_message(2), components=invalid)) is None
    for number in (1, 3):
        with pytest.raises(TypeError, match="JSON serializable"):
            store.add(replace(_message(number), components=invalid), conversation_name="rollback")
    assert store.list_messages(first.conversation) == [first]
    assert store.committed_message_id() == store.message_high_water() == first.id


def test_add_rolls_back_conversion_but_never_replays_publication_failure(
    store: InboxStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    published: list[int] = []
    committed = store._message_committed
    conversion = ValueError("synthetic conversion")
    publication = RuntimeError("synthetic publication")

    def fail(_row: sqlite3.Row) -> None:
        assert store.committed_message_id() == 1
        raise conversion

    def record(message: InboxMessage | None) -> None:
        if message is None:
            return
        ensure_not_in_write_transaction(store.database_path, "test.notify")
        assert store.message_high_water() == message.id
        assert store.committed_message_id() == message.id - 1
        committed(message)
        published.append(message.id)
        if message.id == 2:
            raise publication

    monkeypatch.setattr(store, "_message_committed", record)
    first = store.add(_message(1))
    assert first is not None and first.id == 1
    assert store.add(_message(1)) is None
    with monkeypatch.context() as context:
        context.setattr(inbox_store, "_message", fail)
        with pytest.raises(ValueError) as raised:
            store.add(_message(2))
        assert raised.value is conversion
    assert published == [1] and store.list_messages(first.conversation) == [first]
    assert store.committed_message_id() == store.message_high_water() == 1
    earlier = _clock().now() - timedelta(days=1)
    monkeypatch.setattr(store._clock, "now", lambda: earlier)
    with pytest.raises(RuntimeError) as failed_publication:
        store.add(_message(2))
    assert failed_publication.value is publication
    assert published == [1, 2]
    assert store.committed_message_id() == store.message_high_water() == 2
    third = store.add(_message(3))
    assert third and third.id == 3 and third.timestamp < first.timestamp
    assert published == [1, 2, 3]
    reopened = InboxStore(store.database_path, _clock())
    assert [row.id for row in reopened.list_unread(first.conversation)] == [1, 2, 3]
    assert reopened.committed_message_id() == 3


def test_quote_rechecks_recall_after_submission(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    owner = InboxStore(path, _clock())
    original = owner.add(_message(1))
    assert original is not None
    reply = MessageComponent("reply", 0, target_message_id="1")
    with ThreadPoolExecutor(max_workers=1) as pool, closing(_PausedQueue(path)) as queue:
        writer = InboxStore(path, _clock(), write_queue=queue)
        pending = pool.submit(writer.add, replace(_message(2), components=(reply,)))
        assert queue.accepted.wait(5)
        owner.mark_recalled(original.conversation, "1")
        queue.release.set()
        saved = pending.result(5)
        assert saved and saved.perception.components == (reply,)
