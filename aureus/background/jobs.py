"""后台任务队列：持久化、优先级、租约和有限重试（3.144）。"""

import json
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from aureus.common import Clock
from aureus.common.sqlite import open_connection, write_transaction

PRIORITY_USER = 0
PRIORITY_FOREGROUND = 1
PRIORITY_BACKGROUND = 2

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 1.0
MAX_RETRY_BACKOFF_SECONDS = 30.0
MAX_STORED_ERROR_LENGTH = 4_000

# Several workers can share one owner. Each successful claim increments attempts.
_ACTIVE_LEASE = (
    "id = ? AND state = 'running' AND lease_owner = ? AND attempts = ? AND lease_until > ?"
)


class JobState(StrEnum):
    """任务状态；只有 queued 和 running 是非终态。"""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobQueueError(RuntimeError):
    """任务队列操作失败。"""


class JobNotFoundError(JobQueueError):
    """指定的任务不存在。"""


class JobStateError(JobQueueError):
    """任务当前状态不允许这次操作。"""


@dataclass(frozen=True)
class Job:
    """一条持久化后台任务。"""

    id: int
    kind: str
    priority: int
    payload: dict[str, object]
    state: JobState
    attempts: int
    not_before: float | None
    lease_owner: str | None
    lease_until: float | None


class JobQueue:
    """SQLite 中的后台任务队列。

    所有写操作都走短事务；同一 ``unique_key`` 只有一个 queued/running 任务。
    用户触发、前台和后台分别使用 0、1、2，数字越小越先领取。
    """

    def __init__(
        self,
        database: Path,
        clock: Clock,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("任务最多尝试次数至少为 1")
        if retry_backoff_seconds <= 0:
            raise ValueError("任务重试退避必须大于 0")
        self._database = database
        self._clock = clock
        self._max_attempts = max_attempts
        self._retry_backoff_seconds = retry_backoff_seconds

    def enqueue(
        self,
        kind: str,
        *,
        priority: int,
        payload: dict[str, object],
        unique_key: str | None = None,
    ) -> int:
        """加入任务；相同 unique_key 的 queued/running 任务会合并。

        合并时保留最早的 id，并把优先级提升到更紧急的一级，确保用户刷新不会被
        已排队的后台刷新压住。
        """
        if not kind.strip():
            raise ValueError("任务类型不能为空")
        if priority not in (PRIORITY_USER, PRIORITY_FOREGROUND, PRIORITY_BACKGROUND):
            raise ValueError("任务优先级只能是 0、1 或 2")
        if unique_key is not None and not unique_key.strip():
            raise ValueError("任务合并键不能为空")
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        now = self._clock.now().timestamp()
        with write_transaction(self._database, operation="background.enqueue") as connection:
            if unique_key is not None:
                existing = connection.execute(
                    """
                    SELECT id, priority, not_before
                    FROM background_jobs
                    WHERE unique_key = ? AND state IN ('queued', 'running')
                    ORDER BY id
                    LIMIT 1
                    """,
                    (unique_key,),
                ).fetchone()
                if existing is not None:
                    connection.execute(
                        """
                        UPDATE background_jobs
                        SET priority = ?, payload = ?,
                            not_before = CASE
                                WHEN not_before IS NULL OR not_before > ? THEN ?
                                ELSE not_before
                            END
                        WHERE id = ?
                        """,
                        (
                            min(priority, int(existing["priority"])),
                            payload_json,
                            now,
                            now,
                            existing["id"],
                        ),
                    )
                    return int(existing["id"])
            cursor = connection.execute(
                """
                INSERT INTO background_jobs(
                    kind, priority, payload, unique_key, state, attempts,
                    not_before, created_at
                )
                VALUES (?, ?, ?, ?, 'queued', 0, ?, ?)
                """,
                (kind, priority, payload_json, unique_key, now, now),
            )
            job_id = cursor.lastrowid
            if job_id is None:
                raise JobQueueError("SQLite 没有返回新任务编号")
            return int(job_id)

    def claim(self, owner: str, now: float, lease_seconds: float) -> Job | None:
        """领取一条到期任务并写入租约；没有可领取任务时返回 None。"""
        if not owner.strip():
            raise ValueError("租约所有者不能为空")
        if lease_seconds <= 0:
            raise ValueError("租约时长必须大于 0")
        # 空轮询只读；有候选时仍在写事务中重新回收并选择，避免重复领取。
        with closing(open_connection(self._database, read_only=True)) as reader:
            candidate = reader.execute(
                "SELECT 1 FROM background_jobs WHERE "
                "(state = 'queued' AND (not_before IS NULL OR not_before <= ?)) "
                "OR (state = 'running' AND lease_until <= ?) LIMIT 1",
                (now, now),
            ).fetchone()
        if candidate is None:
            return None
        with write_transaction(self._database, operation="background.claim") as connection:
            self._recover_expired(connection, now)
            row = connection.execute(
                """
                SELECT *
                FROM background_jobs
                WHERE state = 'queued'
                  AND (not_before IS NULL OR not_before <= ?)
                ORDER BY priority, id
                LIMIT 1
                """,
                (now,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """
                UPDATE background_jobs
                SET state = 'running', attempts = attempts + 1,
                    lease_owner = ?, lease_until = ?, started_at = ?,
                    finished_at = NULL, last_error = NULL
                WHERE id = ?
                """,
                (owner, now + lease_seconds, now, row["id"]),
            )
            claimed = connection.execute(
                "SELECT * FROM background_jobs WHERE id = ?", (row["id"],)
            ).fetchone()
        assert claimed is not None
        return _job_from_row(claimed)

    def complete(self, job: Job, *, result: dict[str, object] | None = None) -> bool:
        """Settle this claim only. Results are stored by the owning handler."""
        del result
        with write_transaction(self._database, operation="background.complete") as connection:
            now = self._clock.now().timestamp()
            cursor = connection.execute(
                f"""
                UPDATE background_jobs
                SET state = 'succeeded', finished_at = ?,
                    lease_owner = NULL, lease_until = NULL, last_error = NULL
                WHERE {_ACTIVE_LEASE}
                """,
                (now, job.id, job.lease_owner, job.attempts, now),
            )
            return cursor.rowcount == 1

    def renew(self, job: Job, now: float, lease_seconds: float) -> bool:
        """Renew only an unexpired lease held by the same claim."""
        if lease_seconds <= 0:
            raise ValueError("租约时长必须大于 0")
        with write_transaction(self._database, operation="background.renew") as connection:
            now = max(now, self._clock.now().timestamp())
            cursor = connection.execute(
                f"""
                UPDATE background_jobs
                SET lease_until = ?
                WHERE {_ACTIVE_LEASE}
                """,
                (now + lease_seconds, job.id, job.lease_owner, job.attempts, now),
            )
            return cursor.rowcount == 1

    def fail(self, job: Job, *, error: str, retry: bool) -> bool:
        """Apply failure and retry backoff only while this attempt owns the lease."""
        with write_transaction(self._database, operation="background.fail") as connection:
            now = self._clock.now().timestamp()
            params = (job.id, job.lease_owner, job.attempts, now)
            stored_error = error[:MAX_STORED_ERROR_LENGTH]
            if retry and job.attempts < self._max_attempts:
                delay = min(
                    self._retry_backoff_seconds * (2 ** max(0, job.attempts - 1)),
                    MAX_RETRY_BACKOFF_SECONDS,
                )
                cursor = connection.execute(
                    f"""
                    UPDATE background_jobs
                    SET state = 'queued', not_before = ?, lease_owner = NULL,
                        lease_until = NULL, finished_at = NULL, last_error = ?
                    WHERE {_ACTIVE_LEASE}
                    """,
                    (now + delay, stored_error, *params),
                )
            else:
                cursor = connection.execute(
                    f"""
                    UPDATE background_jobs
                    SET state = 'failed', finished_at = ?, lease_owner = NULL,
                        lease_until = NULL, last_error = ?
                    WHERE {_ACTIVE_LEASE}
                    """,
                    (now, stored_error, *params),
                )
            return cursor.rowcount == 1

    def cancel(self, job: int | Job) -> bool:
        """An explicit administrative ID can cancel any active job. Workers pass a claim."""
        with write_transaction(self._database, operation="background.cancel") as connection:
            now = self._clock.now().timestamp()
            if isinstance(job, int):
                predicate = "id = ? AND state IN ('queued', 'running')"
                params: tuple[object, ...] = (job,)
            else:
                predicate = _ACTIVE_LEASE
                params = (job.id, job.lease_owner, job.attempts, now)
            cursor = connection.execute(
                f"""
                UPDATE background_jobs
                SET state = 'cancelled', finished_at = ?, lease_owner = NULL,
                    lease_until = NULL, last_error = NULL
                WHERE {predicate}
                """,
                (now, *params),
            )
            if cursor.rowcount == 1:
                return True
            if (
                isinstance(job, int)
                and connection.execute(
                    "SELECT 1 FROM background_jobs WHERE id = ?", (job,)
                ).fetchone()
                is None
            ):
                raise JobNotFoundError(f"任务 {job} 不存在")
            return False

    def recover(self, now: float) -> int:
        """把租约已过期的 running 任务恢复为 queued 或 failed。"""
        with write_transaction(self._database, operation="background.recover") as connection:
            return self._recover_expired(connection, now)

    def get(self, job_id: int) -> Job | None:
        """读取一条任务。"""
        with closing(open_connection(self._database, read_only=True)) as connection:
            row = connection.execute(
                "SELECT * FROM background_jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return None if row is None else _job_from_row(row)

    def counts(self) -> dict[str, int]:
        """按状态统计任务数，包含数量为 0 的状态。"""
        result = {state.value: 0 for state in JobState}
        with closing(open_connection(self._database, read_only=True)) as connection:
            for row in connection.execute(
                "SELECT state, count(*) AS total FROM background_jobs GROUP BY state"
            ):
                result[str(row["state"])] = int(row["total"])
        return result

    def running_jobs(self) -> list[Job]:
        """列出正在运行的任务，按开始时间排序。"""
        with closing(open_connection(self._database, read_only=True)) as connection:
            rows = connection.execute(
                "SELECT * FROM background_jobs WHERE state = 'running' ORDER BY started_at, id"
            ).fetchall()
        return [_job_from_row(row) for row in rows]

    def _recover_expired(self, connection, now: float) -> int:
        rows = connection.execute(
            """
            SELECT id, attempts
            FROM background_jobs
            WHERE state = 'running' AND lease_until IS NOT NULL AND lease_until <= ?
            ORDER BY id
            """,
            (now,),
        ).fetchall()
        for row in rows:
            attempts = int(row["attempts"])
            if attempts < self._max_attempts:
                delay = min(
                    self._retry_backoff_seconds * (2 ** max(0, attempts - 1)),
                    MAX_RETRY_BACKOFF_SECONDS,
                )
                connection.execute(
                    """
                    UPDATE background_jobs
                    SET state = 'queued', not_before = ?, lease_owner = NULL,
                        lease_until = NULL, finished_at = NULL,
                        last_error = '租约超时，已重新排队'
                    WHERE id = ?
                    """,
                    (now + delay, row["id"]),
                )
            else:
                connection.execute(
                    """
                    UPDATE background_jobs
                    SET state = 'failed', finished_at = ?, lease_owner = NULL,
                        lease_until = NULL, last_error = '租约超时，重试次数已用尽'
                    WHERE id = ?
                    """,
                    (now, row["id"]),
                )
        return len(rows)


def _job_from_row(row) -> Job:
    payload = json.loads(str(row["payload"]))
    if not isinstance(payload, dict):
        raise JobQueueError(f"任务 {row['id']} 的 payload 不是 JSON 对象")
    return Job(
        id=int(row["id"]),
        kind=str(row["kind"]),
        priority=int(row["priority"]),
        payload=payload,
        state=JobState(str(row["state"])),
        attempts=int(row["attempts"]),
        not_before=_optional_float(row["not_before"]),
        lease_owner=row["lease_owner"],
        lease_until=_optional_float(row["lease_until"]),
    )


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float, str)):
        return float(value)
    raise JobQueueError(f"任务时间字段不是数字：{type(value).__name__}")
