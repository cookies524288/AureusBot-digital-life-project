"""Permission-filtered progress and explicit retry without replenishing a budget (D528)."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from sqlite3 import Connection, Row
from typing import Literal

from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.image_history import Generation, authorized, read_job
from aureus.memory.image_work import WorkRef, _valid, _work, load_work
from aureus.memory.summary_work import StaleWorkError

type Purpose = Literal["live", "history"]
type Routes = Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class ImageWorkEntry:
    """Keep owner references, observation text and provider details off this surface."""

    key: str
    revision: int
    purpose: str
    job_key: str | None
    stage: str
    state: str
    reason: str
    attempts: int
    remaining: int
    due_at: datetime
    required_route: str | None
    route_ready: bool
    cost: float | None
    retryable: bool


@dataclass(frozen=True, slots=True)
class ImageWorkPage:
    """Only permitted stages contribute to the totals or oldest due time."""

    items: tuple[ImageWorkEntry, ...]
    total: int
    stages: dict[str, int]
    oldest_due: datetime | None


def _entry(conn: Connection, item: WorkRef, routes: Routes) -> ImageWorkEntry:
    required = {"vector": "image_embedding", "recognition": "vlm", "compensate": "summarizer"}.get(
        item.stage
    )
    ready = required is None or routes(required)
    remaining = max(0, (item.attempt_limit or 0) - item.attempts)
    runnable = item.state in ("failed", "deferred") and item.attempt_limit != 0
    if item.batch_key and runnable:
        runnable = not conn.execute(
            "SELECT 1 FROM memory_image_work WHERE batch_key=? AND id<?", (item.batch_key, item.id)
        ).fetchone()
    if item.job_key:
        stage = "summary" if item.stage == "compensate" else item.stage
        path = "$." + stage
        row = conn.execute(
            """SELECT state,json_extract(limits,?)-coalesce(json_extract(attempts,?),0)
            FROM memory_image_history_jobs WHERE job_key=?""",
            (path, path, item.job_key),
        ).fetchone()
        runnable = runnable and row[0] in ("running", "completed")
        if row[1] is not None:
            remaining = min(remaining, row[1])
    return ImageWorkEntry(
        item.key,
        item.revision,
        item.purpose,
        item.job_key,
        item.stage,
        item.state,
        item.reason,
        item.attempts,
        remaining,
        item.due_at,
        required,
        ready,
        None if item.attempts else 0,
        runnable and ready and (required is None or remaining > 0) and _valid(conn, item),
    )


def page(
    conn: Connection,
    allows: ScopeCheck,
    routes: Routes,
    *,
    generation: Generation | None = None,
    purpose: Purpose | None = None,
    state: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> ImageWorkPage:
    """Filter the entire stream before offset, limit, stage counts and minimum due time."""
    if (
        type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
        or purpose not in (None, "live", "history")
        or state not in (None, "pending", "leased", "done", "deferred", "stale", "failed")
    ):
        raise ValueError("图片工作筛选或分页参数无效")
    stages: Counter[str] = Counter()
    total = 0
    oldest: float | None = None
    result: list[ImageWorkEntry] = []
    # Even a visible position can disclose a hidden sibling via their shared budget.
    job_access: dict[str, bool | None] = {}
    cursor = conn.cursor()
    cursor.row_factory = Row
    for row in cursor.execute(
        """SELECT w.*,json_extract(w.location_key,'$[1]') owner,
        json_extract(w.witness,'$.visibility') visibility FROM memory_image_work w
        LEFT JOIN memory_image_history_jobs j ON w.job_key=j.job_key
        WHERE (? IS NULL OR w.purpose=?) AND (? IS NULL OR w.state=?)
        AND (w.job_key IS NULL OR j.state<>'preparing') ORDER BY w.id DESC""",
        (purpose, purpose, state, state),
    ):
        if not allows((row["owner"], row["visibility"])):
            continue
        job_key = row["job_key"]
        if job_key and job_key not in job_access:
            try:
                job = read_job(conn, job_key, allows)
            except KeyError:
                job_access[job_key] = None
            else:
                job_access[job_key] = generation is None or authorized(
                    conn, job_key, generation, state=job.state
                )
        if job_key and job_access[job_key] is None:
            continue
        if total >= offset and len(result) < limit:
            entry = _entry(conn, _work(row), routes)
            if job_key and not job_access[job_key] and entry.state not in ("done", "stale"):
                entry = replace(entry, retryable=False, reason="processor_changed")
            result.append(entry)
        total += 1
        stages[row["stage"]] += 1
        if row["state"] in ("pending", "deferred") and (oldest is None or row["due_at"] < oldest):
            oldest = row["due_at"]
    return ImageWorkPage(
        tuple(result),
        total,
        dict(stages),
        datetime.fromtimestamp(oldest, UTC) if oldest is not None else None,
    )


def resume(
    conn: Connection,
    key: str,
    revision: int,
    remaining: int,
    allows: ScopeCheck,
    routes: Routes,
    generation: Generation,
    current: Callable[[Connection, WorkRef], bool],
    now: datetime,
) -> ImageWorkEntry:
    """A reviewed leader owns all dispatches. Never split a grouped proposal on retry."""
    item = load_work(conn, key)
    if not item or not allows((item.witness.location.owner_key, item.witness.visibility)):
        raise KeyError(key)
    job = read_job(conn, item.job_key, allows) if item.job_key else None
    entry = _entry(conn, item, routes)
    if (
        type(revision) is not int
        or revision != item.revision
        or type(remaining) is not int
        or remaining != entry.remaining
        or not entry.retryable
    ):
        raise StaleWorkError("图片工作版本或剩余额度已变化")
    members = [item]
    if item.batch_key:
        cursor = conn.cursor()
        cursor.row_factory = Row
        members = [
            _work(row)
            for row in cursor.execute(
                "SELECT * FROM memory_image_work WHERE batch_key=? ORDER BY id", (item.batch_key,)
            )
        ]
    if members[0] != item or any(
        member.state != item.state
        or not _valid(conn, member)
        or not current(conn, member)
        or not allows((member.witness.location.owner_key, member.witness.visibility))
        for member in members
    ):
        raise StaleWorkError("图片工作来源已变化")
    if job:
        if not authorized(conn, job.key, generation, state=job.state):
            raise StaleWorkError("处理配置已变化，请重新预览")
        conn.execute(
            """UPDATE memory_image_history_jobs SET state='running',updated_at=?,
            revision=revision+(state='completed') WHERE job_key=?""",
            (now.timestamp(), job.key),
        )
        for member in members:
            if not conn.execute(
                """UPDATE memory_image_history_positions SET state='pending',reason=''
                WHERE job_key=? AND work_key=? AND state IN ('pending','failed','deferred')""",
                (job.key, member.key),
            ).rowcount:
                raise StaleWorkError("图片工作位置已变化")
    conn.executemany(
        """UPDATE memory_image_work SET state='pending',reason='',due_at=?,updated_at=?,
        revision=revision+1 WHERE id=?""",
        [(now.timestamp(), now.timestamp(), member.id) for member in members],
    )
    updated = load_work(conn, key)
    assert updated
    return _entry(conn, updated, routes)
