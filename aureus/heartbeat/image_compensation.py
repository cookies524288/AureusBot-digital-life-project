"""Review a late description with one preemptible V2 batch (D525).

Adapted from MaiBot 1.4.8, services/memory_flow_service.py,
ImageMemoryWritebackService._process_description_compensations (GPL-3.0)
and A_Memorix 2.0.0, core/utils/summary_importer.py, _image_evidence_catalog
and _link_summary_image_evidence (AGPL-3.0). Restrict reanalysis to the
authored original and the leased description generations. See THIRD_PARTY.md.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.common import Clock, MemoryConfig
from aureus.heartbeat.fact_deduplication import comparison_request
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.inbox_notes import OBSERVED_CAPTIONS
from aureus.heartbeat.memory_summary_source import PlatformSummarySource, platform_material
from aureus.heartbeat.summary_jobs import SummaryJobs, check_idle, validate_proposal
from aureus.memory import SummaryDelta, SummaryScope, SummaryWindow, image_history
from aureus.memory.fact_candidates import CandidateBatch, current_candidates, read_candidates
from aureus.memory.fact_comparisons import ComparisonProgress
from aureus.memory.fact_deduplication import plan_facts
from aureus.memory.image_compensation import needs_proposal
from aureus.memory.image_occurrences import get_occurrence
from aureus.memory.image_work import (
    Claim,
    Outcome,
    WorkRef,
    caption_generation,
    charge,
    claim,
    current,
    peek,
    renew,
    settle,
)
from aureus.memory.summary_protocol import designated_image_paths, source_revision
from aureus.memory.summary_store import publish_summary
from aureus.memory.summary_work import WorkOutcome
from aureus.organs import ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError

if TYPE_CHECKING:
    from .image_history import ImageHistory

type Call = Callable[[OrganRequest], Awaitable[OrganResponse]]
type Publish = Callable[[Callable[[Connection], int | None], bool], Awaitable[int | None]]
_RETRY = timedelta(minutes=1)
# The ordinary idle slot tests budget, route and foreground availability before admission.
_CLEARED = ("budget", "no_route", "cancelled", "provider_error", "format")


class _StoppedError(Exception):
    def __init__(self, outcome: Outcome) -> None:
        self.outcome = outcome
        super().__init__(outcome.reason)


def enabled(config: MemoryConfig) -> bool:
    """Live paid review requires both independent switches and the usual V2 producer."""
    return (
        config.enabled
        and config.image_write_enabled
        and config.image_local_compensation_enabled
        and config.image_paid_compensation_enabled
        and config.consolidation_enabled
        and config.consolidation_extract_enabled
    )


@dataclass
class ImageCompensation:
    """Keep only the selected work identifiers between readiness and admission."""

    first: WorkRef
    source: PlatformSummarySource
    images: ImageMemorySource
    clock: Clock
    jobs: SummaryJobs
    settings: Callable[[], MemoryConfig]
    claims: tuple[Claim, ...] = ()
    comparisons: list[CandidateBatch] = field(default_factory=list)
    dispatches: int = 0
    history: "ImageHistory | None" = None

    @property
    def scope(self) -> SummaryScope:
        """Return the scope bound to every sibling in this window."""
        return self.first.witness.location.owner_key, self.first.witness.visibility

    @staticmethod
    def ready(
        source: PlatformSummarySource, clock: Clock, history: "ImageHistory | None" = None
    ) -> WorkRef | None:
        """Probe without reserving a lease while a foreground arrival can still win."""
        with source.index.read_connection() as conn:
            items = peek(conn, clock.now(), stage="compensate", cleared=_CLEARED)
            if items:
                return items[0]
            return image_history.summary_item(conn, clock.now()) if history else None

    def _claim(self, conn: Connection) -> tuple[Claim, ...]:
        now = self.clock.now()
        key = self.first.job_key
        items = peek(conn, now, stage="compensate", cleared=_CLEARED, job_key=key)
        if not items or items[0] != self.first:
            return ()
        claims = claim(conn, now, stage="compensate", cleared=_CLEARED, job_key=key)
        if key and not claims:
            image_history.synchronize(conn, key, now)
        return claims

    def _settle(self, conn: Connection, outcome: Outcome) -> Outcome:
        now = self.clock.now()
        result = settle(conn, self.claims, outcome, now)
        if key := self.first.job_key:
            image_history.synchronize(conn, key, now)
        return result

    def _snapshot(self, conn: Connection) -> SummaryWindow | None:
        witnesses = tuple(item.witness for item in self.claims)
        index = self.source.index
        if (
            not enabled(self.settings())
            or (
                self.first.job_key
                and (
                    not self.history
                    or not image_history.authorized(
                        conn, self.first.job_key, self.history.review.generation
                    )
                )
            )
            or not current(conn, self.claims, self.clock.now())
            or index.summary_evidence is None
            or not self.source.allows_scope(self.scope)
            or self.images.current_many(witnesses, "learning", connection=conn)
            != frozenset(witnesses)
        ):
            return None
        witness = witnesses[0]
        identifier = int(witness.location.row_id)
        row = self.images.store.get_messages_by_ids(
            [identifier], connection=conn, include_catalog_notes=True
        ).get(identifier)
        if not row:
            return None
        original = platform_material(row)
        if not original.can_be_evidence or source_revision(original) != witness.source_revision:
            return None
        paths = set()
        for item in self.claims:
            path = item.witness.location.path
            if path not in original.images or not needs_proposal(
                conn, item.witness, historical=item.job_key is not None
            ):
                return None
            note = row.attachment_notes[int(path)]
            if (
                not note
                or note.source not in OBSERVED_CAPTIONS
                or caption_generation(note.value, note.source) != item.generation
            ):
                return None
            paths.add(path)
        context = tuple(part for part in original.image_context if part[0] in paths)
        _, summaries, facts = index.summary_reference(self.scope, connection=conn)
        return SummaryWindow(
            self.scope,
            identifier - 1,
            (replace(original, image_context=context),),
            summaries,
            facts,
        )

    def _load(self) -> SummaryWindow | None:
        with self.source.index.read_connection() as conn:
            conn.execute("BEGIN")
            return self._snapshot(conn)

    def _current(self, conn: Connection, initial: SummaryWindow) -> bool:
        return self._snapshot(conn) == initial and all(
            current_candidates(conn, self.source.index, initial, batch)
            for batch in self.comparisons
        )

    async def _send(
        self,
        request: OrganRequest,
        initial: SummaryWindow,
        call: Call,
        available: Callable[[], bool],
    ) -> OrganResponse:
        def debit(conn: Connection) -> Outcome | None:
            if not self._current(conn, initial):
                return Outcome("stale", "source_changed")
            if not available():
                return Outcome("deferred", "cancelled")
            now = self.clock.now()
            if not renew(conn, self.claims, now):
                return Outcome("stale", "lease_changed")
            debit_item = image_history.charge if self.first.job_key else charge
            if not debit_item(
                conn, self.claims, now, limit=self.settings().consolidation_attempt_limit
            ):
                return Outcome("failed", "attempt_limit")
            return None

        async def admit() -> None:
            check_idle(available)
            if rejection := await self.jobs.update(debit):
                raise _StoppedError(rejection)
            self.dispatches += 1
            check_idle(available)

        check_idle(available)
        before = self.dispatches
        response = await call(replace(request, admit_dispatch=admit))
        check_idle(available)
        if before == self.dispatches:
            raise _StoppedError(Outcome("failed", "unverified_dispatch"))
        if response.tool_calls:
            raise _StoppedError(Outcome("failed", "unexpected_tools"))
        return response

    async def _review(
        self,
        initial: SummaryWindow,
        window: SummaryWindow,
        delta: SummaryDelta,
        call: Call,
        preference: ModelPreference,
        available: Callable[[], bool],
    ) -> SummaryWindow:
        progress = ComparisonProgress()
        while self.settings().semantic_deduplication_enabled and len(progress.decisions) < len(
            delta.facts
        ):
            check_idle(available)
            batch = await asyncio.to_thread(
                read_candidates, self.source.index, window, delta, progress, None, self.clock.now()
            )
            self.comparisons.append(batch)
            request = comparison_request(batch, preference, None)
            response = await self._send(request, initial, call, available) if request else None
            try:
                votes = await asyncio.to_thread(
                    plan_facts, batch.comparisons, response.suggestion if response else None
                )
            except ValueError as error:
                raise _StoppedError(Outcome("deferred", "format")) from error
            progress = ComparisonProgress(progress.decisions + votes)
        return replace(window, decisions=progress.decisions)

    async def _stop(self, result: Outcome) -> str:
        now = self.clock.now()
        if result.state == "deferred":
            result = replace(result, due_at=now + _RETRY)
        receipt = await self.jobs.update(lambda conn: self._settle(conn, result))
        return receipt.reason

    async def run(
        self,
        call: Call,
        preference: ModelPreference,
        request_for: Callable[[SummaryWindow], OrganRequest],
        publish: Publish,
        daytime: bool,
        available: Callable[[], bool],
    ) -> int | str:
        """Only the writer can settle publication, including after caller cancellation."""
        self.claims = await self.jobs.update(self._claim)
        if not self.claims:
            return "source_changed"
        try:
            initial = await asyncio.to_thread(self._load)
            if initial is None:
                raise _StoppedError(Outcome("stale", "source_changed"))
            original = initial.messages[0]
            references = designated_image_paths(original)
            if not references.intersection(path for path, _, _ in original.image_context):
                raise _StoppedError(Outcome("stale", "no_image_reference"))
            # Keep every original position for ordinal checks. Only leased entries have notes.
            request = await asyncio.to_thread(request_for, initial)
            response = await self._send(request, initial, call, available)
            proposal = await asyncio.to_thread(
                validate_proposal, response, initial, require_image=True
            )
            if isinstance(proposal, WorkOutcome):
                state = "failed" if proposal.pause else "deferred"
                raise _StoppedError(Outcome(state, proposal.reason))
            window, delta = proposal
            if window.pending and not delta.facts:
                raise _StoppedError(Outcome("failed", "evidence"))
            window = await self._review(
                initial,
                window,
                delta,
                call,
                preference,
                available,
            )
            check_idle(available)
        except asyncio.CancelledError:
            if not self.jobs.writing:
                await self._stop(Outcome("deferred", "cancelled"))
            raise
        except _StoppedError as error:
            return await self._stop(error.outcome)
        except CallRejectedError:
            return await self._stop(Outcome("deferred", "budget"))
        except (OrganCallError, PermissionError, TimeoutError):
            reason = "provider_error" if self.dispatches else "no_route"
            return await self._stop(Outcome("deferred", reason))

        def commit(conn: Connection) -> int | None:
            index = self.source.index
            config = self.settings()
            if not self._current(conn, initial) or not index.summary_evidence:
                self._settle(conn, Outcome("stale", "source_changed"))
                return None
            now = self.clock.now()
            if not available():
                self._settle(conn, Outcome("deferred", "cancelled", now + _RETRY))
                return None
            result = publish_summary(
                conn,
                window if config.semantic_deduplication_enabled else replace(window, decisions=()),
                delta,
                now,
                index.summary_evidence,
                audit_corrections=config.auto_correction_enabled,
                person_for_claim=index.summary_person_for_claim,
                allows=index.summary_scope_allowed,
                image_learning=None if self.first.job_key else index.image_learning,
            )
            if result is None:
                self._settle(conn, Outcome("failed", "commit_rejected"))
                return None
            settled_window, ids = result
            outcome = Outcome("failed", "evidence") if settled_window.pending else Outcome("done")
            if self.first.job_key and self.history and not settled_window.pending:
                from .image_history_execution import relate

                for item in self.claims:
                    if item.occurrence_id and (ref := get_occurrence(conn, item.occurrence_id)):
                        relate(self.history, conn, ref, item.witness)
            if self._settle(conn, outcome).state != outcome.state:
                raise ValueError("图片工作提交前已过期")
            return None if settled_window.pending else len(ids)

        count = await publish(commit, daytime)
        return "commit_rejected" if count is None else count
