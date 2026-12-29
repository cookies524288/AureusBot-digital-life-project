"""Observe borrowed readers and coalesced activity in the synthetic benchmark only."""

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from threading import Lock

from aureus.common.sqlite import ReadOnlyConnectionPool
from aureus.web import SessionStore


class ReaderPool(ReadOnlyConnectionPool):
    """Count successful leases, leaving the actual pool and ownership unchanged."""

    _leases = 0
    _counter_lock = Lock()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Count borrows after acquisition, outside SQLite and pool locks."""
        with super().connection() as reader:
            with self._counter_lock:
                self._leases += 1
            yield reader

    def take_count(self) -> int:
        """Reset the count at warm-up and window boundaries."""
        with self._counter_lock:
            count, self._leases = self._leases, 0
        return count


@dataclass
class _Activity:
    pending: dict[tuple[int, datetime], float] = field(default_factory=dict)
    peak_pending: int = 0
    peak_age_ms: float | None = None
    triggered: int = 0
    coalesced: int = 0
    responses: int = 0
    max_response_ms: float | None = None
    persisted: int = 0
    failed: int = 0
    max_persistence_ms: float | None = None

    def observe_pending(self) -> float | None:
        if not self.pending:
            return None
        self.peak_pending = max(self.peak_pending, len(self.pending))
        age = (time.perf_counter() - min(self.pending.values())) * 1000
        self.peak_age_ms = max(self.peak_age_ms or 0, age)
        return age


class ObservedSessions(SessionStore):
    """Correlate an activity trigger with HTTP return and worker completion separately."""

    _trigger = ContextVar[float | None]("bench_session_started", default=None)
    _activity: _Activity

    def open(self) -> None:
        """Initialize counters before the session worker starts."""
        self._activity = _Activity()
        super().open()

    def _enqueue_touch(self, session_id: int, moment: datetime) -> None:
        started = time.perf_counter()
        self._trigger.set(started)
        with self._flush_condition:
            activity = self._activity
            previous = self._pending_touches.get(session_id)
            if previous is not None:
                activity.pending.pop((session_id, previous))
                activity.coalesced += 1
            activity.triggered += 1
            activity.pending[session_id, moment] = started
            activity.observe_pending()
            super()._enqueue_touch(session_id, moment)

    def request_finished(self, finished: float) -> None:
        """Record return only for the HTTP request that actually triggered a flush."""
        started = self._trigger.get()
        if started is None:
            return
        self._trigger.set(None)
        with self._flush_condition:
            activity = self._activity
            activity.responses += 1
            activity.max_response_ms = max(
                activity.max_response_ms or 0, (finished - started) * 1000
            )

    def _write_last_active(self, session_id: int, moment: datetime) -> None:
        complete = False
        try:
            super()._write_last_active(session_id, moment)
            complete = True
        finally:
            with self._flush_condition:
                activity = self._activity
                activity.observe_pending()
                started = activity.pending.pop((session_id, moment))
                activity.persisted += complete
                activity.failed += not complete
                activity.max_persistence_ms = max(
                    activity.max_persistence_ms or 0, (time.perf_counter() - started) * 1000
                )

    def activity_report(self) -> dict[str, int | float | None]:
        """Rotate completed observations only. Never include tokens or identifiers."""
        with self._flush_condition:
            item = self._activity
            age = item.observe_pending()
            self._activity = _Activity(pending=item.pending)
            return {
                "triggered": item.triggered,
                "coalesced": item.coalesced,
                "responses": item.responses,
                "max_response_ms": item.max_response_ms,
                "persisted": item.persisted,
                "failed": item.failed,
                "max_persistence_ms": item.max_persistence_ms,
                "pending": len(item.pending),
                "oldest_pending_ms": age,
                "peak_pending": item.peak_pending,
                "peak_age_ms": item.peak_age_ms,
            }
