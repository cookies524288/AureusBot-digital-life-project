"""Per-request evidence after the D454 budget, before D443 adoption."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, tzinfo
from functools import partial

from aureus.common import MemoryConfig
from aureus.common.prompt_text import join_prompt
from aureus.heartbeat.conversation_deps import OrganCall
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_recall_status import RecallStatus
from aureus.heartbeat.conversation_round import (
    _Recall,
    _ReplyJob,
    _RoundRecall,
    _RoundTrace,
    _time_phase,
)
from aureus.heartbeat.planner_continuation import QueryBudget
from aureus.heartbeat.prompt_sources import _sections, visible_prompt_hits
from aureus.heartbeat.tool_result_store import MemoryToolText
from aureus.memory import MemoryHit
from aureus.organs import OrganRequest, OrganResponse


@dataclass
class PackedRecall:
    """Check a tentative union without committing an unsent request to the draft."""

    draft: _RoundRecall
    checked: _RoundRecall
    hits: Sequence[MemoryHit]
    profiles: int
    referenced: int = 0

    def commit(self, status: RecallStatus, trace: _RoundTrace | None) -> None:
        """Retain all dispatched sources but report exposure for this request only."""
        if trace is not None:
            trace.planner_dispatched = True
        self.draft.seen = self.checked.seen
        self.draft.jargon = self.checked.jargon
        self.draft.retained = self.checked.retained
        status.selected = len(self.hits)
        status.referenced = self.referenced
        status.facts = sum(hit.is_fact for hit in self.hits)
        status.profiles = self.profiles


@dataclass
class PlannerMaterial:
    """Freeze inputs for the tool loop, but determine actual exposure after each fit."""

    proposed: _RoundRecall
    natural: str
    hits: Sequence[MemoryHit]
    jargon: str
    social: str
    brief: str | None = None

    async def append_brief(
        self, job: _ReplyJob, request: OrganRequest, recall: ConversationRecall
    ) -> OrganRequest:
        """Freeze bytes once (D434). Retained versions are rechecked when actually used."""
        if self.brief is None:
            self.brief = await recall.brief_profiles(job, self.proposed, len(self.natural))
        if not self.brief:
            return request
        return replace(request, prompt=join_prompt([request.prompt, self.brief]))

    def select(self, prompt: str, draft: _RoundRecall) -> PackedRecall:
        """Match producer-owned leaves, including nested templates rebuilt during packing."""
        included = {id(part) for part in _sections(prompt)}

        def kept(section: str) -> bool:
            return any(id(part) in included for part in _sections(section))

        checked = replace(
            draft,
            seen=draft.seen.copy(),
            jargon=draft.jargon.copy(),
        )
        referenced = 0
        if any(isinstance(part, MemoryToolText) for part in _sections(self.natural)):
            hits = visible_prompt_hits((prompt,), self.hits)
            if kept(self.natural):
                referenced = len(self.hits) - len(hits)
        else:
            hits = self.hits if kept(self.natural) else ()
        checked.track(hits)
        if kept(self.jargon):
            checked.jargon.extend(
                entry for entry in self.proposed.jargon if entry not in checked.jargon
            )
        profiles = 0
        for batch in self.proposed.retained:
            if batch.briefs and self.brief and kept(self.brief):
                profiles += len(batch.briefs[1])
            elif not (batch.topics and kept(self.social)):
                continue
            if batch not in checked.retained:
                checked.retained = (*checked.retained, batch)
        return PackedRecall(draft, checked, hits, profiles, referenced)


@dataclass
class ExplicitQueries:
    """Dispatch bounded searches and stage their sources until each request is sent."""

    job: _ReplyJob
    service: ConversationRecall
    config: MemoryConfig
    timezone: tzinfo | None
    preview: int
    budget: QueryBudget
    clipped: set[str] = field(default_factory=set)

    async def retrieve(
        self,
        words: tuple[str, ...],
        limit: int | None,
        local_date: date | None = None,
        *,
        lived: bool = False,
        child: QueryBudget | None = None,
    ) -> tuple[str, _Recall | None] | None:
        """Return complete verified candidates independently of this Planner preview."""
        job, status = self.job, self.service.status
        with _time_phase(job, "memory_recall_ms"):
            # Civil midnights can be 23 or 25 hours apart. Each uses its own offset.
            since = before = None
            if local_date is not None:
                since = datetime.combine(local_date, time.min, self.timezone)
                before = datetime.combine(local_date + timedelta(days=1), time.min, self.timezone)
            hits = await self.service._retrieve(
                job,
                words,
                self.config.query_default_limit if limit is None else limit,
                explicit=True,
                lived_window=(since, before) if lived else None,
            )
            if lived:
                label = f"亲历事件 {local_date}" if local_date else "亲历事件"
                words = (label, *words)
            if child is None:
                status.queries += 1
            if hits is None:
                if child is None:
                    status.query_failed = True
                return None
            verified = await self.service._verified_memory(job.summary_scope, hits)
            invalidated = bool(hits) and not verified
            content, selected = (child or self.budget).render(
                words,
                verified,
                self.timezone,
                self.config.max_recall_chars,
                job.session_scope,
                job.summary_scope,
                invalidated=invalidated,
            )
            if child is None:
                self.clipped.update(
                    status.record_query(len(hits), len(verified), selected, content, self.preview)
                )
            return content, None if invalidated else (words, verified)

    async def call_child(
        self, call: OrganCall, child: QueryBudget, target: _RoundRecall, request: OrganRequest
    ) -> OrganResponse:
        """Delegation checks the child's visible sources without Planner reinforcement."""
        batches = child.visible(request)
        for batch in batches:
            await self.service._require_sources(batch.session, batch.scope, batch.hits)
        hits = tuple(hit for batch in batches for hit in batch.hits)
        return await self.service.call_with_recall(
            request, call, set(), None, on_dispatch=partial(target.track, hits)
        )
