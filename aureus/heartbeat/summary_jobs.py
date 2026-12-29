"""Admit one checked summary window and retain its progress through cancellation.

Adapted from A_Memorix 2.0.0, core/utils/summary_importer.py,
_import_from_stream_scoped (AGPL-3.0). Use the Aureus writer and typed checkpoints.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from dataclasses import replace
from sqlite3 import Connection

from pydantic import ValidationError

from aureus.common import Clock
from aureus.common.write_queue import WritePriority
from aureus.heartbeat.memory_summary_source import PlatformSummarySource, partition_for
from aureus.memory import SummaryDelta, SummaryWindow
from aureus.memory.history_jobs import history_current, reserve_history
from aureus.memory.person_work import reserve_receipts
from aureus.memory.summary_candidates import PROTOCOL, validate_candidates
from aureus.memory.summary_protocol import SummaryEvidenceError
from aureus.memory.summary_work import (
    WorkItem,
    WorkOutcome,
    checkpoint_delta,
    invalidate_checkpoint,
    prepare_checkpoint,
    record_dispatch,
    refs_for,
    replace_window,
    reserve_window,
    restore_checkpoint,
    settle_work,
)
from aureus.organs import OrganCallCancelled, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineDatabase, TimelineRecord
from aureus.timeline.database import PrivateEvent

logger = logging.getLogger(__name__)


def check_idle(available: Callable[[], bool]) -> None:
    """Yield to pending replies, including when a provider ignored cancellation."""
    task = asyncio.current_task()
    if not available() or (task is not None and task.cancelling()):
        raise asyncio.CancelledError


def validate_proposal(
    response: OrganResponse, window: SummaryWindow, *, require_image: bool = False
) -> tuple[SummaryWindow, SummaryDelta] | WorkOutcome:
    """Expose only schema-defined paths. Unknown JSON keys may contain personal text."""
    if response.tool_calls:
        return WorkOutcome(reason="unexpected_tools", field="tools")
    try:
        return validate_candidates(response.suggestion, window, require_image=require_image)
    except SummaryEvidenceError:
        return WorkOutcome(reason="evidence", field="facts", pause=True)
    except ValidationError as error:
        location = error.errors(include_input=False, include_context=False)[0]["loc"]
        field = str(location[0]) if location else ""
        return WorkOutcome(
            reason="format", field=field if field in SummaryDelta.model_fields else "$"
        )
    except ValueError:
        return WorkOutcome(reason="format", field="$")


class SummaryJobs:
    """Keep a single writer receipt outstanding even if the thought slot is released."""

    def __init__(self, timeline: TimelineDatabase, clock: Clock) -> None:
        self._timeline = timeline
        self._clock = clock
        self.writing = False

    def submit[T](
        self,
        change: Callable[[Connection], tuple[T, list[PrivateEvent]]],
        *,
        remember: Callable[[list[TimelineRecord]], None] | None = None,
    ) -> Future[tuple[T, list[TimelineRecord]]]:
        """Track the writer through cancellation and restore committed cooldowns."""

        def settled(receipt: Future[tuple[T, list[TimelineRecord]]]) -> None:
            try:
                if not receipt.cancelled() and receipt.exception() is None and remember:
                    remember(receipt.result()[1])
            finally:
                self.writing = False

        receipt = self._timeline.submit_audited_change(change, priority=WritePriority.BACKGROUND)
        self.writing = True
        receipt.add_done_callback(settled)
        return receipt

    async def update[T](self, change: Callable[[Connection], T]) -> T:
        """Submit a checkpoint without creating a daytime success marker."""
        receipt = self.submit(lambda conn: (change(conn), []))
        result, _ = await asyncio.wrap_future(receipt)
        return result

    async def reject(self, work: WorkItem, outcome: WorkOutcome) -> str:
        """Retain the affected stage for a bounded retry or explicit review."""

        def settle(conn: Connection) -> None:
            if history_current(conn, work):
                settle_work(conn, work.key, work.revision, outcome, self._clock.now())

        await self.update(settle)
        logger.warning(
            "长期记忆总结未成功；保留未完成范围 start=%d reason=%s", work.start, outcome.reason
        )
        return outcome.reason

    async def _admit(
        self, source: PlatformSummarySource, window: SummaryWindow, limit: int
    ) -> WorkItem | None:
        refs = await asyncio.to_thread(refs_for, window)

        def change(conn: Connection) -> tuple[WorkItem | None, list[PrivateEvent]]:
            if not source.current_input(conn, window):
                return None, []
            now = self._clock.now()
            work = window.work
            if window.receipts is not None:
                work = reserve_receipts(conn, window.receipts, window, now)
            elif window.history is not None:
                work = reserve_history(conn, window.history, window, now)
            elif work is None:
                partition = partition_for(window.scope)
                source.account_history(conn, partition)
                work = reserve_window(
                    conn, partition, window.start, refs, now, quiet_tail=window.quiet_tail
                )
            elif work.refs != refs or work.quiet_tail != window.quiet_tail:
                work = replace_window(conn, work, window if refs else None, now, "source_changed")
            if work is None or work.state == "paused":
                return None, []
            if work.stage in ("validated", "deduplicated"):
                work = invalidate_checkpoint(conn, work, now, "source_changed")
                if work.state == "paused":
                    return None, []
            dispatched = record_dispatch(conn, work, now, limit)
            source.index.active_summary_work = dispatched.key
            return dispatched, []

        return await self.admit(change)

    async def admit(
        self, change: Callable[[Connection], tuple[WorkItem | None, list[PrivateEvent]]]
    ) -> WorkItem | None:
        """Share admission and cancellation of a provisional dispatch across stages."""
        receipt = self.submit(change)
        try:
            work, _ = await asyncio.wrap_future(receipt)
        except asyncio.CancelledError:
            # A started transaction may already have charged the provisional attempt.
            if not receipt.cancel():
                work, _ = await asyncio.wrap_future(receipt)
                if work is not None:
                    await self.reject(work, WorkOutcome(reason="cancelled", dispatched=False))
            raise
        return work

    async def extract(
        self,
        source: PlatformSummarySource,
        window: SummaryWindow,
        request: OrganRequest,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        limit: int,
        available: Callable[[], bool],
    ) -> tuple[SummaryWindow, SummaryDelta] | str:
        """Resume a compatible checkpoint or admit one attempt under the idle slot."""
        work = window.work
        if work is not None and work.stage in ("validated", "deduplicated"):
            restored = await asyncio.to_thread(restore_checkpoint, work, window)
            if restored is not None and restored[0].protocol == PROTOCOL:
                return restored
        check_idle(available)
        try:
            work = await self._admit(source, window, limit)
            if work is None:
                return "source_changed"
            return await self._extract_admitted(
                source, replace(window, work=work), work, request, call, available
            )
        finally:
            source.index.active_summary_work = None

    async def _extract_admitted(
        self,
        source: PlatformSummarySource,
        window: SummaryWindow,
        work: WorkItem,
        request: OrganRequest,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        available: Callable[[], bool],
    ) -> tuple[SummaryWindow, SummaryDelta] | str:
        if not source.allows_scope(window.scope):
            return await self.reject(work, WorkOutcome(reason="source_changed", dispatched=False))
        sent = False
        try:
            check_idle(available)
            response = await call(request)
            sent = True
            check_idle(available)
            result = await asyncio.to_thread(validate_proposal, response, window)
            prepared = (
                await asyncio.to_thread(prepare_checkpoint, work, *result)
                if isinstance(result, tuple)
                else None
            )
            check_idle(available)
        except asyncio.CancelledError as error:
            sent = sent or (isinstance(error, OrganCallCancelled) and bool(error.attempts))
            await self.reject(work, WorkOutcome(reason="cancelled", dispatched=sent))
            raise
        except (
            CallRejectedError,
            OrganCallError,
            PermissionError,
            ValueError,
            TimeoutError,
        ) as error:
            if sent:
                raise
            sent = (
                isinstance(error, TimeoutError)
                or (isinstance(error, CallRejectedError) and error.sent)
                or (isinstance(error, OrganCallError) and bool(error.attempts))
            )
            return await self.reject(
                work, WorkOutcome(reason=type(error).__name__, dispatched=sent)
            )

        # After submission the receipt alone owns the transition. Never issue a
        # second settlement if a queued write raises or outlives this coroutine.
        if isinstance(result, WorkOutcome):
            return await self.reject(work, result)
        window, delta = result
        assert prepared is not None

        def checkpoint(conn: Connection) -> WorkItem | None:
            if not history_current(conn, work):
                return None
            now = self._clock.now()
            if not source.current_input(conn, window):
                invalidate_checkpoint(conn, work, now, "source_changed")
                return None
            return checkpoint_delta(conn, work, prepared, now)

        validated = await self.update(checkpoint)
        if validated is None:
            return "source_changed"
        return replace(window, work=validated), delta
