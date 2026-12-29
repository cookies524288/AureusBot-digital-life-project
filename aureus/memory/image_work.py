"""Bounded image work on the shared writer (D525).

Adapted from MaiBot 1.4.8, services/image_writeback_journal.py (GPL-3.0)
and A_Memorix 2.0.0, core/image/runtime.py, apply_model_description,
core/storage/metadata_image.py, claim_image_embedding_jobs,
image_embedding_job_is_publishable and claim_image_description_compensations
(AGPL-3.0). Bind leases to source generations, require unexpired authority
and charge the batch only at provider dispatch. See THIRD_PARTY.md.
"""

import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from sqlite3 import Connection, Row
from typing import Literal
from uuid import uuid4

from aureus.memory.image_observations import publish_caption
from aureus.memory.image_occurrences import (
    ImageExcludedError,
    ImageWitness,
    OccurrenceRef,
    get_occurrence,
    grant_revision,
    image_excluded,
)

SLICE = 4
LEASE = timedelta(seconds=120)
type State = Literal["pending", "leased", "done", "deferred", "stale", "failed"]


@dataclass(frozen=True, slots=True)
class WorkRef:
    """A bounded snapshot. No chat or model output travels with the work."""

    id: int
    key: str
    witness: ImageWitness
    stage: str
    generation: str
    purpose: str
    job_key: str | None
    occurrence_id: int | None
    expected_revision: int | None
    state: State
    revision: int
    attempts: int
    attempt_limit: int | None
    reason: str
    due_at: datetime
    window_key: str | None
    batch_key: str | None


@dataclass(frozen=True, slots=True)
class Claim(WorkRef):
    """A single lease. Compensation members are always checked together."""

    token: str
    expires_at: datetime
    job_revision: int | None


@dataclass(frozen=True, slots=True)
class Outcome:
    """A deferred task requires a caller that can verify its blocker has cleared."""

    state: Literal["done", "deferred", "stale", "failed"]
    reason: str = ""
    due_at: datetime | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch("[a-z0-9_]{0,128}", self.reason):
            raise ValueError("图片工作原因应为状态码")
        if self.state == "deferred" and not self.reason:
            raise ValueError("图片工作缺少暂缓原因")


type Batch = Claim | tuple[Claim, ...]


def _writer(conn: Connection) -> None:
    if not conn.in_transaction:
        raise RuntimeError("图片工作必须在写入事务内更新")


def _hash(*parts: object) -> str:
    material = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return sha256(material.encode()).hexdigest()


def _work(row: Row) -> WorkRef:
    return WorkRef(
        row["id"],
        row["work_key"],
        ImageWitness.decode(row["witness"]),
        row["stage"],
        row["generation"],
        row["purpose"],
        row["job_key"],
        row["occurrence_id"],
        row["expected_revision"],
        row["state"],
        row["revision"],
        row["attempts"],
        row["attempt_limit"],
        row["reason"],
        datetime.fromtimestamp(row["due_at"], UTC),
        row["window_key"],
        row["batch_key"],
    )


def _rows(conn: Connection, predicate: str, *args: object) -> tuple[WorkRef, ...]:
    cursor = conn.cursor()
    cursor.row_factory = Row
    return tuple(
        _work(row)
        for row in cursor.execute(f"SELECT * FROM memory_image_work WHERE {predicate}", args)
    )


def load_work(conn: Connection, key: str) -> WorkRef | None:
    """Resolve the durable receipt, including a commit that outlived cancellation."""
    rows = _rows(conn, "work_key=?", key)
    return rows[0] if rows else None


def load_acquisition(conn: Connection, witness: ImageWitness) -> WorkRef | None:
    """Load the original producer grant. A later note cannot initiate acquisition."""
    rows = _rows(
        conn,
        """location_key=? AND source_revision=? AND binding_revision=? AND stage='acquire'
           AND job_key IS NULL AND state!='stale' AND NOT EXISTS (
              SELECT 1 FROM memory_image_occurrences o
              WHERE o.location_key=memory_image_work.location_key
                AND o.source_revision=memory_image_work.source_revision
                AND o.binding_revision=memory_image_work.binding_revision
                AND o.state IN ('disabled','invalid','superseded')
           ) ORDER BY id LIMIT 1""",
        witness.location.key,
        witness.source_revision,
        witness.binding_revision,
    )
    return rows[0] if rows else None


def _window(witness: ImageWitness, purpose: str, job: str | None) -> str:
    where = witness.location
    return _hash(
        where.family,
        where.owner_key,
        where.row_id,
        witness.visibility,
        witness.observed_at.timestamp() if witness.observed_at else None,
        witness.source_revision,
        witness.grant_revision,
        purpose,
        job,
    )


def enqueue(
    conn: Connection,
    key: str,
    witness: ImageWitness,
    stage: str,
    now: datetime,
    *,
    ref: OccurrenceRef | None = None,
    purpose: str = "live",
    job_key: str | None = None,
    attempt_limit: int | None = None,
) -> WorkRef:
    """Bind the stage's input key to the exact source, purpose and reviewed job."""
    _writer(conn)
    if image_excluded(conn, witness):
        raise ImageExcludedError("该来源的图片记忆已永久移除")
    if ref and (
        ref.witness.generation_key != witness.generation_key or ref.witness.digest != witness.digest
    ):
        raise ValueError("图片工作与原件不符")
    if stage == "compensate" and (ref is None or attempt_limit is None):
        raise ValueError("图片补偿缺少原件或次数上限")
    work_key = _hash(purpose, job_key, witness.generation_key, stage, key)
    # An ignored INSERT on an AUTOINCREMENT table still advances sqlite_sequence.
    if existing := load_work(conn, work_key):
        return existing
    window = _window(witness, purpose, job_key) if stage == "compensate" else None
    if window and job_key is None:
        window = _hash(window, grant_revision(conn, "paid"))
    blocked = stage == "compensate" and attempt_limit == 0
    stamp = now.timestamp()
    conn.execute(
        """INSERT INTO memory_image_work(
            work_key,purpose,location_key,source_revision,binding_revision,witness,
            occurrence_id,expected_revision,digest,generation,stage,state,reason,
            attempt_limit,due_at,job_key,window_key,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            work_key,
            purpose,
            witness.location.key,
            witness.source_revision,
            witness.binding_revision,
            witness.encode(),
            ref.id if ref else None,
            ref.revision if ref else None,
            witness.digest,
            key,
            stage,
            "deferred" if blocked else "pending",
            "paid_disabled" if blocked else "",
            attempt_limit,
            stamp,
            job_key,
            window,
            stamp,
            stamp,
        ),
    )
    item = load_work(conn, work_key)
    assert item is not None
    return item


def _job_revision(conn: Connection, job_key: str | None) -> int | None:
    if job_key is None:
        return None
    row = conn.execute(
        "SELECT revision FROM memory_image_history_jobs WHERE job_key=? AND state='running'",
        (job_key,),
    ).fetchone()
    return row[0] if row else None


def peek(
    conn: Connection,
    now: datetime,
    limit: int = SLICE,
    *,
    stage: str = "acquire",
    job_key: str | None = None,
    cleared: tuple[str, ...] = (),
) -> tuple[WorkRef, ...]:
    """Read one runnable slice without updating leases or claiming reviewed history."""
    size = min(limit, SLICE)
    if (
        size < 1
        or stage == "caption"
        or (job_key is not None and _job_revision(conn, job_key) is None)
    ):
        return ()
    # Fetch bounded heads separately to avoid sorting the entire durable queue.
    bound = "stage=? AND job_key IS ? AND attempt_limit IS NOT 0 AND "
    stamp = now.timestamp()
    candidates = list(
        _rows(
            conn,
            bound + "state='pending' AND due_at<=? ORDER BY due_at,id LIMIT ?",
            stage,
            job_key,
            stamp,
            size,
        )
    )
    candidates.extend(
        _rows(
            conn,
            bound + "state='leased' AND lease_until<=? ORDER BY due_at,id LIMIT ?",
            stage,
            job_key,
            stamp,
            size,
        )
    )
    if cleared:
        candidates.extend(
            _rows(
                conn,
                bound
                + """state='deferred' AND due_at<=?
                AND reason IN (SELECT value FROM json_each(?)) ORDER BY due_at,id LIMIT ?""",
                stage,
                job_key,
                stamp,
                json.dumps(cleared),
                size,
            )
        )
    candidates.sort(key=lambda item: (item.due_at, item.id))
    if not candidates or stage != "compensate":
        return tuple(candidates[:size])
    first = candidates[0]
    if first.batch_key:
        members = _rows(
            conn,
            "batch_key=? AND state=? ORDER BY id LIMIT ?",
            first.batch_key,
            first.state,
            SLICE,
        )
        return members if len(members) <= size else ()
    members = _rows(
        conn,
        """window_key=? AND state='pending' AND due_at<=? AND batch_key IS NULL
           ORDER BY due_at,id LIMIT ?""",
        first.window_key,
        stamp,
        size,
    )
    # Select by due time, then keep the lowest durable ID as the billing owner.
    return tuple(sorted(members, key=lambda row: row.id))


def _batch_key(items: tuple[WorkRef, ...]) -> str:
    # The initial sorted set is immutable across deferrals, failures and restarts.
    return _hash(
        items[0].window_key,
        sorted(
            (item.witness.location.path, item.generation, item.witness.binding_revision)
            for item in items
        ),
    )


def _valid(conn: Connection, item: WorkRef) -> bool:
    if (
        item.stage == "compensate"
        and item.job_key is None
        and item.id <= grant_revision(conn, "paid")
    ):
        return False
    if image_excluded(conn, item.witness):
        return False
    if item.occurrence_id is None:
        return True
    ref = get_occurrence(conn, item.occurrence_id)
    if (
        ref is None
        or ref.state not in ("pending", "active")
        or ref.revision != item.expected_revision
        or ref.witness.generation_key != item.witness.generation_key
        or ref.witness.digest != item.witness.digest
    ):
        return False
    return (
        item.stage != "compensate"
        or conn.execute(
            """SELECT 1 FROM memory_image_observations WHERE occurrence_id=? AND state='active'
           AND kind='model_description' AND superseded_by IS NULL AND owner_revision=?""",
            (ref.id, item.generation),
        ).fetchone()
        is not None
    )


def _finish(conn: Connection, items: tuple[WorkRef, ...], result: Outcome, now: datetime) -> None:
    conn.executemany(
        """UPDATE memory_image_work SET state=?,reason=?,due_at=?,lease_token=NULL,
           lease_until=NULL,updated_at=?,revision=revision+1 WHERE id=?""",
        [
            (
                result.state,
                result.reason,
                (result.due_at or now).timestamp(),
                now.timestamp(),
                item.id,
            )
            for item in items
        ],
    )


def _exhausted(conn: Connection, items: tuple[WorkRef, ...]) -> bool:
    leader = min(items, key=lambda row: row.id)
    if leader.attempt_limit is None:
        return False
    return bool(
        conn.execute(
            "SELECT attempts>=attempt_limit FROM memory_image_work WHERE id=?", (leader.id,)
        ).fetchone()[0]
    )


def claim(
    conn: Connection,
    now: datetime,
    limit: int = SLICE,
    *,
    stage: str = "acquire",
    job_key: str | None = None,
    cleared: tuple[str, ...] = (),
) -> tuple[Claim, ...]:
    """Take due work or recover an expired lease without restoring a spent attempt."""
    _writer(conn)
    items = peek(conn, now, limit, stage=stage, job_key=job_key, cleared=cleared)
    if not items:
        return ()
    job_revision = _job_revision(conn, job_key)
    claims: list[Claim] = []
    groups = (items,) if stage == "compensate" else tuple((item,) for item in items)
    for group in groups:
        batch = _batch_key(group) if stage == "compensate" else None
        if (group[0].batch_key and group[0].batch_key != batch) or not all(
            _valid(conn, item) for item in group
        ):
            _finish(conn, group, Outcome("stale", "source_changed"), now)
            continue
        if _exhausted(conn, group):
            _finish(conn, group, Outcome("failed", "attempt_limit"), now)
            continue
        token = uuid4().hex
        expires = now + LEASE
        # A group must respect its least permissive member even after reopening.
        allowance = min(
            (item.attempt_limit for item in group if item.attempt_limit is not None),
            default=None,
        )
        for item in group:
            conn.execute(
                """UPDATE memory_image_work SET state='leased',lease_token=?,lease_until=?,
                   batch_key=?,attempt_limit=?,revision=revision+1,updated_at=?,reason=''
                   WHERE id=?""",
                (token, expires.timestamp(), batch, allowance, now.timestamp(), item.id),
            )
            claims.append(
                Claim(
                    item.id,
                    item.key,
                    item.witness,
                    item.stage,
                    item.generation,
                    item.purpose,
                    item.job_key,
                    item.occurrence_id,
                    item.expected_revision,
                    "leased",
                    item.revision + 1,
                    item.attempts,
                    allowance,
                    "",
                    item.due_at,
                    item.window_key,
                    batch,
                    token,
                    expires,
                    job_revision,
                )
            )
    return tuple(claims)


def _members(item: Batch) -> tuple[Claim, ...]:
    return (item,) if isinstance(item, Claim) else tuple(sorted(item, key=lambda row: row.id))


def _leased(conn: Connection, items: tuple[Claim, ...], now: datetime) -> bool:
    if not items:
        return False
    leader = items[0]
    if leader.job_key is not None and _job_revision(conn, leader.job_key) != leader.job_revision:
        return False
    if leader.batch_key and _batch_key(items) != leader.batch_key:
        return False
    return all(
        item.token == leader.token
        and conn.execute(
            """SELECT 1 FROM memory_image_work WHERE id=? AND work_key=? AND generation=?
               AND state='leased' AND lease_token=? AND lease_until>? AND batch_key IS ?
               AND job_key IS ? AND witness=?""",
            (
                item.id,
                item.key,
                item.generation,
                item.token,
                now.timestamp(),
                item.batch_key,
                item.job_key,
                item.witness.encode(),
            ),
        ).fetchone()
        is not None
        for item in items
    )


def current(conn: Connection, item: Batch, now: datetime) -> bool:
    """Validate local ownership. The caller rechecks the external grant in this transaction."""
    items = _members(item)
    return _leased(conn, items, now) and all(_valid(conn, member) for member in items)


def renew(conn: Connection, item: Batch, now: datetime) -> bool:
    """Only a still-current holder can extend the original lease."""
    _writer(conn)
    if not current(conn, item, now):
        return False
    conn.executemany(
        """UPDATE memory_image_work SET lease_until=?,updated_at=?,revision=revision+1
           WHERE id=?""",
        [((now + LEASE).timestamp(), now.timestamp(), member.id) for member in _members(item)],
    )
    return True


def charge(conn: Connection, item: Batch, now: datetime, *, limit: int | None = None) -> bool:
    """Debit once per dispatch on the leader. Every retry needs a new debit."""
    _writer(conn)
    if not current(conn, item, now):
        return False
    leader = _members(item)[0]
    return (
        conn.execute(
            """UPDATE memory_image_work SET attempts=attempts+1,reason='dispatched',
           updated_at=?,revision=revision+1 WHERE id=?
           AND attempts<min(attempt_limit,coalesce(?,attempt_limit))""",
            (now.timestamp(), leader.id, limit),
        ).rowcount
        == 1
    )


def settle(conn: Connection, item: Batch, result: Outcome, now: datetime) -> Outcome:
    """Commit a terminal result or a checked deferral alongside the owner's publication."""
    _writer(conn)
    items = _members(item)
    if not _leased(conn, items, now):
        return Outcome("stale", "lease_changed")
    if not all(_valid(conn, member) for member in items):
        result = Outcome("stale", "source_changed")
    elif result.state == "deferred" and _exhausted(conn, items):
        result = Outcome("failed", "attempt_limit")
    _finish(conn, items, result, now)
    return result


def caption_generation(caption: str, origin: str) -> str:
    """Bind B1 provenance and the normalized description to a stable input generation."""
    return _hash(origin, sha256(caption.strip().encode()).hexdigest())


def pending_caption(conn: Connection, witness: ImageWitness, generation: str) -> bool:
    """A later archive event is not sufficient authority to start a caption join."""
    key = _hash("live", None, witness.generation_key, "caption", generation)
    pending = load_work(conn, key)
    return bool(
        pending and pending.state == "pending" and pending.id > grant_revision(conn, "local")
    )


def observe_caption(
    conn: Connection,
    ref: OccurrenceRef | None,
    witness: ImageWitness,
    caption: str,
    origin: str,
    generation: str,
    now: datetime,
    *,
    compensation_limit: int | None = None,
    job_key: str | None = None,
) -> int | None:
    """Join an authorized note to its own original without copying pending text.

    The caller checks the note, grant and effective producer switches in this transaction.
    A missing limit means no eligible human evidence. Zero freezes local-only consent.
    """
    _writer(conn)
    if (
        origin not in ("vlm_direct", "vlm_exact")
        or not caption.strip()
        or generation != caption_generation(caption, origin)
        or witness.origin not in ("received", "forward")
        or image_excluded(conn, witness)
        or (job_key is not None and _job_revision(conn, job_key) is None)
    ):
        return None
    if job_key is None:
        start = load_acquisition(conn, witness)
        if not start or replace(witness, digest=start.witness.digest) != start.witness:
            return None
        if start.witness.digest and start.witness.digest != witness.digest:
            return None
    if ref and (
        ref.state not in ("pending", "active")
        or ref.witness.generation_key != witness.generation_key
        or ref.witness.digest != witness.digest
        or get_occurrence(conn, ref.id) != ref
    ):
        return None
    purpose = "history" if job_key else "live"
    pending = enqueue(
        conn,
        generation,
        witness,
        "caption",
        now,
        purpose=purpose,
        job_key=job_key,
        attempt_limit=compensation_limit,
    )
    if pending.state != "pending":
        return None
    if job_key is None and pending.id <= grant_revision(conn, "local"):
        _finish(conn, (pending,), Outcome("stale", "permission_changed"), now)
        return None
    if pending.witness.grant_revision != witness.grant_revision or (
        pending.witness.digest and pending.witness.digest != witness.digest
    ):
        _finish(conn, (pending,), Outcome("stale", "source_changed"), now)
        return None
    conn.execute(
        """UPDATE memory_image_work SET state='stale',reason='observation_changed',
           updated_at=?,revision=revision+1
           WHERE location_key=? AND source_revision=? AND binding_revision=?
             AND stage='caption' AND job_key IS ? AND state='pending' AND id!=?""",
        (
            now.timestamp(),
            witness.location.key,
            witness.source_revision,
            witness.binding_revision,
            job_key,
            pending.id,
        ),
    )
    if not ref or ref.state != "active":
        return None
    identifier = publish_caption(conn, ref, caption, origin, generation, now)
    _finish(conn, (pending,), Outcome("done"), now)
    if (
        identifier
        and witness.origin == "received"
        and witness.speaker_id
        and witness.observed_at
        and compensation_limit is not None
        and pending.attempt_limit is not None
    ):
        enqueue(
            conn,
            generation,
            witness,
            "compensate",
            now,
            ref=ref,
            purpose=purpose,
            job_key=job_key,
            attempt_limit=0
            if job_key is None and pending.id <= grant_revision(conn, "paid")
            else min(compensation_limit, pending.attempt_limit),
        )
    return identifier
