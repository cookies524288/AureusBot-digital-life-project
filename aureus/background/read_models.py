"""可重建的同库读模型：注册、失效、构建和快照读取（3.144）。"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Protocol, cast

from loguru import logger

from aureus.common import Clock
from aureus.common.sqlite import ReadOnlyConnectionPool, open_connection, write_transaction

from .jobs import PRIORITY_FOREGROUND, Job, JobQueue

MAX_READ_MODEL_PAYLOAD_BYTES = 1_000_000
MAX_STORED_ERROR_LENGTH = 4_000
READ_MODEL_JOB_KIND = "read_model.build"


class ReadModelError(RuntimeError):
    """读模型注册、构建或读取失败。"""


class ReadModelNotFoundError(ReadModelError):
    """没有注册这个读模型。"""


class ReadModelPayloadTooLargeError(ReadModelError):
    """构建结果超过单行 JSON 上限，需要改规范化表。"""


class ReadModelCancelledError(ReadModelError):
    """构建收到协作取消。"""


class ReadModel(Protocol):
    """一个可从权威表重建的读模型。"""

    name: str
    version: int

    def source_revision(self, conn: sqlite3.Connection) -> str:
        """返回权威数据当前版本；无变化时构建可以跳过。"""
        ...

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        """只读权威表并返回可 JSON 序列化的 payload。"""
        ...


@dataclass(frozen=True)
class ReadModelSnapshot:
    """读接口可用的完整快照。"""

    name: str
    data: object
    built_at: datetime
    stale: bool
    version: int
    source_revision: str | None
    status: str
    error: str | None


@dataclass(frozen=True)
class ReadModelBuildResult:
    """一次构建的结果，供调度器日志和测试使用。"""

    name: str
    built: bool
    skipped: bool
    reason: str


class ReadModelRegistry:
    """注册读模型，把失效信号合并成后台构建任务。"""

    def __init__(
        self,
        database: Path,
        clock: Clock,
        jobs: JobQueue,
        *,
        read_pool: ReadOnlyConnectionPool | None = None,
        payload_limit_bytes: int = MAX_READ_MODEL_PAYLOAD_BYTES,
    ) -> None:
        if payload_limit_bytes < 1:
            raise ValueError("读模型 payload 上限必须大于 0")
        self._database = database
        self._clock = clock
        self._jobs = jobs
        self._read_pool = read_pool
        self._payload_limit_bytes = payload_limit_bytes
        self._models: dict[str, ReadModel] = {}
        self._build_locks: dict[str, Lock] = {}
        self._dirty_names: set[str] = set()
        self._dirty_generations: dict[str, int] = {}
        self._dirty_lock = Lock()

    def register(self, model: ReadModel) -> None:
        """登记一个读模型；同名或版本号非法时直接失败。"""
        if not model.name.strip():
            raise ValueError("读模型名称不能为空")
        if model.version < 1:
            raise ValueError("读模型版本必须大于 0")
        if model.name in self._models:
            raise ReadModelError(f"读模型 {model.name!r} 已经登记")
        self._models[model.name] = model
        self._build_locks[model.name] = Lock()
        self._dirty_generations[model.name] = 0

    @property
    def names(self) -> tuple[str, ...]:
        """已登记的读模型名称。"""
        return tuple(self._models)

    def mark_dirty(self, name: str) -> None:
        """非阻塞地标记失效；调度线程随后把状态落库并入队。

        这个方法会被时间线追加钩子调用，因此不能在这里同步写 SQLite。
        """
        self._model(name)
        with self._dirty_lock:
            self._dirty_names.add(name)
            self._dirty_generations[name] = self._dirty_generations.get(name, 0) + 1

    def pending_dirty(self) -> frozenset[str]:
        """还没有落库的失效名称。"""
        with self._dirty_lock:
            return frozenset(self._dirty_names)

    def flush_dirty(self) -> None:
        """把内存失效信号落成 read_models.dirty 并入队构建。"""
        with self._dirty_lock:
            pending = {name: self._dirty_generations.get(name, 0) for name in self._dirty_names}
        for name, generation in pending.items():
            model = self._model(name)
            self._persist_dirty(name, model.version)
            self._enqueue(name, PRIORITY_FOREGROUND)
            with self._dirty_lock:
                if self._dirty_generations.get(name, 0) == generation:
                    self._dirty_names.discard(name)

    def request_build(self, name: str, *, priority: int) -> int:
        """按指定优先级请求一次构建；相同读模型的活跃任务会合并。"""
        self._model(name)
        return self._enqueue(name, priority)

    def request_all(self, *, priority: int) -> None:
        """为所有已登记读模型请求一次构建；周期刷新使用后台优先级。"""
        for name in self._models:
            self._enqueue(name, priority)

    def build(
        self,
        name: str,
        *,
        cancelled: Callable[[], bool] | None = None,
    ) -> ReadModelBuildResult:
        """构建并原子发布一个读模型；同一模型不会并发构建。"""
        model = self._model(name)
        lock = self._build_locks[name]
        if not lock.acquire(blocking=False):
            return ReadModelBuildResult(name, built=False, skipped=True, reason="正在构建")
        generation = self._generation(name)
        started = monotonic()
        try:
            try:
                result = self._build_locked(model, generation, cancelled)
                logger.info(
                    "读模型构建完成 role=worker name={} version={} elapsed_ms={} "
                    "built={} skipped={} reason={}",
                    model.name,
                    model.version,
                    int((monotonic() - started) * 1000),
                    result.built,
                    result.skipped,
                    result.reason,
                )
                return result
            except ReadModelCancelledError as error:
                logger.warning(
                    "读模型构建取消 role=worker name={} version={} elapsed_ms={} error_type={}",
                    model.name,
                    model.version,
                    int((monotonic() - started) * 1000),
                    type(error).__name__,
                )
                raise
            except Exception as error:
                self._record_failure(
                    name,
                    model.version,
                    error,
                    elapsed_ms=int((monotonic() - started) * 1000),
                )
                raise
        finally:
            lock.release()

    def handle_job(self, job: Job, cancelled: object | None = None) -> ReadModelBuildResult:
        """调度器的 read_model.build 处理函数。"""
        name = job.payload.get("name")
        if not isinstance(name, str) or not name:
            raise ReadModelError("读模型任务缺少有效名称")
        check: Callable[[], bool] | None
        if cancelled is None:
            check = None
        elif callable(cancelled):
            check = cast(Callable[[], bool], cancelled)
        else:
            check = cancelled.is_cancelled  # type: ignore[attr-defined]
        return self.build(name, cancelled=check)

    def get_snapshot(self, name: str) -> ReadModelSnapshot | None:
        """读取快照；没有 payload 时返回 None，由接口决定 202 或 503。"""
        model = self._model(name)
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM read_models WHERE name = ?", (name,)).fetchone()
        if row is None or row["payload"] is None or row["built_at"] is None:
            return None
        try:
            data = json.loads(str(row["payload"]))
        except json.JSONDecodeError as error:
            raise ReadModelError(f"读模型 {name!r} 的 payload 不是有效 JSON") from error
        status = str(row["status"])
        with self._dirty_lock:
            pending = name in self._dirty_names
        return ReadModelSnapshot(
            name=name,
            data=data,
            built_at=datetime.fromtimestamp(float(row["built_at"]), UTC),
            stale=status != "ready" or pending or int(row["version"]) != model.version,
            version=int(row["version"]),
            source_revision=(
                None if row["source_revision"] is None else str(row["source_revision"])
            ),
            status=status,
            error=None if row["error"] is None else str(row["error"]),
        )

    def status(self) -> list[dict[str, object]]:
        """返回不含 payload 的读模型状态，供登录后的状态接口使用。"""
        with self._connection() as connection:
            rows = {
                str(row["name"]): row for row in connection.execute("SELECT * FROM read_models")
            }
        pending = self.pending_dirty()
        result: list[dict[str, object]] = []
        for name, model in self._models.items():
            row = rows.get(name)
            if row is None:
                result.append(
                    {
                        "name": name,
                        "version": model.version,
                        "status": "dirty" if name in pending else "missing",
                        "built_at": None,
                        "stale": True,
                        "error": None,
                    }
                )
                continue
            built_at = (
                None
                if row["built_at"] is None
                else datetime.fromtimestamp(float(row["built_at"]), UTC).isoformat()
            )
            result.append(
                {
                    "name": name,
                    "version": int(row["version"]),
                    "status": str(row["status"]),
                    "built_at": built_at,
                    "stale": (
                        str(row["status"]) != "ready"
                        or name in pending
                        or int(row["version"]) != model.version
                    ),
                    "error": None if row["error"] is None else str(row["error"]),
                }
            )
        return result

    def snapshot_state(self, name: str) -> dict[str, object]:
        """读取单个读模型的非 payload 状态，用于区分 202 和 503。"""
        model = self._model(name)
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM read_models WHERE name = ?", (name,)).fetchone()
        pending = self.pending_dirty()
        if row is None:
            return {
                "name": name,
                "status": "dirty" if name in pending else "missing",
                "version": model.version,
                "stale": True,
                "error": None,
            }
        return {
            "name": name,
            "status": str(row["status"]),
            "version": int(row["version"]),
            "stale": (
                str(row["status"]) != "ready"
                or name in pending
                or int(row["version"]) != model.version
            ),
            "error": None if row["error"] is None else str(row["error"]),
        }

    def _build_locked(
        self,
        model: ReadModel,
        generation: int,
        cancelled: Callable[[], bool] | None,
    ) -> ReadModelBuildResult:
        if cancelled is not None and cancelled():
            raise ReadModelCancelledError(f"读模型 {model.name} 在构建前被取消")
        payload_json: str | None = None
        with self._connection() as connection:
            connection.execute("BEGIN")
            try:
                existing = connection.execute(
                    "SELECT * FROM read_models WHERE name = ?", (model.name,)
                ).fetchone()
                revision = model.source_revision(connection)
                if (
                    existing is not None
                    and existing["payload"] is not None
                    and existing["status"] == "ready"
                    and int(existing["version"]) == model.version
                    and existing["source_revision"] == revision
                    and self._generation(model.name) == generation
                ):
                    self._clear_dirty_if_current(model.name, generation)
                    return ReadModelBuildResult(
                        model.name, built=False, skipped=True, reason="权威数据未变化"
                    )
                if (
                    existing is not None
                    and existing["payload"] is not None
                    and existing["status"] == "dirty"
                    and int(existing["version"]) == model.version
                    and existing["source_revision"] == revision
                    and self._generation(model.name) == generation
                ):
                    skip = True
                else:
                    skip = False
                if not skip:
                    payload = model.build(connection, self._clock.now().timestamp())
                    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            finally:
                if connection.in_transaction:
                    connection.rollback()

        if skip:
            with write_transaction(
                self._database, operation="background.read_model_refresh"
            ) as connection:
                latest_revision = model.source_revision(connection)
                if latest_revision != revision:
                    self._mark_dirty_row(connection, model.name, model.version)
                    self.mark_dirty(model.name)
                    return ReadModelBuildResult(
                        model.name,
                        built=False,
                        skipped=False,
                        reason="权威数据在跳过检查前变化",
                    )
                connection.execute(
                    """
                    UPDATE read_models
                    SET status = 'ready', error = NULL
                    WHERE name = ? AND version = ? AND source_revision = ?
                    """,
                    (model.name, model.version, revision),
                )
            self._clear_dirty_if_current(model.name, generation)
            return ReadModelBuildResult(
                model.name, built=False, skipped=True, reason="权威数据未变化"
            )

        if payload_json is None:
            raise ReadModelError(f"读模型 {model.name} 没有生成 payload")
        if len(payload_json.encode("utf-8")) > self._payload_limit_bytes:
            error = ReadModelPayloadTooLargeError(
                f"读模型 {model.name} 的 payload 超过 {self._payload_limit_bytes} 字节"
            )
            raise error
        if cancelled is not None and cancelled():
            self.mark_dirty(model.name)
            raise ReadModelCancelledError(f"读模型 {model.name} 在发布前被取消")

        built_at = self._clock.now().timestamp()
        with write_transaction(
            self._database, operation="background.read_model_publish"
        ) as connection:
            latest_revision = model.source_revision(connection)
            if latest_revision != revision:
                self._mark_dirty_row(connection, model.name, model.version)
                self.mark_dirty(model.name)
                return ReadModelBuildResult(
                    model.name, built=False, skipped=False, reason="构建期间权威数据变化"
                )
            connection.execute(
                """
                INSERT INTO read_models(
                    name, version, payload, built_at, source_revision, status, error
                )
                VALUES (?, ?, ?, ?, ?, 'ready', NULL)
                ON CONFLICT(name) DO UPDATE SET
                    version = excluded.version,
                    payload = excluded.payload,
                    built_at = excluded.built_at,
                    source_revision = excluded.source_revision,
                    status = 'ready',
                    error = NULL
                """,
                (model.name, model.version, payload_json, built_at, revision),
            )
        self._clear_dirty_if_current(model.name, generation)
        return ReadModelBuildResult(model.name, built=True, skipped=False, reason="已发布")

    def _enqueue(self, name: str, priority: int) -> int:
        return self._jobs.enqueue(
            READ_MODEL_JOB_KIND,
            priority=priority,
            payload={"name": name},
            unique_key=f"read_model:{name}",
        )

    def _persist_dirty(self, name: str, version: int) -> None:
        with write_transaction(
            self._database, operation="background.read_model_dirty"
        ) as connection:
            self._mark_dirty_row(connection, name, version)

    def _mark_dirty_row(self, connection, name: str, version: int) -> None:
        connection.execute(
            """
            INSERT INTO read_models(
                name, version, payload, built_at, source_revision, status, error
            )
            VALUES (?, ?, NULL, NULL, NULL, 'dirty', NULL)
            ON CONFLICT(name) DO UPDATE SET
                version = excluded.version,
                status = 'dirty',
                error = NULL
            """,
            (name, version),
        )

    def _record_failure(
        self,
        name: str,
        version: int,
        error: BaseException,
        *,
        elapsed_ms: int,
    ) -> None:
        description = f"{type(error).__name__}: {error}"[:MAX_STORED_ERROR_LENGTH]
        with write_transaction(
            self._database, operation="background.read_model_failure"
        ) as connection:
            connection.execute(
                """
                INSERT INTO read_models(
                    name, version, payload, built_at, source_revision, status, error
                )
                VALUES (?, ?, NULL, NULL, NULL, 'failed', ?)
                ON CONFLICT(name) DO UPDATE SET
                    version = excluded.version,
                    status = 'failed',
                    error = excluded.error
                """,
                (name, version, description),
            )
        logger.warning(
            "读模型构建失败 role=worker name={} version={} elapsed_ms={} error_type={}",
            name,
            version,
            elapsed_ms,
            type(error).__name__,
        )

    def _clear_dirty_if_current(self, name: str, generation: int) -> None:
        with self._dirty_lock:
            if self._dirty_generations.get(name, 0) == generation:
                self._dirty_names.discard(name)

    def _generation(self, name: str) -> int:
        with self._dirty_lock:
            return self._dirty_generations.get(name, 0)

    def _model(self, name: str) -> ReadModel:
        try:
            return self._models[name]
        except KeyError:
            raise ReadModelNotFoundError(f"没有登记读模型 {name!r}") from None

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._read_pool is not None:
            with self._read_pool.connection() as connection:
                yield connection
            return
        with closing(open_connection(self._database, read_only=True)) as connection:
            yield connection
