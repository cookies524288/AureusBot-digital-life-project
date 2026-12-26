"""SQLite 连接的测试：被别的进程占着写锁时，等锁有上限（审查 M2）。"""

import asyncio
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier, Event, Thread, current_thread
from typing import Any

import pytest

from aureus.common import BudgetCalendar, ManualClock
from aureus.common import sqlite as sqlite_support
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat import inbox_store as inbox_module
from aureus.heartbeat.inbox_store import InboxStore
from aureus.organs import CallAttempt
from aureus.safety import Ledger
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.timeline import database as timeline_module

START = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
# 测试里把等锁时间缩到很短，省得每个用例白等一秒。
SHORT_TIMEOUT_SECONDS = 0.1
# 允许比等锁上限多出的时间：只是给慢机器留余地，远小于原来的 5 秒默认值。
SLACK_SECONDS = 1.0
# PRAGMA synchronous 读回 1 表示 NORMAL（D209）。
SYNCHRONOUS_NORMAL = 1


@contextmanager
def write_lock_held_elsewhere(db_path: Path) -> Iterator[None]:
    """另一个连接占着写锁不放，模拟别的进程在导出、导入或检查数据库。"""
    holder = sqlite3.connect(str(db_path), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        holder.close()


@pytest.fixture
def short_busy_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_support, "SQLITE_BUSY_TIMEOUT_SECONDS", SHORT_TIMEOUT_SECONDS)


@pytest.fixture
def write_timings() -> Iterator[list[sqlite_support.WriteTiming]]:
    timings: list[sqlite_support.WriteTiming] = []
    observer = timings.append
    sqlite_support.add_write_timing_observer(observer)
    try:
        yield timings
    finally:
        sqlite_support.remove_write_timing_observer(observer)


def test_default_busy_timeout_is_shorter_than_one_heartbeat_tick() -> None:
    assert sqlite_support.SQLITE_BUSY_TIMEOUT_SECONDS <= 2.0  # 默认的 5 秒会顶掉一拍


def test_open_connection_returns_rows_addressable_by_name(tmp_path: Path) -> None:
    with closing(sqlite_support.open_connection(tmp_path / "x.db")) as conn:
        row = conn.execute("SELECT 7 AS seven").fetchone()
    assert row["seven"] == 7


@pytest.mark.parametrize(
    "options",
    [{}, {"read_only": True}, {"create": False}],
    ids=["writable", "read_only", "no_create"],
)
def test_open_connection_uses_synchronous_normal(tmp_path: Path, options: dict[str, bool]) -> None:
    db_path = tmp_path / "x.db"
    with closing(sqlite_support.open_connection(db_path)) as setup:
        setup.execute("CREATE TABLE t (value INTEGER)")
    with closing(sqlite_support.open_connection(db_path, **options)) as conn:
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == SYNCHRONOUS_NORMAL


def test_write_transaction_connection_is_normal(tmp_path: Path) -> None:
    db_path = tmp_path / "x.db"
    with sqlite_support.write_connection(db_path, operation="test.setup") as connection:
        assert connection.execute("PRAGMA synchronous").fetchone()[0] == SYNCHRONOUS_NORMAL
        connection.execute("CREATE TABLE t (value INTEGER)")
    with sqlite_support.write_transaction(db_path, operation="test.write") as connection:
        assert connection.execute("PRAGMA synchronous").fetchone()[0] == SYNCHRONOUS_NORMAL


class _FullSynchronousConnection(sqlite3.Connection):
    """无视设置、读回 FULL（2）的连接，模拟 SQLite 没有接受刷盘级别。"""

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        if sql.startswith("PRAGMA synchronous ="):
            return super().execute("SELECT 0")
        if sql == "PRAGMA synchronous":
            return super().execute("SELECT 2")
        return super().execute(sql, *args)


def test_synchronous_mismatch_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = sqlite3.connect
    opened: list[sqlite3.Connection] = []

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = real_connect(*args, factory=_FullSynchronousConnection, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite_support.sqlite3, "connect", connect)
    with pytest.raises(sqlite3.OperationalError, match=r"NORMAL.*2"):
        sqlite_support.open_connection(tmp_path / "x.db")
    with pytest.raises(sqlite3.ProgrammingError):  # 失败时连接已关闭，不泄漏文件句柄
        opened[0].execute("SELECT 1")


def test_write_transaction_serializes_threads_for_normalized_database_path(tmp_path: Path) -> None:
    db_path = tmp_path / "aureus.db"
    with closing(sqlite_support.open_connection(db_path)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE values_seen (value INTEGER NOT NULL)")
    first_inside = Event()
    release_first = Event()
    second_started = Event()
    errors: list[BaseException] = []

    def first_writer() -> None:
        try:
            with sqlite_support.write_transaction(db_path, operation="test.first") as connection:
                connection.execute("INSERT INTO values_seen VALUES (1)")
                first_inside.set()
                assert release_first.wait(timeout=3)
        except BaseException as error:
            errors.append(error)

    def second_writer() -> None:
        try:
            second_started.set()
            with sqlite_support.write_transaction(
                db_path.parent / "." / db_path.name, operation="test.second"
            ) as connection:
                connection.execute("INSERT INTO values_seen VALUES (2)")
        except BaseException as error:
            errors.append(error)

    first = Thread(target=first_writer, name="first-writer")
    second = Thread(target=second_writer, name="second-writer")
    first.start()
    assert first_inside.wait(timeout=3)
    second.start()
    assert second_started.wait(timeout=3)
    second.join(timeout=0.05)
    assert second.is_alive()
    release_first.set()
    first.join(timeout=3)
    second.join(timeout=3)

    assert not first.is_alive() and not second.is_alive()
    assert errors == []
    with closing(sqlite_support.open_connection(db_path, read_only=True)) as connection:
        assert [row["value"] for row in connection.execute("SELECT value FROM values_seen")] == [
            1,
            2,
        ]


def test_write_transaction_rolls_back_and_releases_gate(tmp_path: Path) -> None:
    db_path = tmp_path / "aureus.db"
    with closing(sqlite_support.open_connection(db_path)) as connection:
        connection.execute("CREATE TABLE values_seen (value INTEGER NOT NULL)")
    with (
        pytest.raises(ValueError, match="synthetic failure"),
        sqlite_support.write_transaction(db_path, operation="test.rollback") as connection,
    ):
        connection.execute("INSERT INTO values_seen VALUES (1)")
        raise ValueError("synthetic failure")
    with sqlite_support.write_transaction(db_path, operation="test.after_rollback") as connection:
        connection.execute("INSERT INTO values_seen VALUES (2)")
    with closing(sqlite_support.open_connection(db_path, read_only=True)) as connection:
        assert [row["value"] for row in connection.execute("SELECT value FROM values_seen")] == [2]


@pytest.mark.parametrize("queue_wait", [None, 0.0])
def test_write_transaction_timeout_is_explicit_and_reads_do_not_take_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    write_timings: list[sqlite_support.WriteTiming],
    queue_wait: float | None,
) -> None:
    db_path = tmp_path / "aureus.db"
    with closing(sqlite_support.open_connection(db_path)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE values_seen (value INTEGER NOT NULL)")
    monkeypatch.setattr(sqlite_support, "WRITE_GATE_TIMEOUT_SECONDS", SHORT_TIMEOUT_SECONDS)
    entered = Event()
    release = Event()

    def hold_writer() -> None:
        with sqlite_support.write_transaction(db_path, operation="test.holder") as connection:
            connection.execute("INSERT INTO values_seen VALUES (1)")
            entered.set()
            assert release.wait(timeout=3)

    worker = Thread(target=hold_writer, name="gate-holder")
    worker.start()
    assert entered.wait(timeout=3)
    with closing(sqlite_support.open_connection(db_path, read_only=True)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM values_seen").fetchone()[0] == 0
    try:
        with (
            pytest.raises(sqlite_support.WriteGateTimeoutError) as raised,
            sqlite_support.write_transaction(
                db_path, operation="test.waiter", queue_waited_seconds=queue_wait
            ),
        ):
            pytest.fail("门闩超时不应进入写事务")
        assert raised.value.operation == "test.waiter"
        assert raised.value.database == db_path.resolve()
        assert raised.value.waited_seconds >= SHORT_TIMEOUT_SECONDS * 0.9
        assert raised.value.waited_seconds < SHORT_TIMEOUT_SECONDS + 0.5
        assert "test.waiter" in str(raised.value) and str(db_path.resolve()) in str(raised.value)
        (timeout,) = write_timings
        assert timeout.result == "gate_timeout" and timeout.held_seconds == 0
        assert timeout.caller_result == "gate_timeout"
        assert timeout.gate_held_seconds is timeout.monotonic_gate_acquired is None
        assert timeout.monotonic_gate_released is None
        assert timeout.writer_cpu_seconds is None
        assert timeout.queued is (queue_wait is not None) and timeout.phases is None
    finally:
        release.set()
        worker.join(timeout=3)
    assert not worker.is_alive()


def test_write_transaction_rejects_same_thread_nesting(tmp_path: Path) -> None:
    db_path = tmp_path / "aureus.db"
    with closing(sqlite_support.open_connection(db_path)) as connection:
        connection.execute("CREATE TABLE values_seen (value INTEGER NOT NULL)")
    with (
        sqlite_support.write_transaction(db_path, operation="test.outer"),
        pytest.raises(RuntimeError, match="不可嵌套"),
        sqlite_support.write_transaction(db_path, operation="test.inner"),
    ):
        pytest.fail("嵌套写事务不应进入")


def test_write_transaction_logs_slow_operation_without_sql_values(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db_path = tmp_path / "aureus.db"
    with closing(sqlite_support.open_connection(db_path)) as connection:
        connection.execute("CREATE TABLE values_seen (value TEXT NOT NULL)")
    with (
        caplog.at_level("WARNING", logger="aureus.common.sqlite"),
        sqlite_support.write_transaction(db_path, operation="test.slow") as connection,
    ):
        connection.execute("INSERT INTO values_seen VALUES (?)", ("private synthetic value",))
        time.sleep(sqlite_support.SLOW_WRITE_WARNING_SECONDS + 0.05)
    assert "test.slow" in caplog.text and "held_ms=" in caplog.text
    assert all(
        field in caplog.text
        for field in ("connection_ms=", "begin_ms=", "body_ms=", "finish_ms=", "close_ms=")
    )
    assert "private synthetic value" not in caplog.text


@pytest.mark.parametrize("queue_wait, held", [(None, 15.0), (0.0, 7.0)])
def test_write_timing_phases_match_log_and_hold_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    write_timings: list[sqlite_support.WriteTiming],
    queue_wait: float | None,
    held: float,
) -> None:
    database = tmp_path / "timing.db"
    with sqlite_support.write_connection(database, operation="test.setup"):
        pass
    ticks = iter([0.0, 0.0, 6.0, 6.0, 7.0, 9.0, 12.0, 16.0, 21.0, 22.0, 23.0])
    wall = 0.0
    cpu_reads: list[float] = []

    def monotonic() -> float:
        nonlocal wall
        wall = next(ticks)
        return wall

    def thread_time() -> float:
        cpu_reads.append(wall)
        return wall / 2

    monkeypatch.setattr(sqlite_support, "monotonic", monotonic)
    monkeypatch.setattr(time, "thread_time", thread_time, raising=False)
    with sqlite_support.write_transaction(
        database, operation="test.write", queue_waited_seconds=queue_wait
    ) as connection:
        connection.execute("CREATE TABLE accepted (value INTEGER)")
    setup, write = write_timings
    assert not setup.queued and setup.phases is None
    assert write.queued is (queue_wait is not None)
    assert write.waited_seconds == 6 and write.held_seconds == held
    assert write.gate_held_seconds == 16 and write.caller_seconds == 23
    assert write.monotonic_gate_acquired == 6 and write.monotonic_gate_released == 22
    assert write.monotonic_submitted == 0 and write.monotonic_completed == 23
    assert setup.sample_id is not None and setup.sample_id != write.sample_id
    assert setup.gate_held_seconds is not None and setup.gate_held_seconds >= setup.held_seconds
    assert cpu_reads == ([6, 21] if queue_wait is None else [9, 16])
    assert write.writer_cpu_seconds == held / 2
    assert write.phases == sqlite_support.WritePhases(1, 2, 3, 4, 5)
    assert (
        "connection_ms=1000.0 begin_ms=2000.0 body_ms=3000.0 "
        "finish_ms=4000.0 close_ms=5000.0 result=committed"
    ) in caplog.text


def test_cpu_timing_stops_after_observer_removal_even_on_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "cpu.db"
    ticks = iter([0.0, 0.125, 1.0, 1.25])
    monkeypatch.setattr(time, "thread_time", lambda: next(ticks), raising=False)
    samples: list[sqlite_support.WriteTiming] = []
    observer = samples.append
    sqlite_support.add_write_timing_observer(observer)
    try:
        with sqlite_support.write_connection(database, operation="test.setup"):
            pass
        with (
            pytest.raises(ValueError, match="rollback"),
            sqlite_support.write_transaction(
                database, operation="test.error", queue_waited_seconds=1
            ),
        ):
            raise ValueError("rollback")
    finally:
        sqlite_support.remove_write_timing_observer(observer)
    with sqlite_support.write_transaction(database, operation="test.after"):
        pass
    with sqlite_support.write_connection(database, operation="test.after_setup"):
        pass
    assert [(s.result, s.writer_cpu_seconds) for s in samples] == [
        ("committed", 0.125),
        ("error", 0.25),
    ]


def test_write_timing_without_thread_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_timings: list[sqlite_support.WriteTiming]
) -> None:
    monkeypatch.delattr(time, "thread_time", raising=False)
    with sqlite_support.write_transaction(tmp_path / "test.db", operation="test.unavailable"):
        pass
    (sample,) = write_timings
    assert sample.result == "committed" and sample.writer_cpu_seconds is None


def test_write_timing_failed_begin_has_no_body_or_transaction_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_timings: list[sqlite_support.WriteTiming]
) -> None:
    database = tmp_path / "timing.db"
    ticks = iter([0.0, 0.0, 0.0, 0.0, 1.0, 3.0, 6.0, 7.0, 8.0])
    monkeypatch.setattr(sqlite_support, "monotonic", lambda: next(ticks))
    with (
        write_lock_held_elsewhere(database),
        pytest.raises(sqlite3.OperationalError, match="locked"),
        sqlite_support.write_transaction(
            database, operation="test.locked", busy_timeout=0.0, queue_waited_seconds=0.0
        ),
    ):
        pytest.fail("BEGIN 失败不应进入事务体")
    (write,) = write_timings
    assert write.queued and write.held_seconds == 0 and write.result == "error"
    assert write.gate_held_seconds == 7 and write.caller_seconds == 8
    assert write.writer_cpu_seconds is None
    assert write.phases == sqlite_support.WritePhases(1, 2, None, None, 3)


def test_write_timing_failed_connection_only_counts_connection_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_timings: list[sqlite_support.WriteTiming]
) -> None:
    ticks = iter([0.0, 0.0, 0.0, 0.0, 2.0, 2.0, 2.0])
    monkeypatch.setattr(sqlite_support, "monotonic", lambda: next(ticks))
    with (
        pytest.raises(sqlite3.OperationalError),
        sqlite_support.write_transaction(
            tmp_path / "missing.db", operation="test.open", create=False
        ),
    ):
        pytest.fail("打开失败不应进入事务体")
    (write,) = write_timings
    assert write.held_seconds == 2 and write.result == "error"
    assert write.gate_held_seconds == 2 and write.caller_seconds == 2
    assert write.phases == sqlite_support.WritePhases(connection_seconds=2)


def test_gate_occupancy_survives_writer_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_timings: list[sqlite_support.WriteTiming]
) -> None:
    """A borrowed connection omits open and close but still publishes under the gate."""
    database = tmp_path / "scopes.db"
    now = 0.0
    monkeypatch.setattr(sqlite_support, "monotonic", lambda: now)

    def publish(committed: bool) -> None:
        nonlocal now
        assert committed
        now += 3
        with pytest.raises(RuntimeError, match="不可嵌套"):
            sqlite_support.ensure_not_in_write_transaction(database, "test.nested")

    def observe(_timing: sqlite_support.WriteTiming) -> None:
        nonlocal now
        sqlite_support.ensure_not_in_write_transaction(database, "test.observer")
        now += 10

    sqlite_support.add_write_timing_observer(observe)
    try:
        with closing(sqlite_support.open_connection(database)) as borrowed:
            for connection in (None, borrowed):
                with sqlite_support.write_transaction(
                    database,
                    operation="test.migrate",
                    connection=connection,
                    queue_waited_seconds=None if connection is None else 0.0,
                    transaction_ended=publish,
                ):
                    now += 1
    finally:
        sqlite_support.remove_write_timing_observer(observe)
    direct, queued = write_timings
    assert direct.held_seconds == 4 and queued.held_seconds == 1
    assert direct.gate_held_seconds == queued.gate_held_seconds == 4
    assert direct.caller_seconds == queued.caller_seconds == 4
    assert queued.phases == sqlite_support.WritePhases(0, 0, 1, 0, 0)


def test_publication_failure_keeps_commit_and_original_rollback_error(
    tmp_path: Path,
    write_timings: list[sqlite_support.WriteTiming],
    caplog: pytest.LogCaptureFixture,
) -> None:
    database = tmp_path / "publication.db"
    failure = ValueError("private publication failure")

    def publish(committed: bool) -> None:
        raise failure

    with (
        pytest.raises(ValueError) as raised,
        sqlite_support.write_transaction(
            database, operation="test.commit", transaction_ended=publish
        ) as connection,
    ):
        connection.execute("CREATE TABLE saved (value INTEGER)")
    assert raised.value is failure
    with (
        pytest.raises(RuntimeError, match="own failure"),
        sqlite_support.write_transaction(
            database, operation="test.rollback", transaction_ended=publish
        ) as connection,
    ):
        connection.execute("INSERT INTO saved VALUES (1)")
        raise RuntimeError("own failure")
    with closing(sqlite_support.open_connection(database, read_only=True)) as reader:
        assert reader.execute("SELECT * FROM saved").fetchall() == []
    assert [(sample.result, sample.caller_result) for sample in write_timings] == [
        ("committed", "callback_error"),
        ("error", "error"),
    ]
    assert "private publication failure" not in caplog.text


@pytest.fixture
def wal_inbox(tmp_path: Path) -> tuple[Path, InboxStore]:
    db_path = tmp_path / "aureus.db"
    with closing(sqlite_support.open_connection(db_path)) as database:
        sqlite_support.enable_wal(database)
    return db_path, InboxStore(db_path, ManualClock(START))


def _inbox_perception(identifier: str) -> Perception:
    return Perception(
        "qq",
        "sample-sender",
        "合成消息",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("sample-account", "group", "sample-group", identifier),
    )


@pytest.mark.usefixtures("short_busy_timeout")
@pytest.mark.parametrize("operation", ["poll", "confirm"])
def test_inbox_empty_poll_and_already_read_confirmation_do_not_need_write_lock(
    wal_inbox: tuple[Path, InboxStore], operation: str
) -> None:
    db_path, store = wal_inbox
    first = store.add(_inbox_perception("first"))
    assert first is not None
    assert store.read_latest_and_clear(first.conversation, limit=1) == [first]
    with write_lock_held_elsewhere(db_path):
        started = time.monotonic()
        if operation == "poll":
            assert store.read_latest_and_clear(first.conversation, limit=1) == []
        else:
            store.mark_read([first.id])
        assert time.monotonic() - started < SHORT_TIMEOUT_SECONDS + SLACK_SECONDS

    next_message = store.add(_inbox_perception("second"))
    assert next_message is not None
    with write_lock_held_elsewhere(db_path):
        started = time.monotonic()
        if operation == "poll":
            assert store.read_latest_and_clear(first.conversation, limit=1, through=first.id) == []
        else:
            store.mark_read([first.id])
        assert time.monotonic() - started < SHORT_TIMEOUT_SECONDS + SLACK_SECONDS

    assert store.list_unread(first.conversation) == [next_message]


@pytest.mark.usefixtures("short_busy_timeout")
def test_inbox_read_with_unread_must_write_atomically_and_exposes_lock_failure(
    wal_inbox: tuple[Path, InboxStore],
) -> None:
    db_path, store = wal_inbox
    message = store.add(_inbox_perception("unread"))
    assert message is not None and store.list_unread(message.conversation) == [message]
    started = time.monotonic()
    with (
        write_lock_held_elsewhere(db_path),
        pytest.raises(sqlite3.OperationalError, match="locked"),
    ):
        store.read_latest_and_clear(message.conversation, limit=1)
    assert time.monotonic() - started < SHORT_TIMEOUT_SECONDS + SLACK_SECONDS
    assert store.list_unread(message.conversation) == [message]
    assert store.read_latest_and_clear(message.conversation, limit=1) == [message]
    assert store.list_unread(message.conversation) == []


@pytest.mark.usefixtures("short_busy_timeout")
def test_inbox_ack_with_unread_must_write_and_exposes_lock_failure(
    wal_inbox: tuple[Path, InboxStore],
) -> None:
    db_path, store = wal_inbox
    first = store.add(_inbox_perception("first"))
    second = store.add(_inbox_perception("second"))
    assert first is not None and second is not None
    assert store.list_unread(first.conversation) == [first, second]
    started = time.monotonic()
    with (
        write_lock_held_elsewhere(db_path),
        pytest.raises(sqlite3.OperationalError, match="locked"),
    ):
        store.mark_read([first.id])
    assert time.monotonic() - started < SHORT_TIMEOUT_SECONDS + SLACK_SECONDS
    assert store.list_unread(first.conversation) == [first, second]
    store.mark_read([first.id])
    assert store.list_unread(first.conversation) == [second]


@pytest.mark.usefixtures("short_busy_timeout")
def test_timeline_append_gives_up_when_the_write_lock_is_held(tmp_path: Path) -> None:
    db_path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(db_path, clock=ManualClock(START))
    timeline.open()
    try:
        with write_lock_held_elsewhere(db_path):
            started = time.monotonic()
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                timeline.append(event_type="message", content="你好", actor_type=ActorType.ME)
            assert time.monotonic() - started < SHORT_TIMEOUT_SECONDS + SLACK_SECONDS
        # 锁放开之后可以照常写：失败没有把连接弄坏。
        timeline.append(event_type="message", content="再来", actor_type=ActorType.ME)
    finally:
        timeline.close()


@pytest.mark.usefixtures("short_busy_timeout")
def test_ledger_record_gives_up_when_the_write_lock_is_held(tmp_path: Path) -> None:
    db_path = tmp_path / "aureus.db"
    ledger = Ledger(db_path, ManualClock(START), calendar=BudgetCalendar(UTC))
    ledger.open()
    try:
        attempt = CallAttempt(model="m", provider="p", prompt_tokens=1, completion_tokens=1)
        with write_lock_held_elsewhere(db_path):
            started = time.monotonic()
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                ledger.record("replyer", [attempt])
            assert time.monotonic() - started < SHORT_TIMEOUT_SECONDS + SLACK_SECONDS
        ledger.record("replyer", [attempt])
    finally:
        ledger.close()


@pytest.mark.asyncio
async def test_timeline_uses_one_writer_and_separate_read_connections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeline = TimelineDatabase(tmp_path / "timeline.db", ManualClock(START))
    timeline.open()
    writer_connections: list[tuple[Thread, sqlite3.Connection]] = []
    read_connections: list[tuple[Thread, sqlite3.Connection]] = []
    original_open = sqlite_support.open_connection
    readers_ready = Barrier(2)

    def track_open_connection(
        db_path: Path,
        *,
        read_only: bool = False,
        busy_timeout: float | None = None,
        create: bool = True,
    ) -> sqlite3.Connection:
        connection = original_open(
            db_path, read_only=read_only, busy_timeout=busy_timeout, create=create
        )
        target = read_connections if read_only else writer_connections
        target.append((current_thread(), connection))
        return connection

    def read() -> tuple[Thread, sqlite3.Connection]:
        readers_ready.wait(timeout=5)
        timeline.query(TimelineQuery())
        return next(item for item in read_connections if item[0] is current_thread())

    monkeypatch.setattr(sqlite_support, "open_connection", track_open_connection)
    monkeypatch.setattr(timeline_module, "open_connection", track_open_connection)
    try:
        reader_tasks = [asyncio.create_task(timeline.async_read(read)) for _ in range(2)]
        records = await asyncio.gather(
            *(timeline.async_append("message", str(index), ActorType.ME) for index in range(8))
        )
        reader_connections = await asyncio.gather(*reader_tasks)
        assert [record.id for record in records] == list(range(1, 9))
        assert len(writer_connections) == 8
        assert len({thread for thread, _ in writer_connections}) == 1
        assert all(connection not in timeline._connections for _, connection in writer_connections)
        workers = {*writer_connections, *reader_connections}
        assert len({thread for thread, _ in workers}) == 3
        assert len({connection for _, connection in workers}) == 10
        assert all(thread is not current_thread() and thread.is_alive() for thread, _ in workers)
        assert len(read_connections) == 2
        assert len({thread for thread, _ in read_connections}) == 2
    finally:
        timeline.close()

    for thread, connection in workers:
        assert not thread.is_alive()
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


@pytest.mark.asyncio
async def test_inbox_operations_open_and_close_each_connection_on_the_calling_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "inbox.db"
    store = InboxStore(path, ManualClock(START))

    class TrackedConnection(sqlite3.Connection):
        owner: Thread
        closed_on: Thread | None = None
        immediate = False

        def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
            if sql == "BEGIN IMMEDIATE":
                self.immediate = True
            return super().execute(sql, *args)

        def close(self) -> None:
            super().close()
            self.closed_on = current_thread()

    connections: list[TrackedConnection] = []

    def connect(
        db_path: Path,
        *,
        read_only: bool = False,
        busy_timeout: float | None = None,
        create: bool = True,
    ) -> TrackedConnection:
        uri = read_only or not create
        mode = "ro" if read_only else "rw"
        connection = sqlite3.connect(
            f"{db_path.resolve().as_uri()}?mode={mode}" if uri else str(db_path),
            factory=TrackedConnection,
            timeout=(
                sqlite_support.SQLITE_BUSY_TIMEOUT_SECONDS if busy_timeout is None else busy_timeout
            ),
            uri=uri,
        )
        connection.row_factory = sqlite3.Row
        connection.owner = current_thread()
        connections.append(connection)
        return connection

    def incoming(identifier: str) -> Perception:
        return Perception(
            "qq",
            "fixture-sender",
            identifier,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("fixture-bot", "group", "fixture-group", identifier),
        )

    monkeypatch.setattr(sqlite_support, "open_connection", connect)
    monkeypatch.setattr(inbox_module, "open_connection", connect)
    messages = await asyncio.gather(
        asyncio.to_thread(store.add, incoming("first")),
        asyncio.to_thread(store.add, incoming("second")),
    )
    unread = await asyncio.to_thread(store.list_unread_conversations)
    assert all(message is not None for message in messages)
    assert len(unread) == 1 and unread[0].unread_count == 2
    assert len(connections) == 3
    assert sum(connection.immediate for connection in connections) == 2
    assert all(connection.owner is connection.closed_on for connection in connections)
    assert all(connection.owner is connection.closed_on for connection in connections)
