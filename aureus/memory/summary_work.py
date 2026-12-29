"""Reserve and settle ordered conversation windows in the caller's transaction (D516).

Adapted from MaiBot 1.4.8 ChatSummaryWritebackService (GPL-3.0,
src/services/memory_flow_service.py) and A_Memorix 2.0.0 SummaryImporter
(AGPL-3.0, src/A_memorix/core/utils/summary_importer.py). Source sequences
replace message counts and scoped snapshots replace the host's external IDs.
"""

import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from dataclasses import field as data_field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import pairwise
from sqlite3 import Connection, Row
from typing import Literal, NamedTuple

from aureus.memory.fact_dependencies import PendingFact, SummaryUnit
from aureus.memory.history_progress import complete_history_work
from aureus.memory.image_acquisition import discard_forwards, discard_image_sources
from aureus.memory.summary_protocol import SummaryDelta, SummaryScope, SummaryWindow, validate_delta

type Family = Literal["inbox", "timeline"]
type Lane = Literal["new", "historical"]
type Stage = Literal["pending", "extracted", "validated", "deduplicated", "committed"]
type State = Literal["pending", "paused", "committed", "invalidated"]
_RETRY_INTERVAL = timedelta(minutes=1)
_PARTITION = "family=? AND route=? AND visibility=? AND lane=? AND purpose='summary'"
_UNRESOLVED = "state IN ('pending','paused')"


class StaleWorkError(ValueError):
    """Another operation changed the source range or checkpoint before this write."""


@dataclass(frozen=True)
class Partition:
    """One native sequence space and processing lane, never a recall boundary."""

    family: Family
    scope: SummaryScope
    lane: Lane = "new"

    @property
    def parameters(self) -> tuple[str, str, str, str]:
        """Return the SQL key in schema order."""
        return self.family, *self.scope, self.lane


@dataclass(frozen=True)
class Progress:
    """Only the resolved prefix is free of outstanding work."""

    cutover: int
    scan: int
    resolved: int
    known: bool


class SourceRef(NamedTuple):
    """Identify a single authorized original without copying its text."""

    sequence: int
    revision: str


@dataclass(frozen=True)
class WorkItem:
    """Immutable input for one writer operation or off-thread validation."""

    key: str
    partition: Partition
    purpose: str
    start: int
    end: int
    quiet_tail: bool
    refs: tuple[SourceRef, ...]
    stage: Stage
    state: State
    revision: int
    attempts: int
    stage_attempts: int
    attempt_limit: int | None
    reviewed: int
    reason: str
    field: str
    pending_count: int
    accepted_count: int
    next_check: datetime | None
    created_at: datetime
    updated_at: datetime
    checkpoint: str | None = data_field(repr=False)


@dataclass(frozen=True)
class WorkOutcome:
    """A failure keeps the affected unit pending. A verified empty success has no IDs."""

    reason: str = ""
    field: str = ""
    pause: bool = False
    dispatched: bool = True
    committed_ids: tuple[int, ...] = ()
    pending_count: int = 1


@dataclass(frozen=True)
class WorkReceipt:
    """The result observed in the same transaction as publication."""

    committed_ids: tuple[int, ...]
    outstanding: int
    next_check: datetime | None
    revision: int


def summary_cursor(conn: Connection, scope: SummaryScope) -> int:
    """Read the legacy contiguous prefix shared by both lanes."""
    row = conn.execute(
        "SELECT sequence FROM memory_summary_cursors WHERE route=? AND visibility=?", scope
    ).fetchone()
    return row[0] if row is not None else 0


def cutover(conn: Connection, family: Family) -> int:
    """Read the immutable per-family fence recorded during the upgrade."""
    return conn.execute(
        "SELECT sequence FROM memory_summary_cutover WHERE family=?", (family,)
    ).fetchone()[0]


def progress(conn: Connection, partition: Partition) -> Progress:
    """Discover late scopes without advancing them or writing during a scan."""
    fence = cutover(conn, partition.family)
    row = conn.execute(
        """SELECT scan,resolved FROM memory_summary_progress
           WHERE family=? AND route=? AND visibility=? AND lane=?""",
        partition.parameters,
    ).fetchone()
    if row is not None:
        return Progress(fence, row[0], row[1], True)
    legacy = summary_cursor(conn, partition.scope)
    start = max(legacy, fence) if partition.lane == "new" else min(legacy, fence)
    return Progress(fence, start, start, False)


def account_empty_history(conn: Connection, partition: Partition) -> None:
    """Mark only a source-verified empty historical interval before the first reservation."""
    history = replace(partition, lane="historical")
    state = progress(conn, history)
    if state.known:
        raise StaleWorkError("Historical coverage already initialized")
    _save_progress(conn, history, state.cutover, state.cutover)


def _save_progress(conn: Connection, partition: Partition, scan: int, resolved: int) -> None:
    conn.execute(
        """INSERT INTO memory_summary_progress(family,route,visibility,lane,scan,resolved)
           VALUES(?,?,?,?,?,?)
           ON CONFLICT(family, route, visibility, lane) DO UPDATE SET
               scan=excluded.scan, resolved=excluded.resolved""",
        (*partition.parameters, scan, resolved),
    )


def _resolve_prefix(conn: Connection, partition: Partition) -> None:
    # Physical sequence gaps can belong to unrelated conversations. Use the
    # previous scan position of the first outstanding range, not its first ID.
    current = progress(conn, partition)
    hole = conn.execute(
        f"""SELECT min(start_seq) FROM memory_summary_work
            WHERE {_PARTITION} AND {_UNRESOLVED}""",
        partition.parameters,
    ).fetchone()[0]
    resolved = current.scan if hole is None else hole
    if resolved == current.resolved:
        return
    _save_progress(conn, partition, current.scan, resolved)
    _sync_legacy(conn, partition)


def _sync_legacy(conn: Connection, partition: Partition) -> None:
    history = progress(conn, replace(partition, lane="historical"))
    legacy = history.resolved
    if legacy == history.cutover:
        legacy = progress(conn, replace(partition, lane="new")).resolved
    if legacy > summary_cursor(conn, partition.scope):
        conn.execute(
            """INSERT INTO memory_summary_cursors VALUES (?, ?, ?)
               ON CONFLICT(route, visibility) DO UPDATE SET sequence=excluded.sequence""",
            (*partition.scope, legacy),
        )


def _compact(conn: Connection, item: WorkItem, accepted: int, *, job: bool) -> None:
    """Keep the latest receipt, cumulative counts and every outstanding hole."""
    conn.execute(
        """UPDATE memory_summary_progress SET completed=completed+1, accepted=accepted+?,
           attempts=attempts+? WHERE family=? AND route=? AND visibility=? AND lane=?""",
        (accepted + item.accepted_count, item.attempts, *item.partition.parameters),
    )
    # The progress prefix and job-specific sparse positions hold the full
    # historical coverage. Leave cancelled attempts and unresolved work intact.
    if item.partition.lane == "new" or job:
        conn.execute(
            f"""DELETE FROM memory_summary_work WHERE {_PARTITION}
                AND state IN ('committed','invalidated') AND state='committed' AND work_key<>?""",
            (*item.partition.parameters, item.key),
        )


def _digest(data: object) -> str:
    material = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), default=datetime.isoformat
    )
    return sha256(material.encode()).hexdigest()


def refs_for(window: SummaryWindow) -> tuple[SourceRef, ...]:
    """Bind the exact authorized message projection, including attachment revisions."""
    return tuple(SourceRef(item.sequence, _digest(asdict(item))) for item in window.messages)


def _item(row: Row) -> WorkItem:
    return WorkItem(
        row["work_key"],
        Partition(row["family"], (row["route"], row["visibility"]), row["lane"]),
        row["purpose"],
        row["start_seq"],
        row["end_seq"],
        bool(row["quiet_tail"]),
        tuple(SourceRef(*pair) for pair in json.loads(row["refs"])),
        row["stage"],
        row["state"],
        row["revision"],
        row["attempts"],
        row["stage_attempts"],
        row["attempt_limit"],
        row["reviewed"],
        row["reason"],
        row["field"],
        row["pending_count"],
        row["accepted_count"],
        datetime.fromtimestamp(row["next_check"], UTC) if row["next_check"] is not None else None,
        datetime.fromtimestamp(row["created_at"], UTC),
        datetime.fromtimestamp(row["updated_at"], UTC),
        row["checkpoint"],
    )


def get_work(conn: Connection, key: str) -> WorkItem:
    """Read the authoritative revision after cancellation or at a stage boundary."""
    row = conn.execute("SELECT * FROM memory_summary_work WHERE work_key=?", (key,)).fetchone()
    if row is None:
        raise KeyError(key)
    return _item(row)


def _require(conn: Connection, key: str, revision: int) -> WorkItem:
    item = get_work(conn, key)
    if item.revision != revision or item.state not in ("pending", "paused"):
        raise StaleWorkError("Summary work changed")
    return item


def require_window(conn: Connection, work: WorkItem, window: SummaryWindow) -> None:
    """Never publish an obsolete revision or material from a different window."""
    item = _require(conn, work.key, work.revision)
    if (
        item.partition.scope != window.scope
        or item.start != window.start
        or item.refs != refs_for(window)
        or item.state != "pending"
        or item.stage not in ("validated", "deduplicated")
    ):
        raise StaleWorkError("Summary input changed before publication")


def unresolved_scopes(conn: Connection, family: Family = "inbox") -> tuple[SummaryScope, ...]:
    """Include a partition even when all its original messages were withdrawn."""
    return tuple(
        (row[0], row[1])
        for row in conn.execute(
            f"""SELECT DISTINCT route, visibility FROM memory_summary_work
                WHERE {_UNRESOLVED} AND family=? AND lane='new' AND purpose='summary'""",
            (family,),
        )
    )


def ready_work(conn: Connection, partition: Partition, now: datetime) -> WorkItem | None:
    """Choose the oldest due retry independently of the new scan position."""
    row = conn.execute(
        f"""SELECT * FROM memory_summary_work WHERE {_PARTITION} AND {_UNRESOLVED}
            AND state='pending' AND next_check<=? ORDER BY next_check, created_at LIMIT 1""",
        (*partition.parameters, now.timestamp()),
    ).fetchone()
    return _item(row) if row else None


def paused_work(
    conn: Connection, partition: Partition, *, after_start: int = -1
) -> Iterator[WorkItem]:
    """Allow source-only inspection of paused ranges without admitting another call."""
    for row in conn.execute(
        f"""SELECT * FROM memory_summary_work WHERE {_PARTITION} AND {_UNRESOLVED}
            AND state='paused' AND start_seq>? ORDER BY start_seq""",
        (*partition.parameters, after_start),
    ):
        yield _item(row)


def _create(
    conn: Connection,
    key: str,
    partition: Partition,
    start: int,
    end: int,
    refs: tuple[SourceRef, ...],
    now: datetime,
    quiet_tail: bool,
) -> WorkItem:
    stamp = now.timestamp()
    conn.execute(
        """INSERT INTO memory_summary_work (
            work_key,purpose,family,route,visibility,lane,start_seq,end_seq,refs,
            quiet_tail,stage,state,created_at,updated_at,next_check)
            VALUES (?,'summary',?,?,?,?,?,?,?,?,'pending','pending',?,?,?)""",
        (key, *partition.parameters, start, end, json.dumps(refs), quiet_tail, stamp, stamp, stamp),
    )
    return get_work(conn, key)


def reserve_window(
    conn: Connection,
    partition: Partition,
    expected_scan: int,
    refs: tuple[SourceRef, ...],
    now: datetime,
    *,
    quiet_tail: bool = False,
) -> WorkItem:
    """Freeze the next ordered eligible originals and advance only the scan position."""
    if (
        not refs
        or refs[0].sequence <= expected_scan
        or any(left.sequence >= right.sequence for left, right in pairwise(refs))
    ):
        raise ValueError("Expected ordered originals after the scan position")
    key = _digest(("summary", partition.parameters, expected_scan, refs))
    existing = conn.execute("SELECT * FROM memory_summary_work WHERE work_key=?", (key,)).fetchone()
    if existing:
        return _item(existing)
    current = progress(conn, partition)
    end = refs[-1].sequence
    if expected_scan != current.scan or (partition.lane == "historical" and end > current.cutover):
        raise StaleWorkError("Summary scan changed or crossed the cutover")
    item = _create(conn, key, partition, expected_scan, end, refs, now, quiet_tail)
    _save_progress(conn, partition, end, current.resolved)
    return item


def record_dispatch(conn: Connection, work: WorkItem, now: datetime, limit: int) -> WorkItem:
    """Charge the stage before dispatch. A crash cannot restore a spent attempt."""
    current = _require(conn, work.key, work.revision)
    cap = current.attempt_limit or limit
    if (
        current.state != "pending"
        or current.stage_attempts >= cap
        or (current.next_check is not None and now < current.next_check)
    ):
        raise StaleWorkError("Summary attempt unavailable")
    exhausted = current.stage_attempts + 1 >= cap
    conn.execute(
        """UPDATE memory_summary_work SET attempts=attempts+1, stage_attempts=stage_attempts+1,
           attempt_limit=?, state=?, reason='dispatched', field='', updated_at=?,
           next_check=?, revision=revision+1 WHERE work_key=?""",
        (
            cap,
            "paused" if exhausted else "pending",
            now.timestamp(),
            (now + _RETRY_INTERVAL).timestamp(),
            work.key,
        ),
    )
    return get_work(conn, work.key)


# A comparison owns its own counter. Returning to extraction must restore the
# original input's charges, even if the comparison just completed successfully.
_EXTRACTION_ATTEMPTS = "coalesce(checkpoint->>'$.extraction_attempts[0]',stage_attempts)"
_EXTRACTION_LIMIT = "coalesce(checkpoint->>'$.extraction_attempts[1]',attempt_limit)"
_EXHAUSTED = f"{_EXTRACTION_ATTEMPTS}>={_EXTRACTION_LIMIT}"
_RESET_CHECKPOINT = f"""UPDATE memory_summary_work
    SET checkpoint=NULL, stage='pending', revision=revision+1, reason=?,
        field='', updated_at=?,
        stage_attempts={_EXTRACTION_ATTEMPTS}, attempt_limit={_EXTRACTION_LIMIT},
        state=CASE WHEN {_EXHAUSTED} THEN 'paused' ELSE 'pending' END,
        next_check=CASE WHEN {_EXHAUSTED} THEN NULL ELSE ? END"""


def invalidate_checkpoint(conn: Connection, work: WorkItem, now: datetime, reason: str) -> WorkItem:
    """Discard incompatible material and retain the original attempt limit."""
    _require(conn, work.key, work.revision)
    conn.execute(
        _RESET_CHECKPOINT + " WHERE work_key=?",
        (reason, now.timestamp(), now.timestamp(), work.key),
    )
    return get_work(conn, work.key)


def discard_checkpoints(
    conn: Connection,
    allows: Callable[[SummaryScope], bool],
    now: datetime,
    reason: str,
    *,
    purpose: str | None = None,
) -> int:
    """Drop only transient bodies whose input permission has been lost."""
    scopes = conn.execute(
        "SELECT DISTINCT route,visibility FROM memory_summary_work WHERE checkpoint IS NOT NULL"
    )
    stamp = now.timestamp()
    denied = [
        (reason, stamp, stamp, r, v, purpose, purpose) for r, v in scopes if not allows((r, v))
    ]
    return conn.executemany(
        _RESET_CHECKPOINT
        + """ WHERE checkpoint IS NOT NULL AND route=? AND visibility=?
             AND (? IS NULL OR purpose=?)""",
        denied,
    ).rowcount


def discard_sources(
    conn: Connection,
    family: Family,
    ids: Iterable[int],
    now: datetime,
    reason: str,
    *,
    image_owner: str | None = None,
) -> int:
    """Forget unpublished material in the transaction that withdrew its originals.

    A standalone Inbox may live outside the memory database. Never create a store
    here or interpret numbers from one sequence space as IDs in the other.
    """
    sequences = list(ids)
    if family == "inbox":
        discard_forwards(conn, sequences)
        if image_owner:
            discard_image_sources(conn, image_owner, sequences)
    if not conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE name='memory_summary_work' AND type='table'"
    ).fetchone():
        return 0
    if not sequences:
        return 0
    stamp = now.timestamp()
    return conn.execute(
        _RESET_CHECKPOINT
        + """ WHERE checkpoint IS NOT NULL AND family=? AND (EXISTS (
                  SELECT 1 FROM json_each(memory_summary_work.refs) ref
                  WHERE ref.value->>0 IN (SELECT value FROM json_each(?5)))
               OR EXISTS (SELECT 1 FROM json_each(memory_summary_work.checkpoint,'$.earlier')
                  WHERE value IN (SELECT value FROM json_each(?5))))""",
        (reason, stamp, stamp, family, json.dumps(sequences)),
    ).rowcount


@dataclass(frozen=True)
class PreparedCheckpoint:
    """Normalized output bound to the work revision checked before the writer."""

    key: str
    revision: int
    content: str = data_field(repr=False)


def _input_revision(window: SummaryWindow, refs: tuple[SourceRef, ...]) -> str:
    return _digest(
        (
            "summary-v2",
            refs,
            [asdict(item) for item in window.earlier],
            window.targets,
            window.quiet_tail,
            window.previous_summaries,
            [asdict(fact) for fact in window.previous_facts],
        )
    )


def prepare_checkpoint(
    work: WorkItem, window: SummaryWindow, delta: SummaryDelta
) -> PreparedCheckpoint:
    """Keep verified claims and source offsets only. Never store a validation excerpt."""
    if (
        work.partition.scope != window.scope
        or work.start != window.start
        or work.refs != refs_for(window)
    ):
        raise StaleWorkError("Summary input changed before validation")
    validate_delta(delta, window)
    authored = {item.message_id: item.authored_text for item in (*window.earlier, *window.messages)}
    proposal = delta.model_dump()
    for fact in proposal["facts"]:
        for key in ("source", "context"):
            if ref := fact.get(key):
                excerpt = ref.pop("excerpt")
                start = authored[ref["message_id"]].index(excerpt)
                ref["offsets"] = (start, start + len(excerpt))
    payload = {
        "input": _input_revision(window, work.refs),
        "proposal": proposal,
        "earlier": [item.sequence for item in window.earlier],
        "pending": [asdict(p) for p in window.pending],
        "units": [asdict(unit) for unit in window.units],
        "protocol": window.protocol,
    }
    return PreparedCheckpoint(work.key, work.revision, json.dumps(payload, ensure_ascii=False))


def checkpoint_delta(
    conn: Connection, work: WorkItem, prepared: PreparedCheckpoint, now: datetime
) -> WorkItem:
    """Extraction and validation have no durable intermediate raw response."""
    if (prepared.key, prepared.revision) != (work.key, work.revision):
        raise StaleWorkError("Stale summary checkpoint")
    _require(conn, work.key, work.revision)
    conn.execute(
        """UPDATE memory_summary_work SET checkpoint=?, stage='validated', state='pending',
           reason='',field='', updated_at=?, next_check=?, revision=revision+1 WHERE work_key=?""",
        (prepared.content, now.timestamp(), now.timestamp(), work.key),
    )
    return get_work(conn, work.key)


def restore_checkpoint(
    work: WorkItem, window: SummaryWindow
) -> tuple[SummaryWindow, SummaryDelta] | None:
    """Reject a different prompt input and revalidate every source before publication."""
    if (
        work.checkpoint is None
        or window.scope != work.partition.scope
        or window.start != work.start
    ):
        return None
    payload = json.loads(work.checkpoint)
    if payload["input"] != _input_revision(window, refs_for(window)):
        return None
    window = replace(
        window,
        work=work,
        pending=tuple(
            PendingFact(**(p | {"disputed": tuple(p["disputed"])})) for p in payload["pending"]
        ),
        units=tuple(SummaryUnit(u["text"], tuple(u["supports"])) for u in payload["units"]),
        protocol=payload["protocol"],
    )
    authored = {item.message_id: item.authored_text for item in (*window.earlier, *window.messages)}
    proposal = payload["proposal"]
    for fact in proposal["facts"]:
        for key in ("source", "context"):
            if ref := fact.get(key):
                start, end = ref.pop("offsets")
                ref["excerpt"] = authored[ref["message_id"]][start:end]
    delta = SummaryDelta.model_validate(proposal)
    validate_delta(delta, window)
    return window, delta


def restore_delta(work: WorkItem, window: SummaryWindow) -> SummaryDelta | None:
    """Restore the compatible fact projection when no dependency metadata is needed."""
    result = restore_checkpoint(work, window)
    return result[1] if result else None


def replace_window(
    conn: Connection,
    work: WorkItem,
    window: SummaryWindow | None,
    now: datetime,
    reason: str,
) -> WorkItem | None:
    """Keep a gap while eligible originals remain, even if the last one vanished."""
    current = _require(conn, work.key, work.revision)
    partition = current.partition
    refs = refs_for(window) if window else ()
    end = current.end
    if window is not None:
        if (
            current.start != window.start
            or partition.scope != window.scope
            or not refs
            or refs[0].sequence <= current.start
        ):
            raise StaleWorkError("Changed summary range")
        if current.refs == refs:
            return invalidate_checkpoint(conn, current, now, reason)
        if refs[-1].sequence > end:
            position = progress(conn, partition)
            if not current.quiet_tail or position.scan != end or partition.lane != "new":
                raise StaleWorkError("Cannot extend this window")
            end = refs[-1].sequence
            _save_progress(conn, partition, end, position.resolved)
    conn.execute(
        f"""UPDATE memory_summary_work SET state='invalidated', checkpoint=NULL, reason=?,
           stage_attempts={_EXTRACTION_ATTEMPTS}, attempt_limit={_EXTRACTION_LIMIT},
           pending_count=0, updated_at=?, next_check=NULL, revision=revision+1 WHERE work_key=?""",
        (reason, now.timestamp(), current.key),
    )
    if window is None:
        _resolve_prefix(conn, partition)
        return None
    key = _digest(("summary", partition.parameters, current.start, refs))
    # A source can be edited back to a previously attempted revision.
    restored = conn.execute(
        """UPDATE memory_summary_work SET pending_count=1, stage='pending', reason='',
           state=CASE WHEN stage_attempts>=attempt_limit THEN 'paused' ELSE 'pending' END,
           end_seq=?, quiet_tail=?, updated_at=?, next_check=?, revision=revision+1
           WHERE work_key=? AND state='invalidated'""",
        (end, window.quiet_tail, now.timestamp(), now.timestamp(), key),
    )
    if restored.rowcount:
        return get_work(conn, key)
    return _create(conn, key, partition, current.start, end, refs, now, window.quiet_tail)


def settle_partial(
    conn: Connection, work: WorkItem, pending: tuple[PendingFact, ...], accepted: int, now: datetime
) -> None:
    """Retain the unresolved range and publish only a safe reason and field."""
    _require(conn, work.key, work.revision)
    first = next((p for p in pending if not p.repairable), pending[0])
    conn.execute(
        _RESET_CHECKPOINT + ", pending_count=?, accepted_count=accepted_count+? WHERE work_key=?",
        (
            first.reason,
            now.timestamp(),
            (now + _RETRY_INTERVAL).timestamp(),
            len(pending),
            accepted,
            work.key,
        ),
    )
    conn.execute(
        """UPDATE memory_summary_work SET field=?,
           state=CASE WHEN ? THEN state ELSE 'paused' END,
           next_check=CASE WHEN ? THEN next_check END WHERE work_key=?""",
        (first.field, first.repairable, first.repairable, work.key),
    )


def settle_work(
    conn: Connection, key: str, revision: int, outcome: WorkOutcome, now: datetime
) -> WorkReceipt:
    """Commit verified units once. Only a fully resolved range can join the prefix."""
    current = _require(conn, key, revision)
    release = not outcome.dispatched and current.reason == "dispatched"
    pending = bool(outcome.reason)
    paused = outcome.pause or (current.state == "paused" and not release)
    state = ("paused" if paused else "pending") if pending else "committed"
    deadline = now + _RETRY_INTERVAL if state == "pending" else None
    outstanding = outcome.pending_count if pending else 0
    conn.execute(
        """UPDATE memory_summary_work SET
           attempts=attempts-?, stage_attempts=stage_attempts-?, state=?, reason=?, field=?,
           pending_count=?, accepted_count=accepted_count+?, updated_at=?, next_check=?,
           stage=CASE WHEN ? THEN stage ELSE 'committed' END,
           checkpoint=CASE WHEN ? THEN checkpoint END,
           refs=CASE WHEN ? THEN refs ELSE '[]' END, revision=revision+1 WHERE work_key=?""",
        (
            release,
            release,
            state,
            outcome.reason,
            outcome.field,
            outstanding,
            len(outcome.committed_ids),
            now.timestamp(),
            deadline.timestamp() if deadline else None,
            pending,
            pending and not outcome.pause,
            pending,
            key,
        ),
    )
    if not pending and current.purpose == "summary":
        resolved = None
        if (
            current.partition.lane == "historical"
            and conn.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='memory_history_windows'"
            ).fetchone()
        ):
            prior = progress(conn, current.partition)
            resolved = complete_history_work(conn, key, now, prior.resolved, prior.scan)
            if resolved is not None:
                _save_progress(conn, current.partition, max(prior.scan, resolved), resolved)
                _sync_legacy(conn, current.partition)
        if resolved is None:
            _resolve_prefix(conn, current.partition)
        _compact(conn, current, len(outcome.committed_ids), job=resolved is not None)
    elif not pending and current.purpose == "person":
        conn.execute(
            """UPDATE memory_person_receipts SET completed_at=?,
               accepted_count=CASE WHEN rowid=(SELECT min(rowid) FROM memory_person_receipts
                 WHERE work_key=?) THEN ? END WHERE work_key=?""",
            (now.timestamp(), key, len(outcome.committed_ids) + current.accepted_count, key),
        )
        conn.execute(
            """DELETE FROM memory_summary_work WHERE family=? AND route=? AND visibility=?
               AND lane=? AND purpose='person' AND state='committed' AND work_key<>?""",
            (*current.partition.parameters, key),
        )
    return WorkReceipt(outcome.committed_ids, outstanding, deadline, revision + 1)


def resume_work(conn: Connection, work: WorkItem, now: datetime, *, reviewed: bool) -> WorkItem:
    """Grant one reviewed attempt and retain prior automatic and manual charges."""
    current = _require(conn, work.key, work.revision)
    if (
        not reviewed
        or current.state != "paused"
        or (current.reason == "dispatched" and current.next_check and now < current.next_check)
    ):
        raise StaleWorkError("This revision is not available for a reviewed attempt")
    conn.execute(
        """UPDATE memory_summary_work SET state='pending', reviewed=reviewed+1,
           attempt_limit=stage_attempts+1, reason='reviewed', field='',
           next_check=?, updated_at=?, revision=revision+1 WHERE work_key=?""",
        (now.timestamp(), now.timestamp(), work.key),
    )
    return get_work(conn, work.key)


@dataclass(frozen=True)
class WorkPage:
    """Scoped counts and the requested page from one consistent snapshot."""

    total: int
    rows: tuple[WorkItem, ...]
    pending_count: int
    oldest_eligible_at: datetime | None
    last_success_at: datetime | None
    completed_count: int
    accepted_count: int
    paused_count: int


def work_page(
    conn: Connection,
    *,
    offset: int,
    limit: int,
    state: str | None,
    allows: Callable[[SummaryScope], bool],
) -> WorkPage:
    """Filter authorization before both aggregation and pagination."""
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError("Invalid summary work page")
    scopes = conn.execute("SELECT DISTINCT route, visibility FROM memory_summary_work")
    visible = json.dumps([(r[0], r[1]) for r in scopes if allows((r[0], r[1]))])
    access = " WHERE (route,visibility) IN (SELECT value->>0, value->>1 FROM json_each(?))"
    query = "FROM memory_summary_work" + access
    progress_totals = conn.execute(
        "SELECT coalesce(sum(completed),0),coalesce(sum(accepted),0) FROM memory_summary_progress"
        + access,
        (visible,),
    ).fetchone()
    person_totals = conn.execute(
        "SELECT count(accepted_count),coalesce(sum(accepted_count),0) FROM memory_person_receipts"
        + access
        + " AND completed_at IS NOT NULL",
        (visible,),
    ).fetchone()
    counts = conn.execute(
        """SELECT count(*) FILTER (WHERE ? IS NULL OR state=?), coalesce(sum(pending_count),0),
           min(next_check) FILTER (WHERE state='pending'),
           max(updated_at) FILTER (WHERE state='committed'),
           count(*) FILTER (WHERE state='paused') """
        + query,
        (state, state, visible),
    ).fetchone()
    rows = conn.execute(
        "SELECT * "
        + query
        + " AND (? IS NULL OR state=?) ORDER BY updated_at DESC, work_key LIMIT ? OFFSET ?",
        (visible, state, state, limit, offset),
    )
    return WorkPage(
        counts[0],
        tuple(_item(row) for row in rows),
        counts[1],
        datetime.fromtimestamp(counts[2], UTC) if counts[2] is not None else None,
        datetime.fromtimestamp(counts[3], UTC) if counts[3] is not None else None,
        progress_totals[0] + person_totals[0],
        progress_totals[1] + person_totals[1],
        counts[4],
    )
