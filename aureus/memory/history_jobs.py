"""Preview immutable, paged, source-only historical ranges before optional processing."""

import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from sqlite3 import Connection, Row
from typing import Literal

from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_progress import finish_history_window
from aureus.memory.summary_protocol import SummaryScope, SummaryWindow
from aureus.memory.summary_work import (
    Partition,
    SourceRef,
    StaleWorkError,
    WorkItem,
    _create,
    _digest,
    _save_progress,
    get_work,
    invalidate_checkpoint,
    progress,
    refs_for,
)

MAX_HISTORY_WINDOWS = 64
type HistoryMode = Literal["priority", "selected", "all"]
type HistoryState = Literal["running", "paused", "cancelled", "completed"]
type HistoryAction = Literal["pause", "resume", "cancel"]


@dataclass(frozen=True)
class HistoryRequest:
    """Restrict selected work by independently resolved local-calendar boundaries."""

    mode: HistoryMode
    person_id: int | None = None
    scope: SummaryScope | None = None
    since: datetime | None = None
    before: datetime | None = None


@dataclass(frozen=True)
class HistoryWindow:
    """The selected subset cannot grow after preview."""

    partition: Partition
    start: int
    refs: tuple[SourceRef, ...]
    earlier: tuple[SourceRef, ...] = ()
    through: int | None = None

    @property
    def until(self) -> int:
        """Keep terminal physical gaps separate from the final selected sequence."""
        return self.refs[-1].sequence


@dataclass(frozen=True, kw_only=True)
class HistoryBatch(HistoryWindow):
    """A job and a possibly resumed work item associated with its exact range."""

    key: str
    revision: int
    position: int
    work: WorkItem | None
    mode: HistoryMode
    person_id: int | None


@dataclass(frozen=True)
class HistorySelection:
    """One bounded page from a stable source snapshot."""

    windows: tuple[HistoryWindow, ...]
    excluded: int
    input_chars: int = 0


@dataclass(frozen=True)
class HistoryBound:
    """Aggregate eligible counts within one authorized partition."""

    family: str
    scope: SummaryScope
    start: int
    end: int
    eligible: int


@dataclass(frozen=True)
class HistoryPreview:
    """An expiring reference. Preview never submits work or persists a candidate."""

    reference: str
    mode: HistoryMode
    eligible: int
    excluded: int
    windows: int
    bounds: tuple[HistoryBound, ...]
    total: int
    input_chars: int
    truncated: bool = False


@dataclass(frozen=True)
class HistoryJob:
    """Authorized job counters, with local revisions for all manual state changes."""

    key: str
    revision: int
    mode: HistoryMode
    state: HistoryState
    processed: int
    outstanding: int
    excluded: int
    windows: int
    created_at: datetime
    updated_at: datetime


type HistorySelector = Callable[
    [Connection, HistoryRequest, ScopeCheck, int], Iterable[HistorySelection]
]


def covered_until(conn: Connection, partition: Partition, sequence: int) -> int | None:
    """Completed windows and existing reservations cannot be counted a second time."""
    return conn.execute(
        """SELECT max(w.through_seq) FROM memory_history_windows w
        JOIN memory_history_jobs j USING(job_key)
        WHERE w.family=? AND w.route=? AND w.visibility=? AND w.start_seq<? AND w.through_seq>=?
          AND EXISTS(SELECT 1 FROM json_each(w.refs) WHERE value->>0=?)
          AND (w.state='committed' OR (w.state='pending' AND j.state IN ('running','paused')))
        """,
        (partition.family, *partition.scope, sequence, sequence, sequence),
    ).fetchone()[0]


def covered_sequences(conn: Connection, partition: Partition) -> Iterator[int]:
    """Stream sparse coverage once per scope, leaving unselected originals as real holes."""
    rows = conn.execute(
        """SELECT DISTINCT r.value->>0 AS seq FROM memory_history_windows w
        JOIN memory_history_jobs j USING(job_key) CROSS JOIN json_each(w.refs) r
        WHERE w.family=? AND w.route=? AND w.visibility=?
          AND (w.state='committed' OR (w.state='pending' AND j.state IN ('running','paused')))
        ORDER BY seq""",
        (partition.family, *partition.scope),
    )
    for row in rows:
        yield row[0]


def _refs(row: Row, field: str) -> tuple[SourceRef, ...]:
    return tuple(SourceRef(*item) for item in json.loads(row[field]))


def _batch(conn: Connection, row: Row) -> HistoryBatch:
    return HistoryBatch(
        Partition(row["family"], (row["route"], row["visibility"]), "historical"),
        row["start_seq"],
        _refs(row, "refs"),
        _refs(row, "earlier"),
        row["through_seq"],
        key=row["job_key"],
        revision=row["revision"],
        position=row["position"],
        mode=row["mode"],
        person_id=row["person_id"],
        work=get_work(conn, row["work_key"]) if row["work_key"] else None,
    )


def pending_history(
    conn: Connection, allows: ScopeCheck, now: datetime, after: Partition | None = None
) -> HistoryBatch | None:
    """Rotate scopes with the range index. Fetch only one authorized window payload."""
    if not conn.execute(
        "SELECT 1 FROM memory_history_jobs WHERE state='running' LIMIT 1"
    ).fetchone():
        return None
    marker = (after.family, *after.scope) if after else ("", "", "")
    for comparison in (">", "<=") if after else (">",):
        denied = None
        rows = conn.execute(
            f"""SELECT w.rowid,w.route,w.visibility
            FROM memory_history_windows AS w INDEXED BY ix_history_window_scope
            CROSS JOIN memory_history_jobs j ON j.job_key=w.job_key
            LEFT JOIN memory_summary_work a ON a.work_key=w.work_key
            WHERE (w.family,w.route,w.visibility){comparison}(?,?,?)
            AND j.state='running' AND w.state='pending'
            AND (w.work_key IS NULL OR (a.state='pending' AND a.next_check<=?))
            ORDER BY w.family,w.route,w.visibility,w.start_seq,w.end_seq""",
            (*marker, now.timestamp()),
        )
        for rowid, route, visibility in rows:
            scope = route, visibility
            if denied == scope:
                continue
            if not allows(scope):
                denied = scope
                continue
            row = conn.execute(
                """SELECT w.*,j.mode,j.person_id,j.revision
                FROM memory_history_windows w JOIN memory_history_jobs j USING(job_key)
                WHERE w.rowid=?""",
                (rowid,),
            ).fetchone()
            return _batch(conn, row)
    return None


def history_batch_current(conn: Connection, batch: HistoryBatch) -> bool:
    """Compare the confirmed selection, independent of checkpoint revisions."""
    row = conn.execute(
        """SELECT w.*,j.mode,j.person_id,j.revision FROM memory_history_windows w
        JOIN memory_history_jobs j USING(job_key)
        WHERE w.job_key=? AND j.revision=? AND j.state='running'
        AND w.position=? AND w.state='pending'""",
        (batch.key, batch.revision, batch.position),
    ).fetchone()
    return row is not None and replace(_batch(conn, row), work=None) == replace(batch, work=None)


def history_current(conn: Connection, work: WorkItem) -> bool:
    """Refuse stale replies, including replies arriving after pause and resume."""
    if work.partition.lane != "historical":
        return True
    return bool(
        conn.execute(
            """SELECT 1 FROM memory_history_windows w
        JOIN memory_history_jobs j USING(job_key)
        JOIN memory_summary_work a ON a.work_key=w.work_key
        WHERE w.work_key=? AND j.state='running' AND w.state='pending'
            AND a.state IN ('pending','paused') AND a.revision=?""",
            (work.key, work.revision),
        ).fetchone()
    )


def reserve_history(
    conn: Connection, batch: HistoryBatch, window: SummaryWindow, now: datetime
) -> WorkItem:
    """Bind this sparse interval without allowing it to advance earlier unconfirmed gaps."""
    p = batch.partition
    if (
        not history_batch_current(conn, batch)
        or p.lane != "historical"
        or window.scope != p.scope
        or window.start != batch.start
        or refs_for(window) != batch.refs
        or refs_for(replace(window, messages=window.earlier)) != batch.earlier
    ):
        raise StaleWorkError("Historical selection changed")
    key = _digest(("history", p.parameters, batch.refs))
    if batch.work:
        if batch.work.key != key or not history_current(conn, batch.work):
            raise StaleWorkError("Historical work changed")
        return batch.work
    bound = conn.execute(
        """SELECT 1 FROM memory_history_windows
        WHERE job_key=? AND position=? AND state='pending' AND work_key IS NULL""",
        (batch.key, batch.position),
    )
    if not bound.fetchone():
        raise StaleWorkError("Historical window already reserved")
    # A cancelled attempt still belongs to this exact set of originals.
    resumed = conn.execute(
        """UPDATE memory_summary_work SET start_seq=?,stage='pending',
        state=CASE WHEN stage_attempts>=attempt_limit THEN 'paused' ELSE 'pending' END,
        revision=revision+1,pending_count=1,updated_at=?,next_check=?,reason='reselected'
        WHERE work_key=? AND state='invalidated'""",
        (batch.start, now.timestamp(), now.timestamp(), key),
    )
    if resumed.rowcount:
        item = get_work(conn, key)
    else:
        item = _create(conn, key, p, batch.start, batch.until, batch.refs, now, False)
    state = progress(conn, p)
    _save_progress(conn, p, max(state.scan, batch.through or batch.until), state.resolved)
    conn.execute(
        """UPDATE memory_history_windows SET work_key=?
        WHERE job_key=? AND position=?""",
        (key, batch.key, batch.position),
    )
    return item


def invalidate_history(conn: Connection, batch: HistoryBatch, now: datetime) -> None:
    """A changed original needs a new preview. No replacement may join this job."""
    if not history_batch_current(conn, batch):
        return
    if batch.work:
        if not history_current(conn, batch.work):
            return
        invalidate_checkpoint(conn, batch.work, now, "source_changed")
        conn.execute(
            """UPDATE memory_summary_work SET state='invalidated',pending_count=0,
            next_check=NULL WHERE work_key=?""",
            (batch.work.key,),
        )
    finish_history_window(conn, batch.key, batch.position, now, committed=False)
