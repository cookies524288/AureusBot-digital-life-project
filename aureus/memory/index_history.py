"""Expose source previews and confirmed historical jobs through the existing writer."""

import asyncio
from collections.abc import Callable
from functools import cached_property
from sqlite3 import Connection
from uuid import uuid4

from aureus.common.write_queue import WritePriority
from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_control import (
    abandon,
    activate,
    begin_job,
    control,
    jobs,
    read_job,
    recover_interrupted,
    stage_page,
)
from aureus.memory.history_jobs import (
    HistoryAction,
    HistoryBatch,
    HistoryBound,
    HistoryJob,
    HistoryPreview,
    HistoryRequest,
    HistorySelection,
    HistorySelector,
    pending_history,
)
from aureus.memory.history_plans import ReviewedPlan, ReviewReferences, review
from aureus.memory.index_summary import MemorySummaryIndex
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_work import Partition, StaleWorkError


class MemoryHistoryIndex(MemorySummaryIndex):
    """A read-only review is valid for a single confirmed start on this live instance."""

    _history_after: Partition | None = None
    history_selector: HistorySelector | None = None
    history_scopes: Callable[[Connection, ScopeCheck], tuple[SummaryScope, ...]] | None = None
    eligible_count: Callable[[Connection, ScopeCheck], int] | None = None

    @cached_property
    def _history_reviews(self) -> ReviewReferences:
        return ReviewReferences()

    def recover_interrupted_history(self) -> None:
        """Core calls this once, before enabling background dispatch on this home."""
        with self.read_connection() as conn:
            if not conn.execute("""SELECT 1 FROM memory_history_jobs
                WHERE state IN ('preparing','running') LIMIT 1""").fetchone():
                return
        self.run_queued_write(
            "memory.recover_history", lambda conn: recover_interrupted(conn, self._clock.now())
        )

    def _review(
        self,
        request: HistoryRequest,
        allows: ScopeCheck,
        *,
        offset: int = 0,
        limit: int = 20,
        stage: Callable[[HistorySelection, int], None] | None = None,
    ) -> ReviewedPlan:
        if not self.history_selector:
            raise StaleWorkError("Historical source not connected")
        with self.read_connection() as conn:
            conn.execute("BEGIN")
            return review(
                conn,
                self.history_selector,
                request,
                allows,
                self._clock.now(),
                min(self._config.consolidation_batch, self._config.conversation_batch),
                offset=offset,
                limit=limit,
                stage=stage,
            )

    def preview_history(self, request: HistoryRequest, allows: ScopeCheck) -> HistoryPreview:
        """Create no SQLite rows, reservations or durable preview payloads."""
        plan = self._review(request, allows)
        self._history_reviews.remember(plan)
        return plan.preview

    def _reviewed(self, reference: str) -> ReviewedPlan:
        return self._history_reviews.read(
            reference,
            self._clock.now(),
            min(self._config.consolidation_batch, self._config.conversation_batch),
        )

    def history_bounds(
        self, reference: str, allows: ScopeCheck, offset: int, limit: int
    ) -> tuple[HistoryBound, ...]:
        """Recompute only against identical scope and coverage versions."""
        plan = self._reviewed(reference)
        current = self._review(plan.request, allows, offset=offset, limit=limit)
        if current.digest != plan.digest:
            raise StaleWorkError("History bounds changed")
        return current.preview.bounds

    def history_jobs(self, allows: ScopeCheck, limit: int = 20) -> tuple[HistoryJob, ...]:
        """Show all controllable jobs and the latest authorized terminal results."""
        with self.read_connection() as conn:
            conn.execute("BEGIN")
            return tuple(jobs(conn, allows, limit))

    def _history_write[T](self, write: Callable[[Connection], T]) -> T:
        return self.run_queued_write("memory.history_control", write, priority=WritePriority.USER)

    def _start(self, reference: str, confirmed_count: int, allows: ScopeCheck) -> HistoryJob:
        plan = self._reviewed(reference)
        if not confirmed_count or confirmed_count != plan.preview.eligible:
            raise StaleWorkError("Expected exact nonzero confirmation")
        if self._review(plan.request, allows).digest != plan.digest:
            raise StaleWorkError("History selection changed")
        key = uuid4().hex
        self._history_write(lambda conn: begin_job(conn, key, plan, self._clock.now()))

        def stage(page: HistorySelection, offset: int) -> None:
            self._history_write(lambda conn: stage_page(conn, key, page, offset))

        try:
            current = self._review(plan.request, allows, stage=stage)
            # A source can be withdrawn between writes of two staged pages.
            # Read the current committed coverage after the final page, before admission.
            if (
                current.digest != plan.digest
                or self._review(plan.request, allows).digest != plan.digest
                or self._reviewed(reference) != plan
            ):
                raise StaleWorkError("History selection changed")
            job = self._history_write(lambda conn: activate(conn, key, allows, self._clock.now()))
        except BaseException:
            self._history_write(lambda conn: abandon(conn, key))
            raise
        self._history_reviews.consume(reference)
        return job

    def _confirm(self, reference: str, confirmed_count: int, allows: ScopeCheck) -> HistoryJob:
        with self._history_reviews.confirmations:
            with self.read_connection() as conn:
                conn.execute("BEGIN")
                row = conn.execute(
                    """SELECT job_key,eligible FROM memory_history_jobs
                    WHERE reference=? AND state<>'preparing'""",
                    (reference,),
                ).fetchone()
                if row:
                    job = read_job(conn, row[0], allows, full=True)
                    if row[1] != confirmed_count:
                        raise StaleWorkError("Historical confirmation count changed")
                    return job
            return self._start(reference, confirmed_count, allows)

    async def start_history(
        self, reference: str, confirmed_count: int, allows: ScopeCheck
    ) -> HistoryJob:
        """Revalidate and stage bounded pages before a single activation."""
        return await asyncio.to_thread(self._confirm, reference, confirmed_count, allows)

    async def control_history(
        self, key: str, revision: int, action: HistoryAction, allows: ScopeCheck
    ) -> HistoryJob:
        """Pause, explicitly resume, or permanently cancel this confirmed selection."""
        return await asyncio.to_thread(
            self._history_write,
            lambda conn: control(conn, key, revision, action, allows, self._clock.now()),
        )

    async def ready_history(self, allows: ScopeCheck) -> HistoryBatch | None:
        """Load at most one confirmed range, without any write on an idle poll."""

        def read() -> HistoryBatch | None:
            with self.read_connection() as conn:
                conn.execute("BEGIN")
                return pending_history(conn, allows, self._clock.now(), self._history_after)

        batch = await asyncio.to_thread(read)
        if batch:
            self._history_after = batch.partition
        return batch
