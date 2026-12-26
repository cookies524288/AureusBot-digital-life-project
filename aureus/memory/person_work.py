"""Bind the first confirmed reply to a finite, resumable person extraction (D516).

Adapted from MaiBot 1.4.8 PersonFactWritebackService (GPL-3.0,
src/services/memory_flow_service.py). The owning writer persists references
instead of putting mutable messages into a separate worker queue.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection

from aureus.memory.summary_protocol import (
    SummaryMessage,
    SummaryScope,
    SummaryWindow,
    source_revision,
)
from aureus.memory.summary_work import (
    Partition,
    SourceRef,
    StaleWorkError,
    WorkItem,
    cutover,
    get_work,
    invalidate_checkpoint,
    refs_for,
)

MAX_TARGETS = 3


@dataclass(frozen=True)
class ReceiptBatch:
    """An unstarted selection, or exactly the targets of an existing attempt."""

    partition: Partition
    person_id: int
    targets: tuple[SourceRef, ...]
    reply_ids: tuple[str, ...]
    work: WorkItem | None


def enqueue_receipt(
    conn: Connection,
    partition: Partition,
    reply_id: str,
    target: SummaryMessage,
    person_id: int,
    now: datetime,
) -> bool:
    """Keep a single adoption across bubbles and duplicate callbacks."""
    if (
        not target.is_human
        or not reply_id
        or not target.message_id
        or person_id <= 0
        or partition.lane != "new"
        or target.sequence <= cutover(conn, partition.family)
    ):
        return False
    ref = SourceRef(target.sequence, source_revision(target))
    key = sha256(json.dumps(("person", partition.parameters, reply_id, ref)).encode()).hexdigest()
    inserted = conn.execute(
        """INSERT INTO memory_person_receipts
               (reply_id,family,route,visibility,person_id,sequence,revision,work_key)
           VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
        (reply_id, partition.family, *partition.scope, person_id, *ref, key),
    )
    if not inserted.rowcount:
        return False
    stamp = now.timestamp()
    conn.execute(
        """INSERT INTO memory_summary_work (
            work_key,purpose,family,route,visibility,lane,start_seq,end_seq,refs,
            quiet_tail,stage,state,created_at,updated_at,next_check)
           VALUES (?,'person',?,?,?,?,?,?,?,0,'pending','pending',?,?,?)""",
        (
            key,
            *partition.parameters,
            target.sequence - 1,
            target.sequence,
            json.dumps([ref]),
            stamp,
            stamp,
            stamp,
        ),
    )
    return True


def ready_receipts(
    conn: Connection,
    now: datetime,
    allows: Callable[[SummaryScope], bool],
    *,
    limit: int = MAX_TARGETS,
) -> ReceiptBatch | None:
    """Select oldest authorized work and coalesce only receipts not yet admitted."""
    if not 1 <= limit <= MAX_TARGETS:
        raise ValueError("Invalid person receipt batch limit")
    rows = conn.execute(
        """SELECT w.family,w.route,w.visibility,r.person_id,r.bound,w.work_key
           FROM memory_summary_work w JOIN memory_person_receipts r ON r.work_key=w.work_key
           WHERE w.state='pending' AND w.next_check<=? AND w.purpose='person'
           ORDER BY w.next_check, w.created_at, w.start_seq""",
        (now.timestamp(),),
    )
    for family, route, visibility, person_id, bound, key in rows:
        part = Partition(family, (route, visibility))
        if not allows(part.scope):
            continue
        if bound:
            targets = conn.execute(
                """SELECT sequence,revision,reply_id FROM memory_person_receipts
                   WHERE work_key=? ORDER BY sequence""",
                (key,),
            ).fetchall()
        else:
            targets = conn.execute(
                """SELECT sequence,revision,reply_id FROM memory_person_receipts
                   WHERE family=? AND route=? AND visibility=? AND person_id=? AND bound=0
                   ORDER BY sequence LIMIT ?""",
                (family, route, visibility, person_id, limit),
            ).fetchall()
        return ReceiptBatch(
            part,
            person_id,
            tuple(SourceRef(row[0], row[1]) for row in targets),
            tuple(row[2] for row in targets),
            get_work(conn, key) if bound else None,
        )
    return None


def next_receipt_check(
    conn: Connection, now: datetime, allows: Callable[[SummaryScope], bool]
) -> datetime | None:
    """A later ordinary daytime marker never delays an eligible reply retry."""
    rows = conn.execute(
        """SELECT next_check,route,visibility FROM memory_summary_work
           WHERE state='pending' AND purpose='person' AND next_check>? ORDER BY next_check""",
        (now.timestamp(),),
    )
    return next(
        (
            datetime.fromtimestamp(at, now.tzinfo)
            for at, route, view in rows
            if allows((route, view))
        ),
        None,
    )


def _verify_batch(conn: Connection, batch: ReceiptBatch) -> tuple[str, ...]:
    if batch.work:
        current = get_work(conn, batch.work.key)
        if current.revision != batch.work.revision or current.state != "pending":
            raise StaleWorkError("Person work changed")
    keys = []
    for reply_id, target in zip(batch.reply_ids, batch.targets, strict=True):
        row = conn.execute(
            """SELECT work_key FROM memory_person_receipts WHERE reply_id=?
               AND family=? AND route=? AND visibility=? AND person_id=?
               AND sequence=? AND revision=? AND bound=? AND completed_at IS NULL""",
            (
                reply_id,
                batch.partition.family,
                *batch.partition.scope,
                batch.person_id,
                *target,
                batch.work is not None,
            ),
        ).fetchone()
        if not row or (batch.work and row[0] != batch.work.key):
            raise StaleWorkError("Person receipts changed")
        keys.append(row[0])
    return tuple(keys)


def reserve_receipts(
    conn: Connection, batch: ReceiptBatch, window: SummaryWindow, now: datetime
) -> WorkItem:
    """Freeze bounded context without advancing either ordinary summary cursor."""
    keys = _verify_batch(conn, batch)
    targets = tuple(ref.sequence for ref in batch.targets)
    if (
        window.scope != batch.partition.scope
        or window.targets != targets
        or tuple(
            SourceRef(m.sequence, source_revision(m))
            for m in window.messages
            if m.sequence in targets and m.is_human
        )
        != batch.targets
    ):
        raise StaleWorkError("Person targets changed")
    refs = refs_for(window)
    if batch.work:
        if batch.work.refs == refs and batch.work.start == window.start:
            return batch.work
        invalidate_checkpoint(conn, batch.work, now, "source_changed")
    else:
        conn.executemany(
            "UPDATE memory_person_receipts SET bound=1,work_key=? WHERE reply_id=?",
            [(keys[0], reply) for reply in batch.reply_ids],
        )
        conn.executemany(
            "DELETE FROM memory_summary_work WHERE work_key=?", [(key,) for key in keys[1:]]
        )
    conn.execute(
        """UPDATE memory_summary_work SET start_seq=?,end_seq=?,refs=?,updated_at=?,
           revision=revision+1 WHERE work_key=?""",
        (window.start, refs[-1].sequence, json.dumps(refs), now.timestamp(), keys[0]),
    )
    return get_work(conn, keys[0])


def drop_receipts(
    conn: Connection,
    batch: ReceiptBatch,
    now: datetime,
    reason: str,
    *,
    invalid_targets: tuple[int, ...] = (),
) -> None:
    """Retire missing or rebound targets. Keep valid neighbors and their spent attempts."""
    keys = _verify_batch(conn, batch)
    removed = [
        index
        for index, ref in enumerate(batch.targets)
        if not invalid_targets or ref.sequence in invalid_targets
    ]
    if not removed:
        raise StaleWorkError("No matching invalid receipt")
    stamp = now.timestamp()
    conn.executemany(
        """UPDATE memory_person_receipts SET completed_at=?,bound=1,work_key=''
           WHERE reply_id=?""",
        [(stamp, batch.reply_ids[i]) for i in removed],
    )
    if batch.work and len(removed) < len(keys):
        invalidate_checkpoint(conn, batch.work, now, reason)
        return
    conn.executemany(
        """UPDATE memory_summary_work SET checkpoint=NULL,refs='[]',state='invalidated',
           pending_count=0,next_check=NULL,reason=?,updated_at=?,revision=revision+1
           WHERE work_key=?""",
        [(reason, stamp, key) for key in {keys[i] for i in removed}],
    )
