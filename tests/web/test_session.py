"""网页登录状态的测试（D63 第 7 条）。"""

import asyncio
import sqlite3
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Any

import pytest

import aureus.web.session as session_module
from aureus.common import ManualClock
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.web import SessionStore

SESSION_DAYS = 7
START = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(START)


@pytest.fixture
def store(tmp_path: Path, clock: ManualClock) -> Iterator[SessionStore]:
    opened = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    opened.open()
    yield opened
    opened.close()


@pytest.mark.asyncio
async def test_created_token_is_valid(store: SessionStore) -> None:
    token = store.create()
    assert await store.touch(token) is True


def test_tokens_are_unique_and_unguessable(store: SessionStore) -> None:
    tokens = {store.create() for _ in range(20)}
    assert len(tokens) == 20
    assert all(len(token) >= 40 for token in tokens)


def test_database_never_holds_the_plain_token(tmp_path: Path, store: SessionStore) -> None:
    token = store.create()
    conn = sqlite3.connect(tmp_path / "aureus.db")
    try:
        rows = conn.execute("SELECT token_hash, created_at, last_active_at FROM web_sessions")
        dumped = " ".join(str(value) for row in rows for value in row)
    finally:
        conn.close()
    assert token not in dumped


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["", "nonsense", "x" * 1000])
async def test_unknown_empty_and_oversized_tokens_are_rejected(
    store: SessionStore, bad: str
) -> None:
    store.create()
    assert await store.touch(bad) is False


@pytest.mark.asyncio
async def test_each_use_renews_from_the_last_activity(
    store: SessionStore, clock: ManualClock
) -> None:
    token = store.create()
    for _ in range(3):  # 每 6 天用一次：总共 18 天，仍然有效
        clock.advance(timedelta(days=SESSION_DAYS - 1))
        assert await store.touch(token) is True


@pytest.mark.asyncio
async def test_token_expires_after_the_lifetime_without_activity(
    store: SessionStore, clock: ManualClock
) -> None:
    token = store.create()
    clock.advance(timedelta(days=SESSION_DAYS) - timedelta(seconds=1))
    assert await store.touch(token) is True  # 差一秒到期，还有效，并续期
    clock.advance(timedelta(days=SESSION_DAYS))
    assert await store.touch(token) is False
    assert await store.touch(token) is False  # 过期的已经删掉，再试仍然无效


@pytest.mark.asyncio
async def test_expiry_boundary_is_exact(store: SessionStore, clock: ManualClock) -> None:
    token = store.create()
    clock.advance(timedelta(days=SESSION_DAYS))
    assert await store.touch(token) is False  # 刚好满 7 天就算过期，不多给


@pytest.mark.asyncio
async def test_devices_are_timed_independently(store: SessionStore, clock: ManualClock) -> None:
    phone = store.create()
    laptop = store.create()
    clock.advance(timedelta(days=5))
    assert await store.touch(laptop) is True  # 只有电脑在用
    clock.advance(timedelta(days=3))  # 手机已经 8 天没动
    assert await store.touch(phone) is False
    assert await store.touch(laptop) is True


@pytest.mark.asyncio
async def test_revoke_ends_only_that_device(store: SessionStore) -> None:
    phone = store.create()
    laptop = store.create()
    store.revoke(phone)
    assert await store.touch(phone) is False
    assert await store.touch(laptop) is True


def test_revoke_of_unknown_token_is_harmless(store: SessionStore) -> None:
    store.revoke("never-issued")


@pytest.mark.asyncio
async def test_revoke_all_ends_every_device(store: SessionStore) -> None:
    tokens = [store.create() for _ in range(3)]
    assert store.revoke_all() == 3
    for token in tokens:
        assert await store.touch(token) is False
    assert store.revoke_all() == 0


@pytest.mark.asyncio
async def test_purge_removes_only_expired_sessions(store: SessionStore, clock: ManualClock) -> None:
    old = store.create()
    clock.advance(timedelta(days=SESSION_DAYS + 1))
    fresh = store.create()  # 新建时也会顺手清理
    assert store.purge_expired() == 0
    assert await store.touch(old) is False
    assert await store.touch(fresh) is True


@pytest.mark.asyncio
async def test_sessions_survive_a_restart(tmp_path: Path, clock: ManualClock) -> None:
    first = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    first.open()
    token = first.create()
    first.close()
    second = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    second.open()
    try:
        assert await second.touch(token) is True
    finally:
        second.close()


@pytest.mark.asyncio
async def test_open_twice_is_harmless(store: SessionStore) -> None:
    store.open()
    assert await store.touch(store.create()) is True


def test_using_a_store_that_is_not_open_raises(tmp_path: Path, clock: ManualClock) -> None:
    closed = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    with pytest.raises(RuntimeError, match="还没有打开"):
        closed.create()


@pytest.mark.asyncio
async def test_touch_does_not_block_event_loop(tmp_path: Path, clock: ManualClock) -> None:
    store = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    store.open()
    blocker = sqlite3.connect(tmp_path / "aureus.db", timeout=1)
    try:
        token = store.create()
        clock.advance(timedelta(seconds=31))  # 越过合并窗口，这次 touch 会异步写库
        blocker.execute("BEGIN IMMEDIATE")
        assert await asyncio.wait_for(store.touch(token), 1.0) is True
        blocker.rollback()
        assert await asyncio.to_thread(store.flush_pending, 5.0)
        with sqlite3.connect(tmp_path / "aureus.db") as conn:
            row = conn.execute("SELECT last_active_at FROM web_sessions").fetchone()
        assert row is not None
        assert datetime.fromisoformat(row[0]) == START + timedelta(seconds=31)
    finally:
        store.close()
        blocker.close()


@pytest.mark.asyncio
async def test_revoke_wins_against_touch_already_waiting_to_write(
    tmp_path: Path, store: SessionStore, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = store.create()
    clock.advance(timedelta(seconds=31))
    write_started = Event()
    release_write = Event()
    original_write = store._write_last_active

    def delayed_write(session_id: int, moment: datetime) -> None:
        write_started.set()
        assert release_write.wait(timeout=3)
        original_write(session_id, moment)

    monkeypatch.setattr(store, "_write_last_active", delayed_write)
    try:
        assert await store.touch(token) is True
        assert await asyncio.to_thread(write_started.wait, 3)
        await asyncio.to_thread(store.revoke, token)
        release_write.set()
        assert await asyncio.to_thread(store.flush_pending, 3.0)
        assert await store.touch(token) is False
        with sqlite3.connect(tmp_path / "aureus.db") as conn:
            assert conn.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0] == 0
    finally:
        release_write.set()


@pytest.mark.asyncio
async def test_touch_writes_at_most_once_per_throttle_window(
    store: SessionStore,
    clock: ManualClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = store.create()
    writes: list[datetime] = []
    original = store._write_last_active

    def counting(session_id: int, moment: datetime) -> None:
        writes.append(moment)
        original(session_id, moment)

    monkeypatch.setattr(store, "_write_last_active", counting)
    clock.advance(timedelta(seconds=31))
    for _ in range(5):
        assert await store.touch(token) is True
        clock.advance(timedelta(seconds=5))
    assert await asyncio.to_thread(store.flush_pending, 3.0)
    assert len(writes) == 1
    clock.advance(timedelta(seconds=10))  # 距上次写入正好 30 秒
    assert await store.touch(token) is True
    assert await asyncio.to_thread(store.flush_pending, 3.0)
    assert len(writes) == 2


@pytest.mark.asyncio
async def test_close_drains_pending_touch_writes(tmp_path: Path, clock: ManualClock) -> None:
    db_path = tmp_path / "aureus.db"
    first = SessionStore(db_path, clock, SESSION_DAYS)
    first.open()
    token = first.create()
    clock.advance(timedelta(seconds=31))
    assert await first.touch(token) is True
    first.close()

    with sqlite3.connect(db_path) as conn:
        row = conn.execute("SELECT last_active_at FROM web_sessions").fetchone()
    assert row is not None
    assert datetime.fromisoformat(row[0]) == START + timedelta(seconds=31)


def test_is_active_uses_memory_after_first_read(
    tmp_path: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    first.open()
    token = first.create()
    first.close()
    second = SessionStore(tmp_path / "aureus.db", clock, SESSION_DAYS)
    second.open()
    original = session_module.open_connection
    reads: list[str] = []

    def counted(path: Path, **kwargs: Any) -> Any:
        reads.append(str(path))
        return original(path, **kwargs)

    monkeypatch.setattr(session_module, "open_connection", counted)
    try:
        assert second.is_active(token) is True
        assert len(reads) == 1
        assert second.is_active(token) is True
        assert len(reads) == 1
    finally:
        second.close()


def test_is_active_respects_revoke(store: SessionStore) -> None:
    token = store.create()
    assert store.is_active(token) is True
    store.revoke(token)
    assert store.is_active(token) is False


@pytest.mark.asyncio
async def test_is_active_expires_by_memory_clock(
    store: SessionStore, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = store.create()

    def no_write(_session_id: int, _moment: datetime) -> None:
        pass  # 库里的时间停在创建时，只让内存里的最近活动前进

    monkeypatch.setattr(store, "_write_last_active", no_write)

    def unexpected_read(_digest: str) -> None:
        raise AssertionError("内存已有活动记录，不应再读库")

    clock.advance(timedelta(days=SESSION_DAYS - 1))
    assert await store.touch(token) is True
    monkeypatch.setattr(store, "_read_session", unexpected_read)
    clock.advance(timedelta(days=SESSION_DAYS - 2))
    assert store.is_active(token) is True
    clock.advance(timedelta(days=2))
    assert store.is_active(token) is False


@pytest.mark.asyncio
async def test_touch_expiry_uses_the_latest_activity_in_memory(
    store: SessionStore,
    clock: ManualClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = store.create()

    def no_write(_session_id: int, _moment: datetime) -> None:
        pass  # 让库里的时间停在创建时，只看内存判断

    monkeypatch.setattr(store, "_write_last_active", no_write)
    clock.advance(timedelta(days=SESSION_DAYS - 1))
    assert await store.touch(token) is True
    clock.advance(timedelta(days=SESSION_DAYS - 1))
    assert await store.touch(token) is True  # 库里已 12 天没动，内存只过了 6 天
    clock.advance(timedelta(days=SESSION_DAYS, seconds=1))
    assert await store.touch(token) is False  # 从内存里的最近活动算满 7 天


@contextmanager
def _blocked_session_queue(
    database: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[SessionStore, Event, Event]]:
    # A callback after commit blocks pickup without holding the gate needed by revoke.
    started, admitted, release = Event(), Event(), Event()

    def block(_: None) -> None:
        started.set()
        assert release.wait(5)

    with (
        closing(DatabaseWriteQueue(database)) as queue,
        closing(SessionStore(database, clock, SESSION_DAYS, write_queue=queue)) as store,
    ):
        store.open()
        blocked = queue.submit(
            "test.session_barrier", WritePriority.FOREGROUND, lambda _: None, after_commit=block
        )
        submit = queue.submit

        def observe(operation: str, *args: Any, **kwargs: Any) -> Future[Any]:
            receipt = submit(operation, *args, **kwargs)
            if operation == "session.touch":
                admitted.set()
            return receipt

        monkeypatch.setattr(queue, "submit", observe)
        try:
            assert started.wait(5)
            yield store, admitted, release
        finally:
            release.set()
            blocked.result(5)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["revoke", "revoke_all", "expire"])
async def test_queued_flush_cannot_restore_revoked_session(
    tmp_path: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    database = tmp_path / "session.db"
    with _blocked_session_queue(database, clock, monkeypatch) as (store, admitted, release):
        token = store.create()
        clock.advance(timedelta(seconds=31))
        assert await store.touch(token)
        assert await asyncio.to_thread(admitted.wait, 5)
        assert not store.flush_pending(0)
        if action == "expire":
            clock.advance(timedelta(days=SESSION_DAYS))
            assert not await store.touch(token)
        else:
            # A second eligible touch is still coalescing when revocation wins.
            clock.advance(timedelta(seconds=31))
            assert await store.touch(token)
            if action == "revoke":
                await asyncio.to_thread(store.revoke, token)
            else:
                assert await asyncio.to_thread(store.revoke_all) == 1
            assert not store._pending_touches
        release.set()
        assert await asyncio.to_thread(store.flush_pending)
        assert not await store.touch(token)
    with closing(sqlite3.connect(database)) as reader:
        assert reader.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_close_drains_latest_coalesced_touch_and_stops_accepting(
    tmp_path: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "session.db"
    with _blocked_session_queue(database, clock, monkeypatch) as (store, admitted, release):
        token = store.create()
        thread = store._flush_thread
        assert thread is not None
        moments: list[datetime] = []
        persist = store._write_last_active

        def track(session_id: int, moment: datetime) -> None:
            moments.append(moment)
            persist(session_id, moment)

        monkeypatch.setattr(store, "_write_last_active", track)
        clock.advance(timedelta(seconds=31))
        assert await store.touch(token)
        assert await asyncio.to_thread(admitted.wait, 5)
        for _ in range(2):
            clock.advance(timedelta(seconds=31))
            assert await store.touch(token)

        def closing_started() -> bool:
            with store._flush_condition:
                return store._flush_condition.wait_for(lambda: store._flush_stop, timeout=5)

        closing_task = asyncio.create_task(asyncio.to_thread(store.close))
        try:
            assert await asyncio.to_thread(closing_started)
            assert not closing_task.done()
            with pytest.raises(RuntimeError, match="还没有打开"):
                await store.touch(token)
        finally:
            release.set()
            await closing_task
        assert not thread.is_alive()
        assert moments == [START + timedelta(seconds=31), clock.now()]
        store.open()
        assert await store.touch(token)
        assert store._flush_thread is not thread
    with closing(sqlite3.connect(database)) as reader:
        (row,) = reader.execute("SELECT last_active_at FROM web_sessions").fetchall()
        assert datetime.fromisoformat(row[0]) == clock.now()


@pytest.mark.asyncio
@pytest.mark.parametrize("close_without_drain", [False, True])
async def test_flush_errors_are_visible_without_replay(
    tmp_path: Path, clock: ManualClock, close_without_drain: bool
) -> None:
    database = tmp_path / "session.db"
    with (
        closing(DatabaseWriteQueue(database)) as queue,
        closing(SessionStore(database, clock, SESSION_DAYS, write_queue=queue)) as store,
    ):
        store.open()
        token = store.create()
        with closing(sqlite3.connect(database)) as connection:
            connection.execute(
                """CREATE TRIGGER deny_touch BEFORE UPDATE ON web_sessions BEGIN
                   SELECT RAISE(ABORT, 'synthetic failure'); END"""
            )
            clock.advance(timedelta(seconds=31))
            assert await store.touch(token)
            with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
                await asyncio.to_thread(store.close if close_without_drain else store.flush_pending)
            connection.execute("DROP TRIGGER deny_touch")
            if close_without_drain:
                assert store._flush_thread is None
                store.open()
            assert store.flush_pending()
            row = connection.execute("SELECT last_active_at FROM web_sessions").fetchone()
            assert datetime.fromisoformat(row[0]) == START
            clock.advance(timedelta(seconds=31))
            assert await store.touch(token)
            assert await asyncio.to_thread(store.flush_pending)
            row = connection.execute("SELECT last_active_at FROM web_sessions").fetchone()
            assert datetime.fromisoformat(row[0]) == clock.now()


@pytest.mark.asyncio
async def test_closed_queue_cannot_fall_back_to_a_direct_session_write(
    tmp_path: Path, clock: ManualClock
) -> None:
    database = tmp_path / "session.db"
    with (
        closing(DatabaseWriteQueue(database)) as queue,
        closing(SessionStore(database, clock, SESSION_DAYS, write_queue=queue)) as store,
    ):
        store.open()
        token = store.create()
        queue.close()
        clock.advance(timedelta(seconds=31))
        assert await store.touch(token)
        with pytest.raises(RuntimeError, match="写队列已关闭"):
            await asyncio.to_thread(store.flush_pending)
    with closing(sqlite3.connect(database)) as reader:
        row = reader.execute("SELECT last_active_at FROM web_sessions").fetchone()
        assert datetime.fromisoformat(row[0]) == START


def test_session_borrower_rejects_wrong_database_and_unsafe_waits(
    tmp_path: Path, clock: ManualClock
) -> None:
    database = tmp_path / "session.db"
    with closing(DatabaseWriteQueue(database)) as queue:
        with pytest.raises(ValueError, match="同一个数据库"):
            SessionStore(tmp_path / "other.db", clock, SESSION_DAYS, write_queue=queue)
        assert not (tmp_path / "other.db").exists()
        with closing(SessionStore(database, clock, SESSION_DAYS, write_queue=queue)) as store:
            store.open()
            with store.write_tx("test.session_nested"):
                with pytest.raises(RuntimeError, match="不可嵌套"):
                    store.flush_pending()
                with pytest.raises(RuntimeError, match="不可嵌套"):
                    store.close()
            receipt = queue.submit(
                "test.session_callback",
                WritePriority.FOREGROUND,
                lambda _: None,
                after_commit=lambda _: store.close(),
            )
            with pytest.raises(RuntimeError, match="等待自身"):
                receipt.result(5)
            assert store.create()
        assert queue.submit("test.session_reused", WritePriority.USER, lambda _: 1).result(5) == 1


def test_failed_flush_worker_start_keeps_the_queue_available(
    tmp_path: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_start(_: Thread) -> None:
        raise RuntimeError("synthetic start failure")

    database = tmp_path / "session.db"
    with (
        closing(DatabaseWriteQueue(database)) as queue,
        closing(SessionStore(database, clock, SESSION_DAYS, write_queue=queue)) as store,
    ):
        with monkeypatch.context() as patch:
            patch.setattr(session_module.Thread, "start", fail_start)
            with pytest.raises(RuntimeError, match="synthetic start failure"):
                store.open()
        assert store._flush_thread is None
        with pytest.raises(RuntimeError, match="还没有打开"):
            store.create()
        store.close()
        assert queue.submit("test.still_open", WritePriority.USER, lambda _: 1).result(5) == 1
        store.open()
        assert store.create()
