"""SQLite 连接的统一打开方式：时间线和账本都从这里拿连接。"""

import logging
import os
import sqlite3
import threading
import time
from _thread import LockType
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext, suppress
from dataclasses import dataclass, replace
from functools import partial
from itertools import count
from pathlib import Path
from threading import Condition, Lock, current_thread
from time import monotonic

logger = logging.getLogger(__name__)

# 被别的进程占着写锁时，最多等这么久就放弃（抛 sqlite3.OperationalError）。
# 进程内写者由 D187 的门闩排队；SQLite 等待外部写锁的上限不因此变化。
SQLITE_BUSY_TIMEOUT_SECONDS = 1.0
WRITE_GATE_TIMEOUT_SECONDS = 30.0
SLOW_WRITE_WARNING_SECONDS = 0.25
SLOW_WRITE_ERROR_SECONDS = 1.0
QUEUED_WRITE_HOLD_LIMIT_SECONDS = 0.25
# 每个连接的提交刷盘级别（D209，学 MaiBot）：WAL 下 NORMAL 程序崩溃不丢已提交数据、
# 库不损坏，只在整机断电或蓝屏时可能丢最后一两秒已提交的写入；换来每次提交少一次刷盘等待。
SQLITE_SYNCHRONOUS = "NORMAL"
# D425: Keep a 32 MiB page cache and in-memory temp store on each connection.
SQLITE_CACHE_SIZE_KIB = -32000
SQLITE_TEMP_STORE = "MEMORY"
# PRAGMA synchronous 读回的是整数：0=OFF，1=NORMAL，2=FULL，3=EXTRA。
_SYNCHRONOUS_LEVELS = {"OFF": 0, "NORMAL": 1, "FULL": 2, "EXTRA": 3}

_write_gates: dict[str, LockType] = {}
_write_gates_lock = Lock()
_shared_read_pools: dict[str, list["ReadOnlyConnectionPool"]] = {}
_shared_read_pools_lock = Lock()
_active_write_paths = threading.local()
_write_timing_observers: list[Callable[["WriteTiming"], None]] = []
_write_sample_ids = count(1)


@dataclass(frozen=True)
class WritePhases:
    """一次写事务内部的非重叠阶段；阶段未发生时为 None。"""

    connection_seconds: float | None = None
    begin_seconds: float | None = None
    body_seconds: float | None = None
    transaction_exit_seconds: float | None = None
    close_seconds: float | None = None


@dataclass(frozen=True)
class WriteTiming:
    """专用队列等候、门闩等候和持有；未迁写者沿用门闩持有的统计口径。"""

    operation: str
    database: Path
    waited_seconds: float
    held_seconds: float
    result: str
    queue_waited_seconds: float = 0.0
    phases: WritePhases | None = None
    queued: bool = False
    monotonic_started: float | None = None
    monotonic_ended: float | None = None
    writer_cpu_seconds: float | None = None
    sample_id: int | None = None
    gate_held_seconds: float | None = None
    setup_seconds: float | None = None
    connection_mode: str | None = None
    caller_seconds: float | None = None
    priority: int | None = None
    caller_result: str | None = None
    monotonic_submitted: float | None = None
    monotonic_completed: float | None = None
    monotonic_gate_acquired: float | None = None
    monotonic_gate_released: float | None = None
    writer_thread_id: int | None = None


def _writer_cpu_time() -> float | None:
    """Read the calling thread's CPU clock only during observed writes."""
    if _write_timing_observers and hasattr(time, "thread_time"):
        return time.thread_time()
    return None


def _writer_cpu_elapsed(started: float | None) -> float | None:
    if started is None:
        return None
    return time.thread_time() - started


def add_write_timing_observer(observer: Callable[[WriteTiming], None]) -> None:
    """注册每次写事务结束时的观察回调；压测用来汇总最长等待和最长持有。"""
    _write_timing_observers.append(observer)


def remove_write_timing_observer(observer: Callable[[WriteTiming], None]) -> None:
    """注销观察回调；没注册过时什么也不做。"""
    with suppress(ValueError):
        _write_timing_observers.remove(observer)


def _notify_write_timing(timing: WriteTiming, submitted: float, completed: float) -> None:
    """Publish one result-ready sample. A probe failure cannot replace a write error."""
    if not _write_timing_observers:
        return
    timing = replace(
        timing,
        sample_id=next(_write_sample_ids),
        caller_seconds=completed - submitted,
        caller_result=timing.caller_result or timing.result,
        monotonic_submitted=submitted,
        monotonic_completed=completed,
        writer_thread_id=threading.get_native_id() if timing.result != "cancelled" else None,
    )
    for observer in tuple(_write_timing_observers):
        try:
            observer(timing)
        except BaseException as error:
            if timing.caller_result == "committed":
                raise
            logger.error(
                "SQLite observer failed during %s (%s)", timing.caller_result, type(error).__name__
            )


class WriteGateTimeoutError(TimeoutError):
    """等待同库写事务门闩超时。"""

    def __init__(self, operation: str, database: Path, waited_seconds: float) -> None:
        self.operation = operation
        self.database = database
        self.waited_seconds = waited_seconds
        super().__init__(
            "SQLite 写门闩等待超时："
            f"操作={operation}，数据库={database}，等待={waited_seconds:.3f}s"
        )


def ensure_not_in_write_transaction(database: Path, operation: str) -> None:
    """拒绝在同一线程、同一数据库内再次开始或等待写事务。"""
    active_paths: set[str] = getattr(_active_write_paths, "paths", set())
    if active_paths and os.path.normcase(str(database.resolve())) in active_paths:
        raise RuntimeError(f"SQLite 写事务不可嵌套：操作={operation}，数据库={database}")


def _write_gate(key: str) -> LockType:
    with _write_gates_lock:
        gate = _write_gates.get(key)
        if gate is None:
            gate = _write_gates[key] = Lock()
        return gate


@contextmanager
def write_transaction(
    db_path: Path,
    *,
    operation: str,
    busy_timeout: float | None = None,
    create: bool = True,
    queue_waited_seconds: float | None = None,
    connection: sqlite3.Connection | None = None,
    transaction_ended: Callable[[bool], None] | None = None,
    _capture_timing: Callable[[WriteTiming], None] | None = None,
) -> Iterator[sqlite3.Connection]:
    """Serialize an atomic write by database path. Use create=False to require an existing file.

    The optional non-blocking callback publishes SQLite's commit result under the write
    gate, before closing the connection and running timing observers can fail.
    """
    submitted = monotonic()
    database = db_path.resolve()
    key = os.path.normcase(str(database))
    active_paths: set[str] = getattr(_active_write_paths, "paths", set())
    ensure_not_in_write_transaction(database, operation)

    gate = _write_gate(key)
    wait_started = monotonic()
    if not gate.acquire(timeout=WRITE_GATE_TIMEOUT_SECONDS):
        waited = monotonic() - wait_started
        error = WriteGateTimeoutError(operation, database, waited)
        logger.error(
            "SQLite 写门闩等待超时 operation=%s thread=%s database=%s "
            "waited_ms=%.1f held_ms=0 result=gate_timeout",
            operation,
            current_thread().name,
            database,
            waited * 1000,
        )
        timing = WriteTiming(
            operation,
            database,
            waited,
            0.0,
            "gate_timeout",
            queue_waited_seconds or 0.0,
            queued=queue_waited_seconds is not None,
            monotonic_started=wait_started,
            monotonic_ended=wait_started + waited,
        )
        if _capture_timing is None:
            _notify_write_timing(timing, submitted, monotonic())
        else:
            _capture_timing(timing)
        raise error

    acquired = monotonic()
    waited = acquired - wait_started
    active_paths.add(key)
    _active_write_paths.paths = active_paths
    gate_acquired_at = monotonic()
    connected_at = began_at = body_ended_at = transaction_ended_at = None
    cpu_started = writer_cpu_seconds = None
    outcome = "error"
    caller_result = "error"
    owns_connection = connection is None
    try:
        if queue_waited_seconds is None:
            cpu_started = _writer_cpu_time()
        managed = (
            closing(open_connection(database, busy_timeout=busy_timeout, create=create))
            if owns_connection
            else nullcontext(connection)
        )
        with managed as active_connection:
            assert active_connection is not None
            connected_at = gate_acquired_at if not owns_connection else monotonic()
            committed = False
            try:
                with active_connection:
                    active_connection.execute("BEGIN IMMEDIATE")
                    began_at = monotonic()
                    if queue_waited_seconds is not None:
                        cpu_started = _writer_cpu_time()
                    try:
                        yield active_connection
                    finally:
                        body_ended_at = monotonic()
                committed = True
                outcome = "committed"
            finally:
                transaction_ended_at = monotonic()
                if queue_waited_seconds is not None:
                    writer_cpu_seconds = _writer_cpu_elapsed(cpu_started)
                if transaction_ended is not None:
                    try:
                        transaction_ended(committed)
                    except BaseException as error:
                        if committed:
                            caller_result = "callback_error"
                            raise
                        logger.error(
                            "SQLite publication failed during rollback (%s)", type(error).__name__
                        )
        caller_result = "committed"
    finally:
        finished = monotonic()
        if not owns_connection and transaction_ended_at is not None:
            finished = transaction_ended_at
        held = (
            finished - gate_acquired_at
            if queue_waited_seconds is None
            else (
                transaction_ended_at - began_at
                if transaction_ended_at is not None and began_at is not None
                else 0.0
            )
        )
        try:
            if queue_waited_seconds is None:
                writer_cpu_seconds = _writer_cpu_elapsed(cpu_started)
        finally:
            active_paths.remove(key)
            try:
                released = monotonic()
            finally:
                gate.release()
        phases = _write_phases(
            gate_acquired_at, connected_at, began_at, body_ended_at, transaction_ended_at, finished
        )
        timing = WriteTiming(
            operation,
            database,
            waited,
            held,
            outcome,
            queue_waited_seconds or 0.0,
            phases=phases,
            queued=queue_waited_seconds is not None,
            monotonic_started=(began_at if queue_waited_seconds is not None else gate_acquired_at),
            monotonic_ended=(
                transaction_ended_at if queue_waited_seconds is not None else finished
            ),
            writer_cpu_seconds=writer_cpu_seconds,
            caller_result=caller_result,
            gate_held_seconds=released - acquired,
            monotonic_gate_acquired=acquired,
            monotonic_gate_released=released,
            connection_mode="direct" if owns_connection else None,
        )
        level = None
        if queue_waited_seconds is not None:
            if held > QUEUED_WRITE_HOLD_LIMIT_SECONDS:
                level = logging.ERROR
            elif max(queue_waited_seconds, waited) >= SLOW_WRITE_WARNING_SECONDS:
                level = logging.WARNING
        elif (elapsed := max(waited, held)) >= SLOW_WRITE_WARNING_SECONDS:
            level = logging.ERROR if elapsed >= SLOW_WRITE_ERROR_SECONDS else logging.WARNING
        if level is not None:
            logger.log(
                level,
                "SQLite %s耗时 operation=%s thread=%s database=%s queue_waited_ms=%.1f "
                "%s=%.1f held_ms=%.1f connection_ms=%.1f begin_ms=%.1f "
                "body_ms=%.1f finish_ms=%.1f close_ms=%.1f result=%s",
                "写事务" if queue_waited_seconds is None else "队列写事务",
                operation,
                current_thread().name,
                database,
                timing.queue_waited_seconds * 1000,
                "waited_ms" if queue_waited_seconds is None else "gate_waited_ms",
                waited * 1000,
                held * 1000,
                (phases.connection_seconds or 0.0) * 1000,
                (phases.begin_seconds or 0.0) * 1000,
                (phases.body_seconds or 0.0) * 1000,
                (phases.transaction_exit_seconds or 0.0) * 1000,
                (phases.close_seconds or 0.0) * 1000,
                outcome,
            )
        if _capture_timing is None:
            _notify_write_timing(timing, submitted, monotonic())
        else:
            _capture_timing(timing)


def _write_phases(
    gate_acquired_at: float,
    connected_at: float | None,
    began_at: float | None,
    body_ended_at: float | None,
    transaction_ended_at: float | None,
    finished: float,
) -> WritePhases:
    """连接或 BEGIN 失败时仅计入已尝试的阶段，退出包括提交或回滚。"""
    if connected_at is None or transaction_ended_at is None:
        return WritePhases(connection_seconds=finished - gate_acquired_at)
    begin_end = began_at if began_at is not None else transaction_ended_at
    return WritePhases(
        connection_seconds=connected_at - gate_acquired_at,
        begin_seconds=begin_end - connected_at,
        body_seconds=(
            body_ended_at - began_at if began_at is not None and body_ended_at is not None else None
        ),
        transaction_exit_seconds=(
            transaction_ended_at - body_ended_at if body_ended_at is not None else None
        ),
        close_seconds=finished - transaction_ended_at,
    )


@contextmanager
def write_connection(db_path: Path, *, operation: str) -> Iterator[sqlite3.Connection]:
    """为数据库初始化等写操作持有门闩，不隐式开启事务。"""
    submitted = time.monotonic()
    database = db_path.resolve()
    key = os.path.normcase(str(database))
    active_paths: set[str] = getattr(_active_write_paths, "paths", set())
    if key in active_paths:
        raise RuntimeError(f"SQLite 写事务不可嵌套：操作={operation}，数据库={database}")

    gate = _write_gate(key)
    wait_started = time.monotonic()
    if not gate.acquire(timeout=WRITE_GATE_TIMEOUT_SECONDS):
        waited = time.monotonic() - wait_started
        error = WriteGateTimeoutError(operation, database, waited)
        logger.error(
            "SQLite 写门闩等待超时 operation=%s thread=%s database=%s "
            "waited_ms=%.1f held_ms=0 result=gate_timeout",
            operation,
            current_thread().name,
            database,
            waited * 1000,
        )
        _notify_write_timing(
            WriteTiming(operation, database, waited, 0.0, "gate_timeout"),
            submitted,
            time.monotonic(),
        )
        raise error

    acquired = time.monotonic()
    waited = acquired - wait_started
    active_paths.add(key)
    _active_write_paths.paths = active_paths
    started = time.monotonic()
    cpu_started = None
    outcome = "error"
    try:
        cpu_started = _writer_cpu_time()
        with closing(open_connection(database)) as connection:
            try:
                yield connection
                if connection.in_transaction:
                    connection.commit()
                outcome = "committed"
            except BaseException:
                if connection.in_transaction:
                    connection.rollback()
                raise
    finally:
        ended = time.monotonic()
        held = ended - started
        try:
            writer_cpu_seconds = _writer_cpu_elapsed(cpu_started)
        finally:
            active_paths.remove(key)
            try:
                released = time.monotonic()
            finally:
                gate.release()
        elapsed = max(waited, held)
        if elapsed >= SLOW_WRITE_WARNING_SECONDS:
            log = logger.error if elapsed >= SLOW_WRITE_ERROR_SECONDS else logger.warning
            log(
                "SQLite 写操作耗时 operation=%s thread=%s database=%s "
                "waited_ms=%.1f held_ms=%.1f result=%s",
                operation,
                current_thread().name,
                database,
                waited * 1000,
                held * 1000,
                outcome,
            )
        _notify_write_timing(
            WriteTiming(
                operation,
                database,
                waited,
                held,
                outcome,
                writer_cpu_seconds=writer_cpu_seconds,
                monotonic_started=started,
                monotonic_ended=ended,
                gate_held_seconds=released - acquired,
                monotonic_gate_acquired=acquired,
                monotonic_gate_released=released,
                connection_mode="direct",
            ),
            submitted,
            time.monotonic(),
        )


def open_connection(
    db_path: Path,
    *,
    read_only: bool = False,
    busy_timeout: float | None = None,
    create: bool = True,
    shared_reader: bool = False,
) -> sqlite3.Connection:
    """打开一个数据库连接，等锁的时间有上限。

    Args:
        db_path: 数据库文件。父目录要已经存在。
        read_only: 只读打开已有数据库，不创建数据库。
        busy_timeout: 等锁上限（秒）。None 表示用当前的 SQLITE_BUSY_TIMEOUT_SECONDS；
            账本写入在工作线程里等得更久（D126），由调用方传入。
        create: 可写打开时是否允许创建数据库；False 使用 SQLite URI 的 mode=rw，
            目标不存在时直接失败。
        shared_reader: Disable statement reuse when threads read concurrently on this
            connection. CPython cursors can otherwise bind the same statement at once.

    Returns:
        新的连接，行用 sqlite3.Row 表示，提交刷盘级别为 SQLITE_SYNCHRONOUS。

    Raises:
        sqlite3.Error: 打不开文件，或者提交刷盘级别没有设成 SQLITE_SYNCHRONOUS。
    """
    uri = read_only or not create
    mode = "ro" if read_only else "rw"
    connect = partial(sqlite3.connect, cached_statements=0) if shared_reader else sqlite3.connect
    connection = connect(
        f"{db_path.resolve().as_uri()}?mode={mode}" if uri else str(db_path),
        timeout=SQLITE_BUSY_TIMEOUT_SECONDS if busy_timeout is None else busy_timeout,
        check_same_thread=False,
        uri=uri,
    )
    connection.row_factory = sqlite3.Row
    try:
        _set_synchronous(connection)
        connection.execute(f"PRAGMA cache_size = {SQLITE_CACHE_SIZE_KIB}")
        connection.execute(f"PRAGMA temp_store = {SQLITE_TEMP_STORE}")
        if read_only:
            connection.execute("PRAGMA query_only = ON")
    except BaseException:
        connection.close()
        raise
    return connection


def register_read_pool(db_path: Path, pool: "ReadOnlyConnectionPool") -> None:
    """Register a process-scoped shared read pool for a database path."""
    key = os.path.normcase(str(db_path.resolve()))
    with _shared_read_pools_lock:
        _shared_read_pools.setdefault(key, []).append(pool)


def unregister_read_pool(db_path: Path, pool: "ReadOnlyConnectionPool") -> None:
    """Unregister a previously registered shared read pool."""
    key = os.path.normcase(str(db_path.resolve()))
    with _shared_read_pools_lock:
        pools = _shared_read_pools.get(key)
        if not pools:
            return
        with suppress(ValueError):
            pools.remove(pool)
        if not pools:
            _shared_read_pools.pop(key, None)


@contextmanager
def read_only_connection(
    db_path: Path, *, opener: Callable[..., sqlite3.Connection] | None = None
) -> Iterator[sqlite3.Connection]:
    """Borrow from the shared read pool when available, or open a transient reader."""
    key = os.path.normcase(str(db_path.resolve()))
    with _shared_read_pools_lock:
        pools = _shared_read_pools.get(key)
        pool = pools[-1] if pools else None
    if pool is not None:
        try:
            with pool.connection() as connection:
                yield connection
            return
        except RuntimeError:
            pass
    connect = opener or open_connection
    with closing(connect(db_path, read_only=True)) as connection:
        yield connection


class ReadOnlyConnectionPool:
    """为一个 SQLite 文件复用数量有上限的只读连接。"""

    def __init__(self, db_path: Path, *, max_connections: int) -> None:
        if max_connections < 1:
            raise ValueError("只读连接池至少需要一个连接")
        self._db_path = db_path.resolve()
        self._max_connections = max_connections
        self._condition = Condition()
        self._available: list[sqlite3.Connection] = []
        self._connection_count = 0
        self._in_use = 0
        self._opened = False

    def open(self) -> None:
        """启用连接池；连接按需打开。"""
        with self._condition:
            if self._opened:
                return
            if self._in_use:
                raise RuntimeError("只读连接池关闭尚未完成")
            self._opened = True
            self._condition.notify_all()

    def close(self) -> None:
        """拒绝新租借，等待当前租借归还后关闭全部连接。"""
        with self._condition:
            if self._opened:
                self._opened = False
                available, self._available = self._available, []
                self._connection_count -= len(available)
                for connection in available:
                    connection.close()
                self._condition.notify_all()
            while self._in_use:
                self._condition.wait()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """租借一条只读连接；错误连接丢弃，成功连接归还前结束事务。"""
        connection = self._acquire()
        try:
            yield connection
        except BaseException:
            self._discard(connection)
            raise
        else:
            try:
                if connection.in_transaction:
                    connection.rollback()
            except BaseException:
                self._discard(connection)
                raise
            self._release(connection)

    def _acquire(self) -> sqlite3.Connection:
        with self._condition:
            while True:
                if not self._opened:
                    raise RuntimeError("只读连接池还没有打开")
                if self._available:
                    self._in_use += 1
                    return self._available.pop()
                if self._connection_count < self._max_connections:
                    self._connection_count += 1
                    self._in_use += 1
                    break
                self._condition.wait()

        try:
            connection = open_connection(self._db_path, read_only=True)
        except BaseException:
            with self._condition:
                self._connection_count -= 1
                self._in_use -= 1
                self._condition.notify_all()
            raise

        with self._condition:
            if self._opened:
                return connection
        self._discard(connection)
        raise RuntimeError("只读连接池已关闭")

    def _release(self, connection: sqlite3.Connection) -> None:
        with self._condition:
            if self._opened:
                self._in_use -= 1
                self._available.append(connection)
                self._condition.notify_all()
                return
        self._discard(connection)

    def _discard(self, connection: sqlite3.Connection) -> None:
        try:
            connection.close()
        finally:
            with self._condition:
                self._connection_count -= 1
                self._in_use -= 1
                self._condition.notify_all()


def _set_synchronous(connection: sqlite3.Connection) -> None:
    """在刚打开、尚未进入事务的连接上设置提交刷盘级别，并核对读回值（D209）。

    设不上时抛错而不是带着默认的 FULL 继续：与 enable_wal 一样，悄悄退回会让
    性能问题在下次卡顿时才被发现（D78）。
    """
    connection.execute(f"PRAGMA synchronous = {SQLITE_SYNCHRONOUS}")
    row = connection.execute("PRAGMA synchronous").fetchone()
    level = row[0] if row is not None else None
    if level != _SYNCHRONOUS_LEVELS[SQLITE_SYNCHRONOUS]:
        raise sqlite3.OperationalError(
            f"数据库提交刷盘级别没有设成 {SQLITE_SYNCHRONOUS}（当前为 {level!r}）"
        )


def enable_wal(connection: sqlite3.Connection) -> None:
    """把数据库切到 WAL 模式（读写不互斥），并核对真的生效了。

    设置存在数据库文件里，之后打开的连接自动沿用。切不过去时抛错，让启动失败：
    悄悄退回旧模式会在下次卡顿时才发现（D121：宁可启动失败也不假装成功）。

    Args:
        connection: 可写连接。

    Raises:
        sqlite3.Error: 切换失败，或者切换后读回来的不是 wal。
    """
    row = connection.execute("PRAGMA journal_mode = WAL").fetchone()
    mode = row[0] if row is not None else None
    if str(mode).lower() != "wal":
        raise sqlite3.OperationalError(f"数据库没有切换到 WAL 模式（当前为 {mode!r}）")
