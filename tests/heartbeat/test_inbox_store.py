"""平台收件箱连续已读范围的持久化与旧库迁移。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.heartbeat import inbox_store
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel, VisibilityScope


def _clock() -> ManualClock:
    return ManualClock(datetime(2026, 11, 23, tzinfo=UTC))


def _message(sequence: int, group: str = "1", *, verified: bool = True) -> Perception:
    return Perception(
        "qq",
        "sender",
        str(sequence),
        VisibilityScope.PUBLIC,
        TrustLevel.VERIFIED_CONTACT if verified else TrustLevel.UNVERIFIED,
        route=MessageRoute("receiver", "group", group, str(sequence)),
    )


@pytest.mark.asyncio
async def test_only_actual_qq_intake_is_heard_across_restart(tmp_path: Path) -> None:
    clock, path = _clock(), tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    skipped = store.add(_message(1))
    heard = store.add(_message(2))
    outgoing = store.add_delivered(_message(3), sender_name="Bot")
    archived = store.archive(_message(4), sender_name="A", conversation_name="R", notice=False)
    notice = store.archive(_message(5), sender_name="A", conversation_name="R", notice=True)
    local = store.add(replace(_message(6), channel="local"))
    assert skipped and heard and outgoing and archived and notice and local
    store.mark_read([skipped.id, heard.id])
    now = clock.now()
    assert store.heard_messages(now, now, 10) == []
    await store.async_note_heard(
        row.id for row in (heard, heard, outgoing, archived, notice, local)
    )
    reopened = InboxStore(path, clock)
    assert [row.id for row in reopened.heard_messages(now, now, 10)] == [heard.id]
    assert reopened.heard_messages(now, now, 0) == []
    reopened.mark_recalled(heard.conversation, "2")
    await reopened.async_note_heard([heard.id, 999])
    assert reopened.heard_messages(now, now, 10) == []
    with closing(sqlite3.connect(path)) as db:
        assert [r[1] for r in db.execute("PRAGMA table_info(inbox_heard)")] == ["message_id"]
        assert db.execute("SELECT * FROM inbox_heard").fetchall() == []


@pytest.mark.asyncio
async def test_heard_time_filter_uses_originals_and_removes_deleted_references(
    tmp_path: Path,
) -> None:
    clock, path = _clock(), tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    now = clock.now()
    private = store.add(
        replace(
            _message(1),
            route=MessageRoute("receiver", "private", "sender", "1"),
            visibility=VisibilityScope.PRIVATE,
            source_timestamp=int(now.timestamp()) - 1,
        )
    )
    group = store.add(_message(2))
    assert private and group
    await store.async_note_heard([group.id, private.id])
    earlier = now - timedelta(seconds=1)
    assert store.heard_messages(earlier, now, 2) == [private, group]
    assert store.heard_messages(earlier, now, 1) == [group]
    assert store.heard_messages(earlier, now - timedelta(microseconds=1), 2) == [private]
    assert store.heard_messages(now, now, 2) == [group]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM inbox_messages WHERE id=?", (group.id,))
        assert db.execute("SELECT * FROM inbox_heard").fetchall() == [(private.id,)]


@pytest.mark.asyncio
async def test_heard_cap_uses_intake_order_independently_of_message_ids(tmp_path: Path) -> None:
    clock, path = _clock(), tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    assert store.add(_message(1))
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id,
                sender_name, content, visibility, trust, mentioned, timestamp)
            VALUES (?, 1, ?, 'sender', 'Friend', 'Hi', 'group', 'verified_contact', 0, ?)""",
            ((i, str(i), clock.now().isoformat()) for i in range(2, 1003)),
        )
    await store.async_note_heard(range(1002, 1, -1))
    await store.async_note_heard([1001, 1])
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM inbox_heard").fetchone() == (1000,)
        assert db.execute("SELECT COUNT(*) FROM inbox_messages").fetchone() == (1002,)
    assert [row.id for row in store.heard_messages(clock.now(), clock.now(), 2)] == [999, 1000]


def test_visible_unread_count_uses_partial_index_only_for_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    store.add(_message(1))
    captured: list[str] = []

    def trace(database: Path) -> sqlite3.Connection:
        connection = open_connection(database)
        connection.set_trace_callback(captured.append)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(inbox_store, "open_connection", trace)
        store.list_conversations(visible_to_user=True)
        store.list_conversations()
        store.list_unread_conversations()
        store.list_conversations(visible_to_user=True, include_affinity=True)
    visible, internal, unread, scored = captured
    index = "inbox_messages_visible_incoming"
    assert visible.count(index) == scored.count(index) == 1
    assert index not in internal and index not in unread
    assert all("affinity_evidence" not in statement for statement in (visible, internal, unread))
    with closing(open_connection(path, read_only=True)) as connection:
        plan = connection.execute("EXPLAIN QUERY PLAN " + scored).fetchall()
    (lookup,) = [row["detail"] for row in plan if index in row["detail"]]
    assert "SEARCH" in lookup and "conversation_id=?" in lookup and "rowid>?" in lookup
    (window,) = [row["id"] for row in plan if row["detail"] == "CO-ROUTINE recent"]
    assert any(
        row["parent"] == window
        and "SEARCH" in row["detail"]
        and "conversation_id=?" in row["detail"]
        for row in plan
    )


def test_affinity_reads_only_trusted_exchanges_on_the_same_route(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    first = store.add(_message(1))
    assert first
    store.add_delivered(_message(2), sender_name="Other account")
    assert store.list_conversations(include_affinity=True)[0].conversation_affinity == 0
    store.add_delivered(replace(_message(3), sender_id="receiver"), sender_name="Bot")
    store.add(_message(4, verified=False))
    store.add(replace(_message(5), sender_id="receiver"))
    store.archive(_message(6), sender_name="", conversation_name="", notice=True)
    store.archive(_message(7), sender_name="", conversation_name="", notice=False)
    store.add_delivered(replace(_message(8), sender_id="receiver"), sender_name="Bot")
    store.add(replace(_message(9), trust=TrustLevel.VERIFIED_USER))
    store.add(replace(_message(10), route=MessageRoute("other", "group", "1", "10")))
    store.add_delivered(replace(_message(11, "2"), sender_id="receiver"), sender_name="Bot")

    original = store.list_conversations()
    scored = store.list_conversations(include_affinity=True)
    assert [replace(row, conversation_affinity=0) for row in scored] == original
    assert [row.conversation_affinity for row in scored] == [0, 0, 10]
    store.mark_recalled(first.conversation, "9")
    assert store.list_conversations(include_affinity=True)[-1].conversation_affinity == 5


def test_affinity_uses_receipt_gap_and_legacy_timestamp(tmp_path: Path) -> None:
    clock = _clock()
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    store.add(_message(1))
    clock.advance(timedelta(minutes=30))
    store.add_delivered(
        replace(_message(2), sender_id="receiver", source_timestamp=1), sender_name="Bot"
    )
    clock.advance(timedelta(minutes=30, microseconds=1))
    store.add(_message(3))
    with closing(open_connection(path)) as database, database:
        database.execute("UPDATE inbox_messages SET received_at = NULL WHERE id = 1")
    assert store.list_conversations(include_affinity=True)[0].conversation_affinity == 5


def test_affinity_caps_and_limits_visible_records_before_direction_filter(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    for index in range(23):
        if index % 2:
            store.add_delivered(replace(_message(index), sender_id="receiver"), sender_name="Bot")
        else:
            store.add(_message(index))
    assert store.list_conversations(include_affinity=True)[0].conversation_affinity == 100
    for index in range(23, 85):
        store.archive(_message(index), sender_name="", conversation_name="", notice=True)
    assert store.list_conversations(include_affinity=True)[0].conversation_affinity == 5
    store.add(replace(_message(85), visibility=VisibilityScope.PRIVATE))
    assert store.list_conversations(include_affinity=True)[0].conversation_affinity == 0
    (visible,) = store.list_conversations(visible_to_user=True, include_affinity=True)
    assert visible.conversation_affinity == 5


def test_visible_unread_count_tracks_cursor_visibility_and_recalls(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(replace(_message(1), visibility=VisibilityScope.USER_ONLY))
    group = store.add(replace(_message(2), visibility=VisibilityScope.GROUP))
    public = store.add(_message(3))
    hidden = store.add(replace(_message(4), visibility=VisibilityScope.PRIVATE))
    assert first and group and public and hidden
    store.add_delivered(_message(5), sender_name="Bot")
    archived = store.archive(_message(6), sender_name="Sender", conversation_name="", notice=False)
    assert archived

    (catalog,) = store.list_conversations(visible_to_user=True)
    assert catalog.unread_count == 3 and catalog.last_message_id == archived.id
    assert catalog.last_message_preview == "Sender：6"
    assert store.list_conversations()[0].unread_count == 4
    store.mark_read([first.id])
    assert store.list_conversations(visible_to_user=True)[0].unread_count == 2
    store.mark_recalled(group.conversation, "2")
    assert store.list_conversations(visible_to_user=True)[0].unread_count == 1
    store.mark_read([public.id])
    assert store.list_conversations(visible_to_user=True)[0].unread_count == 0
    assert store.list_unread(public.conversation) == [hidden]

    newest = store.add(_message(7))
    assert newest
    reopened = InboxStore(path, _clock())
    (visible,) = reopened.list_conversations(visible_to_user=True)
    assert visible.unread_count == 1 and visible.last_message_id == newest.id
    assert reopened.list_unread_conversations()[0].unread_count == 2


def test_priority_confirmation_keeps_older_unread_and_other_conversations(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(_message(1, verified=False))
    other = store.add(_message(2, "2"))
    priority = store.add(_message(3))
    newest = store.add(_message(4))
    assert first and other and priority and newest

    assert [entry.key for entry in store.list_unread_conversations()] == [
        first.conversation,
        other.conversation,
    ]
    assert store.attention_queries.list_priority_unread(
        first.conversation, ("sender",), limit=1
    ) == [priority]
    assert store.attention_queries.list_priority_unread(
        first.conversation, ("sender",), after_id=priority.id, limit=1
    ) == [newest]
    store.mark_read([priority.id, newest.id])
    reopened = InboxStore(path, _clock())
    assert reopened.list_unread(first.conversation) == [first, priority, newest]
    reopened.mark_read([priority.id, first.id, priority.id])
    assert reopened.list_unread(first.conversation) == [newest]
    assert reopened.list_unread(other.conversation) == [other]
    assert [entry.id for entry in reopened.list_messages(first.conversation, limit=1)] == [
        newest.id
    ]
    assert [
        entry.status for entry in reopened.list_messages(first.conversation, before_id=newest.id)
    ] == ["read", "read"]


def test_list_mentioned_unread_filters_verified_unread_and_paginates(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    first = store.add(replace(_message(1), mentioned=True))
    unmentioned = store.add(_message(2))
    unverified = store.add(replace(_message(3, verified=False), mentioned=True))
    later = store.add(replace(_message(4), mentioned=True))
    other_group = store.add(replace(_message(5, "2"), mentioned=True))
    assert first and unmentioned and unverified and later and other_group

    conversation = first.conversation
    assert store.attention_queries.list_mentioned_unread(conversation, limit=1) == [first]
    assert store.attention_queries.list_mentioned_unread(
        conversation, after_id=first.id, limit=1
    ) == [later]
    assert store.attention_queries.list_mentioned_unread(conversation, after_id=later.id) == []
    store.mark_read([first.id])
    assert store.attention_queries.list_mentioned_unread(conversation) == [later]


def test_list_attention_unread_combines_senders_mentions_and_paginates(tmp_path: Path) -> None:
    """D149：特别关心和提及同档，双重身份计一次，绑定用户仍最先。"""
    store = InboxStore(tmp_path / "inbox.db", _clock())

    def save(
        number: int,
        *,
        sender: str = "sender",
        mentioned: bool = False,
        group: str = "1",
        verified: bool = True,
    ):
        entry = store.add(
            replace(
                _message(number, group, verified=verified),
                sender_id=sender,
                mentioned=mentioned,
            )
        )
        assert entry is not None
        return entry

    mention_old = save(1, mentioned=True)
    owner = save(2, sender="owner")
    mention_later = save(3, mentioned=True)
    unverified = save(4, mentioned=True, sender="stranger", verified=False)
    owner_mentioned = save(5, sender="owner", mentioned=True)
    ordinary = save(6)
    other_group = save(7, sender="owner", mentioned=True, group="2")
    special = save(8, sender="friend")
    special_mentioned = save(9, sender="friend", mentioned=True)
    conversation = owner.conversation
    attention = store.attention_queries

    assert attention.list_attention_unread(conversation, ["owner"]) == [
        owner,
        owner_mentioned,
        mention_old,
        mention_later,
        special_mentioned,
    ]
    first = attention.list_attention_unread(conversation, ["owner"], limit=2)
    assert first == [owner, owner_mentioned]
    assert attention.list_attention_unread(
        conversation, ["owner"], after=(0, owner_mentioned.id), limit=2
    ) == [mention_old, mention_later]
    assert attention.list_attention_unread(
        conversation, ["owner"], after=(0, owner.id), limit=2
    ) == [
        owner_mentioned,
        mention_old,
    ]
    assert attention.list_attention_unread(conversation, []) == [
        mention_old,
        mention_later,
        owner_mentioned,
        special_mentioned,
    ]
    assert unverified.id not in {row.id for row in first}
    assert ordinary.id not in {row.id for row in first}
    assert other_group.id not in {row.id for row in first}
    assert attention.list_attention_unread(conversation, ["owner"], special_senders=["friend"]) == [
        owner,
        owner_mentioned,
        mention_old,
        mention_later,
        special,
        special_mentioned,
    ]
    assert attention.list_attention_unread(
        conversation, ["owner"], special_senders=["friend"], after=(1, mention_later.id), limit=2
    ) == [special, special_mentioned]


def test_query_split_observes_transaction_and_keeps_cursors(tmp_path: Path) -> None:
    clock, path = _clock(), tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    older = store.add(replace(_message(41), sender_id="friend"))
    owner = store.add(replace(_message(42), sender_id="owner", trust=TrustLevel.VERIFIED_USER))
    overlap = store.add(replace(_message(43), sender_id="friend", mentioned=True))
    assert older and owner and overlap
    key, visibility = owner.conversation, VisibilityScope.PUBLIC
    attention, summary = store.attention_queries, store.summary_queries
    unread = store.list_unread(key)
    assert unread == [older, owner, overlap]

    def check_attention() -> None:
        assert attention.list_mention_conversations(
            special_accounts=[("qq", "friend")], pending_ids=[overlap.id]
        ) == [(key, overlap.conversation_name, 1, 1)]
        first = attention.list_attention_unread(
            key, ["owner"], special_senders=["friend"], newest_contacts=True, limit=2
        )
        assert first == [owner, overlap]
        assert attention.list_attention_unread(
            key, ["owner"], special_senders=["friend"], newest_contacts=True, after=(1, overlap.id)
        ) == [older]

    check_attention()
    with closing(open_connection(path)) as conn:
        assert summary.summary_evidence(conn, key, visibility, overlap.id, "43") == overlap
        assert summary.summary_evidence(conn, key, visibility, owner.id, "43") is None
        conn.execute("BEGIN IMMEDIATE")
        assert store.archive_chat_window(conn, key, overlap.id + 1, 1) == {overlap.id}
        assert summary.summary_evidence(conn, key, visibility, overlap.id, "43") is None
        assert summary.summary_window(key, visibility, 0, 3, connection=conn) == (
            older,
            owner,
        )
        conn.rollback()
        assert summary.summary_evidence(conn, key, visibility, overlap.id, "43") == overlap
    assert summary.summary_window(key, visibility, 0, 3) == tuple(unread)
    check_attention()
    assert store.list_unread(key) == unread
    assert store.heard_messages(clock.now(), clock.now(), 3) == []


def test_message_time_windows_keep_fractional_second_boundaries(tmp_path: Path) -> None:
    clock = _clock()
    store = InboxStore(tmp_path / "inbox.db", clock)
    base = datetime(2026, 11, 23, 0, 0, 0, tzinfo=UTC)
    clock.advance(timedelta(milliseconds=799))
    before_start = store.add(replace(_message(0), mentioned=True))
    clock.advance(timedelta(milliseconds=800))
    at_start = store.add(replace(_message(1), mentioned=True))
    clock.advance(timedelta(milliseconds=100))
    inside = store.add(replace(_message(2), mentioned=True))
    clock.advance(timedelta(milliseconds=100))
    at_end = store.add(replace(_message(3), mentioned=True))
    clock.advance(timedelta(milliseconds=1))
    outside = store.add(replace(_message(4), mentioned=True))
    assert before_start and at_start and inside and at_end and outside

    conversation = at_start.conversation
    lower = base + timedelta(milliseconds=800)
    unread = store.attention_queries.list_attention_unread(conversation, (), min_timestamp=lower)
    assert [row.id for row in unread] == [at_start.id, inside.id, at_end.id, outside.id]
    assert at_end.received_at is not None and outside.received_at is not None
    assert store.count_recent_messages(conversation, since=lower, now=at_end.received_at) == 3
    assert store.count_recent_messages(conversation, since=lower, now=outside.received_at) == 4


def test_sparse_legacy_migration_preserves_unread_and_message_ids(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(_message(1))
    second = store.add(_message(2))
    third = store.add(_message(3))
    other = store.add(_message(4, "2"))
    assert first and second and third and other
    with closing(open_connection(path)) as database, database:
        database.execute("ALTER TABLE inbox_conversations DROP COLUMN first_read_id")
        database.execute("ALTER TABLE inbox_conversations DROP COLUMN last_read_id")
        database.execute("ALTER TABLE inbox_messages ADD COLUMN is_read INTEGER NOT NULL DEFAULT 0")
        database.execute(
            "UPDATE inbox_messages SET is_read = 1 WHERE id IN (?, ?, ?)",
            (first.id, third.id, other.id),
        )
        database.execute(
            "CREATE INDEX inbox_messages_unread ON inbox_messages(conversation_id, is_read, id)"
        )

    reopened = InboxStore(path, _clock())
    history = reopened.list_messages(first.conversation)
    assert [(entry.id, entry.status) for entry in history] == [
        (third.id, "unread"),
        (second.id, "unread"),
        (first.id, "read"),
    ]
    assert reopened.list_unread(other.conversation) == []
    assert reopened.add(third.perception) is None
    assert InboxStore(path, _clock()).list_messages(first.conversation) == history
    with closing(open_connection(path)) as database:
        assert "is_read" not in {
            row["name"] for row in database.execute("PRAGMA table_info(inbox_messages)")
        }
        assert [
            tuple(row)
            for row in database.execute(
                "SELECT first_read_id, last_read_id FROM inbox_conversations ORDER BY id"
            )
        ] == [(first.id, first.id), (other.id, other.id)]


def test_concurrent_acknowledgment_and_duplicate_delivery(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(_message(1))
    assert first is not None
    barrier = Barrier(3, timeout=5)

    def confirm() -> None:
        barrier.wait()
        store.mark_read([first.id])

    def receive() -> bool:
        barrier.wait()
        return store.add(_message(2)) is not None

    with ThreadPoolExecutor(max_workers=3) as executor:
        confirmed = executor.submit(confirm)
        deliveries = [executor.submit(receive) for _ in range(2)]
        confirmed.result()
        assert sum(delivery.result() for delivery in deliveries) == 1

    reopened = InboxStore(path, _clock())
    assert [
        (entry.perception.content, entry.status)
        for entry in reopened.list_messages(first.conversation)
    ] == [("2", "unread"), ("1", "read")]


def test_read_window_marks_only_selected_route_through_entry_watermark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    oldest = store.add(_message(1))
    other_group = store.add(_message(2, "2"))
    another = _message(3)
    assert another.route is not None
    other_account = store.add(replace(another, route=replace(another.route, account_id="other")))
    middle = store.add(_message(4))
    newest = store.add(_message(5))
    assert oldest and middle and newest and other_group and other_account

    snapshot_taken = Event()
    writer_started = Event()
    reconstruct = inbox_store._message

    def observe_snapshot(row: inbox_store.Row) -> inbox_store.InboxMessage:
        if row["id"] == middle.id:
            snapshot_taken.set()
            assert writer_started.wait(timeout=2)
        return reconstruct(row)

    def receive() -> inbox_store.InboxMessage | None:
        assert snapshot_taken.wait(timeout=2)
        writer_started.set()
        return store.add(_message(6))

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as executor:
        patch.setattr(inbox_store, "_message", observe_snapshot)
        pending = executor.submit(receive)
        assert store.read_window(oldest.conversation, limit=2) == [oldest, middle]
        late = pending.result(timeout=2)

    assert late is not None
    assert store.list_unread(oldest.conversation) == [newest, late]
    assert store.list_unread(other_group.conversation) == [other_group]
    assert store.list_unread(other_account.conversation) == [other_account]


def test_read_window_does_not_skip_unread_when_limit_smaller(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    saved = []
    for number in range(1, 6):
        entry = store.add(_message(number))
        assert entry is not None
        saved.append(entry)
    conversation = saved[0].conversation

    assert [entry.perception.content for entry in store.read_window(conversation, limit=2)] == [
        "1",
        "2",
    ]
    assert [entry.perception.content for entry in store.list_unread(conversation)] == [
        "3",
        "4",
        "5",
    ]
    assert [entry.perception.content for entry in store.read_window(conversation, limit=2)] == [
        "3",
        "4",
    ]
    assert [entry.perception.content for entry in store.list_unread(conversation)] == ["5"]


def test_read_latest_and_clear_returns_newest_batch_and_drops_older_unread(tmp_path: Path) -> None:
    """D145：只读最新一批，返回按时间升序，更早未读一并标已读。"""
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    saved = []
    for number in range(1, 7):
        entry = store.add(_message(number))
        assert entry is not None
        saved.append(entry)
    other = store.add(_message(7, "2"))
    assert other is not None
    conversation = saved[0].conversation

    latest = store.read_latest_and_clear(conversation, limit=2)

    assert [entry.perception.content for entry in latest] == ["5", "6"]
    assert [entry.perception.content for entry in store.list_unread(conversation)] == []
    assert [entry.perception.content for entry in store.list_unread(other.conversation)] == ["7"]
    reopened = InboxStore(path, _clock())
    assert [entry.status for entry in reopened.list_messages(conversation)] == [
        "read",
        "read",
        "read",
        "read",
        "read",
        "read",
    ]
    with closing(open_connection(path)) as database:
        [row] = database.execute(
            "SELECT first_read_id, last_read_id FROM inbox_conversations WHERE recipient_id = '1'"
        )
    assert tuple(row) == (saved[0].id, saved[-1].id)


def test_read_latest_and_clear_without_unread_keeps_the_watermark(tmp_path: Path) -> None:
    """没有未读时返回空、不改水位；已读消息不会重新变成未读。"""
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(_message(1))
    assert first is not None
    store.mark_read([first.id])
    with closing(open_connection(path)) as database:
        [before] = database.execute("SELECT first_read_id, last_read_id FROM inbox_conversations")

    assert store.read_latest_and_clear(first.conversation, limit=5) == []

    with closing(open_connection(path)) as database:
        [after] = database.execute("SELECT first_read_id, last_read_id FROM inbox_conversations")
    assert tuple(after) == tuple(before)
    assert store.list_unread(first.conversation) == []
    second = store.add(_message(2))
    assert second is not None
    assert store.list_unread(first.conversation) == [second]


def test_read_latest_and_clear_limit_larger_than_unread_returns_all(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    saved = []
    for number in range(1, 4):
        entry = store.add(_message(number))
        assert entry is not None
        saved.append(entry)
    conversation = saved[0].conversation

    assert [
        entry.perception.content for entry in store.read_latest_and_clear(conversation, limit=10)
    ] == ["1", "2", "3"]
    assert store.list_unread(conversation) == []
    with closing(open_connection(tmp_path / "inbox.db")) as database:
        [row] = database.execute(
            "SELECT last_read_id FROM inbox_conversations WHERE recipient_id = '1'"
        )
    assert row[0] == saved[-1].id


def test_read_latest_and_clear_keeps_skipped_messages_in_read_history(tmp_path: Path) -> None:
    """被跳过标已读的消息仍在收件箱与已读历史里，可按关键字查回（D145 第四条）。"""
    store = InboxStore(tmp_path / "inbox.db", _clock())
    saved = []
    for number in range(1, 6):
        entry = store.add(_message(number))
        assert entry is not None
        saved.append(entry)
    conversation = saved[0].conversation

    assert [
        entry.perception.content for entry in store.read_latest_and_clear(conversation, limit=1)
    ] == ["5"]
    assert store.list_unread(conversation) == []
    history = store.list_read_history(
        conversation,
        VisibilityScope.PUBLIC,
        before_id=None,
        keyword=None,
        limit=10,
    )
    assert [entry.perception.content for entry in history] == ["5", "4", "3", "2", "1"]
    skipped = store.list_read_history(
        conversation,
        VisibilityScope.PUBLIC,
        before_id=None,
        keyword="2",
        limit=10,
    )
    assert [entry.perception.content for entry in skipped] == ["2"]
    assert [entry.status for entry in store.list_messages(conversation)] == [
        "read",
        "read",
        "read",
        "read",
        "read",
    ]


def test_read_latest_and_clear_only_advances_to_the_newest_incoming(tmp_path: Path) -> None:
    """水位以最大入站消息为准；之后的外发消息不会让新来信变成未读。"""
    store = InboxStore(tmp_path / "inbox.db", _clock())
    first = store.add(_message(1))
    second = store.add(_message(2))
    assert first and second
    conversation = first.conversation

    assert [entry.id for entry in store.read_latest_and_clear(conversation, limit=10)] == [
        first.id,
        second.id,
    ]
    store.add_delivered(_message(3), sender_name="bot")
    assert store.list_unread(conversation) == []
    third = store.add(_message(4))
    assert third is not None
    assert store.list_unread(conversation) == [third]


def test_find_platform_message_matches_complete_route_without_reading(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    incoming = store.add(_message(1, "1"))
    other_group = store.add(_message(1, "2"))
    assert incoming and other_group

    assert store.find_platform_message(incoming.conversation, "1") == incoming
    assert store.find_platform_message(incoming.conversation, "2") is None
    assert store.list_unread(incoming.conversation) == [incoming]

    store.add_delivered(_message(3, "1"), sender_name="bot")
    outgoing = store.find_platform_message(incoming.conversation, "3")
    assert outgoing is not None and outgoing.direction == "outgoing"

    store.archive(
        replace(_message(4, "1"), content="平台事件"),
        sender_name="system",
        conversation_name="群 1",
        notice=True,
    )
    assert store.find_platform_message(incoming.conversation, "4") is None


def test_delivered_replies_only_follows_own_remaining_direct_segments(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", _clock())
    source = store.add(_message(1))
    assert source is not None
    for number, group, sender, origin in (
        (2, "1", "receiver", "1"),
        (3, "1", "receiver", "1"),
        (4, "1", "receiver", None),
        (5, "1", "sender", "1"),
        (6, "2", "receiver", "1"),
        (7, "1", "receiver", "9"),
    ):
        store.add_delivered(
            replace(_message(number, group), sender_id=sender, source_message_id=origin),
            sender_name="bot",
        )
    store.mark_recalled(source.conversation, "3")
    assert [
        row.perception.content for row in store.delivered_replies(source.conversation, "1")
    ] == ["2"]


def test_mark_recalled_hides_existing_and_future_platform_original(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    message = store.add(_message(1))
    assert message is not None

    store.mark_recalled(message.conversation, "1")
    store.mark_recalled(message.conversation, "1")
    assert store.find_platform_message(message.conversation, "1") is None
    [retained] = store.list_messages(message.conversation)
    assert retained.direction == "recalled" and retained.id == message.id
    assert store.list_unread(message.conversation) == []

    store.mark_recalled(message.conversation, "2")
    assert store.add(_message(2)) is None
    assert store.find_platform_message(message.conversation, "2") is None


def test_global_history_revision_follows_exclusions_across_conversations(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(_message(1))
    other = store.add(_message(1, "2"))
    assert first is not None and other is not None
    assert store.global_history_revision() == 0
    assert store.working_memory_revision() == 0

    store.mark_recalled(first.conversation, "1")
    recalled = store.history_revision(first.conversation)
    assert store.global_history_revision() == recalled > 0
    assert store.history_revision(other.conversation) == 0
    store.mark_recalled(first.conversation, "1")
    assert store.global_history_revision() == recalled

    store.mark_recalled(other.conversation, "1")
    reopened = InboxStore(path, _clock())
    assert reopened.global_history_revision() == reopened.history_revision(other.conversation)
    assert reopened.global_history_revision() > recalled
    assert reopened.history_revision(first.conversation) == recalled
    assert not reopened.exclusions.current(recalled)
    assert reopened.exclusions.current(reopened.global_history_revision())
    assert reopened.working_memory_revision() == 0
    assert reopened.exclusions.working_current(0)
    store.exclusions.committed(recalled)
    assert not store.exclusions.current(recalled)


def test_mark_read_after_clearing_is_idempotent_and_keeps_the_watermark(tmp_path: Path) -> None:
    """D145：清空后再对已读 id 走 mark_read，不报错、不把水位拉回。"""
    path = tmp_path / "inbox.db"
    store = InboxStore(path, _clock())
    first = store.add(_message(1))
    second = store.add(_message(2))
    assert first and second
    conversation = first.conversation
    assert [entry.id for entry in store.read_latest_and_clear(conversation, limit=1)] == [second.id]

    store.mark_read([first.id, second.id])
    with closing(open_connection(path)) as database:
        [row] = database.execute("SELECT last_read_id FROM inbox_conversations")
    assert row[0] == second.id
    assert store.list_unread(conversation) == []

    later = store.add(_message(3))
    assert later is not None
    store.mark_read([first.id, second.id])
    with closing(open_connection(path)) as database:
        [row] = database.execute("SELECT last_read_id FROM inbox_conversations")
    assert row[0] == second.id
    assert store.list_unread(conversation) == [later]
