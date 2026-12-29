"""Reviewed image positions, immutable limits and restart-safe controls (D528).

Adapted from MaiBot 1.4.8, src/webui/routers/memory.py,
backfill_image_memories (GPL-3.0). See THIRD_PARTY.md.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from sqlite3 import Connection, Row
from typing import Literal

from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import HistoryAction, HistoryRequest, HistoryState
from aureus.memory.image_occurrences import ImageKind, ImageWitness, occurrence_from_row
from aureus.memory.image_work import Claim, WorkRef, enqueue
from aureus.memory.summary_work import StaleWorkError

type ImageTier = Literal[1, 2, 3]
type Generation = Callable[[int], str]
PAGE_SIZE = 32


@dataclass(frozen=True, slots=True)
class ImageLimits:
    """Each counter is a separate dispatch ceiling, including provider retries."""

    vector: int = 0
    recognition: int = 0
    summary: int = 0

    def __post_init__(self) -> None:
        if any(type(n) is not int or not 0 <= n <= 2**31 - 1 for n in asdict(self).values()):
            raise ValueError("图片工作次数上限无效")


@dataclass(frozen=True, slots=True)
class ImageHistoryRequest:
    """A V2 source filter cannot by itself authorize image work."""

    selection: HistoryRequest
    tier: ImageTier
    kinds: tuple[ImageKind, ...]
    limits: ImageLimits
    owner: str | None = None

    def __post_init__(self) -> None:
        selected = self.selection
        filtered = any(
            x is not None
            for x in (
                selected.scope,
                selected.person_id,
                selected.since,
                selected.before,
                self.owner,
            )
        )
        if (
            type(self.tier) is not int
            or self.tier not in (1, 2, 3)
            or not isinstance(self.limits, ImageLimits)
            or (self.tier == 1 and self.limits.vector)
            or (self.tier < 3 and (self.limits.recognition or self.limits.summary))
            or type(self.kinds) is not tuple
            or not self.kinds
            or any(k not in ("image", "sticker") for k in self.kinds)
            or len(set(self.kinds)) != len(self.kinds)
            or selected.mode not in ("all", "selected", "priority")
            or (selected.mode == "selected") != filtered
            or any(
                t is not None and t.utcoffset() is None for t in (selected.since, selected.before)
            )
            or (selected.since and selected.before and selected.since >= selected.before)
            or (
                selected.person_id is not None
                and (type(selected.person_id) is not int or selected.person_id <= 0)
            )
            or (
                self.owner is not None
                and (not self.owner.strip() or selected.scope or selected.person_id)
            )
        ):
            raise ValueError("图片历史处理范围、档位或上限无效")


@dataclass(frozen=True, slots=True)
class ImageHistoryPreview:
    """Overlapping counts describe reviewed positions, never inaccessible owners."""

    reference: str
    tier: ImageTier
    eligible: int
    processed: int
    unresolved: int
    unavailable: int
    disallowed: int
    duplicate: int
    stale: int
    excluded: int
    assets: int
    reused: int
    requests: ImageLimits
    limits: ImageLimits
    cost: float | None
    blocked: dict[str, int]


@dataclass(frozen=True, slots=True)
class ImageHistoryJob:
    """Only fully authorized jobs disclose combined attempt totals."""

    key: str
    revision: int
    tier: ImageTier
    state: HistoryState
    processed: int
    outstanding: int
    excluded: int
    created_at: datetime
    updated_at: datetime
    attempts: ImageLimits
    limits: ImageLimits
    failed: int
    deferred: int


@dataclass(frozen=True, slots=True)
class ImagePlan:
    """Hold a hash and source bounds between preview and staging, never image bodies."""

    request: ImageHistoryRequest
    preview: ImageHistoryPreview
    digest: str
    through: int
    generation: str
    expires: datetime


@dataclass(frozen=True, slots=True)
class Position:
    """Freeze the owner binding and exactly which additional stages were reviewed."""

    witness: ImageWitness
    proof: str
    vector: bool
    recognition: bool
    summary: bool

    def encode(self) -> str:
        """Keep the reviewed generation and permitted stages with the work item."""
        return json.dumps([self.proof, self.vector, self.recognition, self.summary])

    @classmethod
    def from_work(cls, item: WorkRef) -> "Position":
        """Restore the reviewed stages for just this position."""
        return cls(item.witness, *json.loads(item.generation))


def imported(conn: Connection, owner: str, through: int) -> Iterator[ImageWitness]:
    """An installation's local projection is its only historical source."""
    cursor = conn.cursor()
    cursor.row_factory = Row
    after = 0
    while page := cursor.execute(
        """SELECT * FROM memory_image_occurrences WHERE owner_key=? AND id>? AND id<=?
        AND family IN ('maibot','package') AND state IN ('active','pending') ORDER BY id LIMIT ?""",
        (owner, after, through, PAGE_SIZE),
    ).fetchall():
        for row in page:
            yield occurrence_from_row(row).witness
        after = page[-1]["id"]


def import_bound(conn: Connection, owner: str) -> int:
    """Freeze the last position of one approved installation."""
    return conn.execute(
        """SELECT coalesce(max(id),0) FROM memory_image_occurrences WHERE owner_key=?
        AND family IN ('maibot','package')""",
        (owner,),
    ).fetchone()[0]


def observation_version(conn: Connection, identifier: int) -> tuple[str, bool]:
    """A correction, disable or unlink must fence a reviewed automatic refresh."""
    fingerprint = sha256()
    locked = False
    for row in conn.execute(
        """SELECT id,revision,kind,state FROM memory_image_observations
        WHERE occurrence_id=? ORDER BY id""",
        (identifier,),
    ):
        fingerprint.update(str(tuple(row)).encode())
        locked |= row[2] in ("manual", "correction") or row[3] == "disabled"
    for row in conn.execute(
        "SELECT id,revision,state FROM memory_image_links WHERE occurrence_id=? ORDER BY id",
        (identifier,),
    ):
        fingerprint.update(str(tuple(row)).encode())
    return fingerprint.hexdigest(), locked


def read_job(
    conn: Connection, key: str, allows: ScopeCheck, *, preparing: bool = False
) -> ImageHistoryJob:
    """Suppress aggregate totals unless all surviving positions are visible."""
    cursor = conn.cursor()
    cursor.row_factory = Row
    row = cursor.execute(
        "SELECT * FROM memory_image_history_jobs WHERE job_key=?", (key,)
    ).fetchone()
    if not row or (row["state"] == "preparing" and not preparing):
        raise KeyError(key)
    counts: Counter[str] = Counter()
    for owner, visibility, state, count in conn.execute(
        """SELECT json_extract(location_key,'$[1]'),json_extract(witness,'$.visibility'),
        state,count(*) FROM memory_image_history_positions WHERE job_key=? GROUP BY 1,2,3""",
        (key,),
    ):
        if not allows((owner, visibility)):
            raise KeyError(key)
        counts[state] += count
    if not counts:
        raise KeyError(key)
    return ImageHistoryJob(
        key,
        row["revision"],
        row["tier"],
        row["state"],
        counts["done"],
        counts["pending"] + counts["leased"],
        counts["excluded"] + counts["stale"] + counts["cancelled"],
        datetime.fromtimestamp(row["created_at"], UTC),
        datetime.fromtimestamp(row["updated_at"], UTC),
        ImageLimits(**json.loads(row["attempts"])),
        ImageLimits(**json.loads(row["limits"])),
        counts["failed"],
        counts["deferred"],
    )


def jobs(conn: Connection, allows: ScopeCheck, limit: int) -> Iterator[ImageHistoryJob]:
    """List activated jobs, with open controls ahead of completed history."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("图片历史页大小无效")
    for (key,) in conn.execute(
        """SELECT job_key FROM memory_image_history_jobs WHERE state<>'preparing'
        ORDER BY state IN ('running','paused') DESC,updated_at DESC,rowid DESC"""
    ):
        try:
            job = read_job(conn, key, allows)
        except KeyError:
            continue
        yield job
        limit -= 1
        if not limit:
            return


def begin(conn: Connection, key: str, plan: ImagePlan, now: datetime) -> None:
    """Create an inert staging receipt for one unconsumed review."""
    if conn.execute(
        "SELECT 1 FROM memory_image_history_jobs WHERE reference=? OR state='preparing'",
        (plan.preview.reference,),
    ).fetchone():
        raise StaleWorkError("图片历史选择已确认或其他选择正在准备")
    selection = json.dumps(
        dict(
            request=asdict(plan.request),
            through=plan.through,
            generation=plan.generation,
            digest=plan.digest,
            count=plan.preview.eligible,
        ),
        default=str,
    )
    conn.execute(
        """INSERT INTO memory_image_history_jobs(job_key,reference,tier,selection,limits,state,
        created_at,updated_at) VALUES(?,?,?,?,?,'preparing',?,?)""",
        (
            key,
            plan.preview.reference,
            plan.request.tier,
            selection,
            json.dumps(asdict(plan.request.limits)),
            now.timestamp(),
            now.timestamp(),
        ),
    )


def stage(conn: Connection, key: str, offset: int, page: Sequence[Position], now: datetime) -> None:
    """Bind a bounded, ordered page to the reviewed job."""
    if not conn.execute(
        "SELECT 1 FROM memory_image_history_jobs WHERE job_key=? AND state='preparing'", (key,)
    ).fetchone():
        raise StaleWorkError("图片历史选择已失效")
    for index, position in enumerate(page, offset):
        witness = position.witness
        work = enqueue(
            conn, position.encode(), witness, "local", now, purpose="history", job_key=key
        )
        conn.execute(
            """INSERT INTO memory_image_history_positions
            (job_key,position,location_key,witness,stage,work_key) VALUES(?,?,?,?,'local',?)""",
            (key, index, witness.location.key, witness.encode(), work.key),
        )


def abandon(conn: Connection, key: str) -> None:
    """Remove only unpublished staging rows, including in standalone stores."""
    if conn.execute(
        "SELECT 1 FROM memory_image_history_jobs WHERE job_key=? AND state='preparing'", (key,)
    ).fetchone():
        conn.execute("DELETE FROM memory_image_history_positions WHERE job_key=?", (key,))
        conn.execute("DELETE FROM memory_image_work WHERE job_key=?", (key,))
        conn.execute("DELETE FROM memory_image_history_jobs WHERE job_key=?", (key,))


def activate(
    conn: Connection, key: str, plan: ImagePlan, allows: ScopeCheck, now: datetime
) -> ImageHistoryJob:
    """Allow processing only after the full selection has been rechecked."""
    staged = read_job(conn, key, allows, preparing=True)
    if (
        plan.expires <= now
        or staged.outstanding != plan.preview.eligible
        or not conn.execute(
            """UPDATE memory_image_history_jobs SET state='running',updated_at=?
        WHERE job_key=? AND state='preparing'""",
            (now.timestamp(), key),
        ).rowcount
    ):
        raise StaleWorkError("请重新预览图片历史处理范围")
    return read_job(conn, key, allows)


def _suspend(conn: Connection, key: str, now: datetime, *, cancel: bool) -> None:
    state = "cancelled" if cancel else "paused"
    conn.execute(
        """UPDATE memory_image_history_jobs SET state=?,revision=revision+1,updated_at=?
        WHERE job_key=?""",
        (state, now.timestamp(), key),
    )
    conn.execute(
        """UPDATE memory_image_work SET state=?,reason=?,revision=revision+1,
        lease_token=NULL,lease_until=NULL,updated_at=? WHERE job_key=?
        AND (state='leased' OR (? AND state IN ('pending','deferred')))""",
        ("stale" if cancel else "pending", state, now.timestamp(), key, cancel),
    )
    if cancel:
        conn.execute(
            """UPDATE memory_image_history_positions SET state='cancelled',reason='cancelled'
            WHERE job_key=? AND state IN ('pending','leased','deferred')""",
            (key,),
        )


def recover_interrupted(conn: Connection, now: datetime) -> None:
    """Discard incomplete preparation and pause all previously confirmed work."""
    for key, state in conn.execute(
        "SELECT job_key,state FROM memory_image_history_jobs WHERE state IN ('preparing','running')"
    ).fetchall():
        if state == "preparing":
            abandon(conn, key)
        else:
            _suspend(conn, key, now, cancel=False)


def authorized(
    conn: Connection, key: str, generation: Generation, *, state: str = "running"
) -> bool:
    """Validate the same processor versions and producer gates as at review."""
    row = conn.execute(
        """SELECT tier,json_extract(selection,'$.generation') FROM memory_image_history_jobs
        WHERE job_key=? AND state=?""",
        (key, state),
    ).fetchone()
    return bool(row and row[1] == generation(row[0]))


def control(
    conn: Connection,
    key: str,
    action: HistoryAction,
    revision: int,
    allows: ScopeCheck,
    generation: Generation,
    now: datetime,
) -> ImageHistoryJob:
    """Fence old leases before exposing changed operator controls."""
    job = read_job(conn, key, allows)
    expected = {"pause": ("running",), "resume": ("paused",), "cancel": ("paused", "running")}
    if (
        type(revision) is not int
        or revision != job.revision
        or job.state not in expected.get(action, ())
    ):
        raise StaleWorkError("图片历史任务状态已变化")
    if action == "resume":
        if not authorized(conn, key, generation, state="paused"):
            raise StaleWorkError("处理配置已变化，请重新预览")
        conn.execute(
            """UPDATE memory_image_history_jobs SET state='running',revision=revision+1,updated_at=?
            WHERE job_key=?""",
            (now.timestamp(), key),
        )
    else:
        _suspend(conn, key, now, cancel=action == "cancel")
    return read_job(conn, key, allows)


def bind(conn: Connection, item: WorkRef) -> None:
    """Only the current reviewed position advances to its next stage."""
    if not conn.execute(
        """UPDATE memory_image_history_positions SET stage=?,state='pending',reason='',work_key=?
        WHERE job_key=? AND location_key=? AND state='pending'""",
        (item.stage, item.key, item.job_key, item.witness.location.key),
    ).rowcount:
        raise StaleWorkError("图片位置已失效")


def synchronize(conn: Connection, key: str, now: datetime) -> None:
    """Keep spent attempts, completed siblings and stale positions across a pause."""
    conn.execute(
        """UPDATE memory_image_history_positions AS p SET state=w.state,reason=w.reason
        FROM memory_image_work AS w WHERE p.job_key=? AND w.job_key=p.job_key
        AND w.work_key=p.work_key AND p.state='pending'
        AND w.state IN ('done','failed','stale','deferred')""",
        (key,),
    )
    conn.execute(
        """UPDATE memory_image_history_jobs SET state='completed',revision=revision+1,updated_at=?
        WHERE job_key=? AND state='running' AND NOT EXISTS(
        SELECT 1 FROM memory_image_history_positions WHERE job_key=? AND state='pending')""",
        (now.timestamp(), key, key),
    )


def budget(conn: Connection, item: Claim, now: datetime) -> bool:
    """Reserve one job-wide attempt on the same transaction as the item debit."""
    stage = "summary" if item.stage == "compensate" else item.stage
    path = "$." + stage
    return (
        conn.execute(
            """UPDATE memory_image_history_jobs SET attempts=json_set(attempts,?,
        coalesce(json_extract(attempts,?),0)+1),updated_at=? WHERE job_key=? AND state='running'
        AND revision=? AND coalesce(json_extract(attempts,?),0)<json_extract(limits,?)""",
            (path, path, now.timestamp(), item.job_key, item.job_revision, path, path),
        ).rowcount
        == 1
    )


def running(conn: Connection) -> Iterator[str]:
    """Launch older jobs first without counting preparation as consent."""
    for (key,) in conn.execute(
        """SELECT job_key FROM memory_image_history_jobs WHERE state='running'
        ORDER BY updated_at,rowid"""
    ):
        yield key


def limits(conn: Connection, key: str) -> ImageLimits:
    """Re-read the reviewed ceilings, never current proposed limits."""
    row = conn.execute(
        "SELECT limits FROM memory_image_history_jobs WHERE job_key=?", (key,)
    ).fetchone()
    return ImageLimits(**json.loads(row[0]))


def charge(conn: Connection, items: tuple[Claim, ...], now: datetime, limit: int) -> bool:
    """Atomically debit both the item and job, accounting for retries and grouped items."""
    from aureus.memory import image_work

    conn.execute("SAVEPOINT image_debit")
    charged = image_work.charge(conn, items, now, limit=limit) and budget(conn, items[0], now)
    if not charged:
        conn.execute("ROLLBACK TO image_debit")
    conn.execute("RELEASE image_debit")
    return charged


def ready(conn: Connection, now: datetime) -> tuple[str, str] | None:
    """Advance one position to completion before starting its next independent sibling."""
    for key in running(conn):
        row = conn.execute(
            """SELECT p.stage FROM memory_image_history_positions p
            JOIN memory_image_work w ON w.work_key=p.work_key
            WHERE p.job_key=? AND p.state='pending' AND p.stage<>'compensate'
            AND (w.state<>'leased' OR w.lease_until<=?) ORDER BY p.position LIMIT 1""",
            (key, now.timestamp()),
        ).fetchone()
        if row:
            return key, row[0]
    return None


def summary_item(conn: Connection, now: datetime) -> WorkRef | None:
    """Share the V2 idle admission slot, without borrowing any live work receipt."""
    from aureus.memory.image_work import peek

    for key in running(conn):
        if work := peek(conn, now, stage="compensate", job_key=key):
            return work[0]
    return None
