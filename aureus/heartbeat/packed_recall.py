"""Per-request evidence after the D454 budget, before D443 adoption."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import tzinfo

from aureus.common import MemoryConfig
from aureus.heartbeat.conversation_deps import OrganCall
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_recall_status import RecallStatus, source_id
from aureus.heartbeat.conversation_round import (
    _Recall,
    _ReplyJob,
    _RoundRecall,
    _RoundTrace,
    _time_phase,
)
from aureus.heartbeat.focus_media import focus_witnesses
from aureus.heartbeat.image_material import lines_in, require_images
from aureus.heartbeat.memory_query import MemoryQuery, episode_speaker, resolve_person
from aureus.heartbeat.planner_continuation import QueryBudget
from aureus.heartbeat.prompt_sources import _sections, visible_prompt_hits
from aureus.heartbeat.tool_result_store import ImageToolText, MemoryToolText
from aureus.memory import MemoryHit
from aureus.memory.image_search import ImageHit
from aureus.organs import OrganRequest, OrganResponse


@dataclass
class PackedRecall:
    """Check a tentative union without committing an unsent request to the draft."""

    draft: _RoundRecall
    checked: _RoundRecall
    hits: Sequence[MemoryHit]
    profiles: int
    referenced: int = 0
    image_hits: tuple[ImageHit, ...] = ()
    explicit_images: tuple[ImageHit, ...] = ()
    image_chars: int = 0
    image_anchor: int | None = None

    def select_images(self, request: OrganRequest, queries: QueryBudget) -> None:
        """Count complete tool entries. A preview and its reread share one exposure."""
        spans = {
            span.key: span.end - span.start
            for exchange in request.tool_history
            for result in exchange.results
            if isinstance(result.content, ImageToolText)
            for span in result.content.spans
            if span.key in queries.sources and queries.sources[span.key].image_hits
        }
        self.explicit_images = tuple(
            hit for key in spans for hit in queries.sources[key].image_hits
        )
        self.image_chars += sum(spans.values())

    @property
    def natural_keys(self) -> tuple[str, ...]:
        """Use one source identity in both the automatic and explicit paths."""
        return (
            *(key for hit in self.hits if (key := hit.recall_key)),
            *(hit.encounters[0].recall_key for hit in self.image_hits),
        )

    def commit(self, status: RecallStatus, trace: _RoundTrace | None) -> None:
        """Retain all dispatched sources but report exposure for this request only."""
        if trace is not None:
            trace.planner_dispatched = True
        self.draft.media.update(self.checked.media)
        self.draft.seen = self.checked.seen
        self.draft.jargon = self.checked.jargon
        self.draft.retained = self.checked.retained
        self.draft.planner_images = self.image_hits
        self.draft.explicit_images = self.explicit_images
        self.draft.image_anchor = self.image_anchor
        if status.image_status == "waiting":
            status.image_status = "timeout"
        status.image_planner = tuple(
            source_id(hit.encounters[0].recall_key)
            for hit in (*self.image_hits, *self.explicit_images)
        )
        status.image_planner_chars = self.image_chars
        # A review or a tool loop can hide a previously issued body. Remember
        # that version, never the untrimmed candidates or a delegated preview.
        known = {hit.recall_key for hit in self.draft.planner_facts}
        self.draft.planner_facts += tuple(
            hit
            for hit in self.hits
            if hit.is_fact and hit.recall_key and hit.recall_key not in known and not hit.clipped
        )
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
    brief: str = ""

    def select(self, prompt: str, draft: _RoundRecall) -> PackedRecall:
        """Match producer-owned leaves, including nested templates rebuilt during packing."""
        included = {id(part) for part in _sections(prompt)}

        def kept(section: str) -> bool:
            return any(id(part) in included for part in _sections(section))

        checked = replace(
            draft,
            seen=draft.seen.copy(),
            media=draft.media.union(focus_witnesses((prompt,))),
            jargon=draft.jargon.copy(),
        )
        referenced = 0
        if any(isinstance(part, MemoryToolText) for part in _sections(self.natural)):
            hits = visible_prompt_hits((prompt,), self.hits)
            if kept(self.natural):
                referenced = len(self.hits) - len(hits)
        else:
            # Plain strings have no proof of a complete, source-bound fact.
            hits = tuple(hit for hit in self.hits if not hit.is_fact) if kept(self.natural) else ()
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
        lines = lines_in((prompt,))
        for line in lines:
            if line.evidence not in checked.retained:
                checked.retained = (*checked.retained, line.evidence)
        return PackedRecall(
            draft,
            checked,
            hits,
            profiles,
            referenced,
            image_hits=tuple(line.hit for line in lines),
            image_chars=len("\n".join(lines)),
        )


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

    async def filtered(
        self, query: MemoryQuery, *, child: QueryBudget | None = None
    ) -> tuple[str, _Recall | None] | None:
        """Use the same explicit budget and authority checks for each filter combination."""
        return await self.retrieve(query.keywords, query.limit, query=query, child=child)

    async def retrieve(
        self,
        words: tuple[str, ...],
        limit: int | None,
        *,
        query: MemoryQuery | None = None,
        child: QueryBudget | None = None,
    ) -> tuple[str, _Recall | None] | None:
        """Return complete verified candidates independently of this Planner preview."""
        job, status = self.job, self.service.status
        with _time_phase(job, "memory_recall_ms"):
            since, before = query.bounds(self.timezone) if query else (None, None)
            person = None
            if query and query.person:
                person = await asyncio.to_thread(
                    resolve_person, self.service._people, query.person, job.messages
                )
                if query.kind != "lived":
                    person.check_questions(job.messages)
            elif query and query.kind == "episode":
                person = await asyncio.to_thread(
                    episode_speaker, self.service._people, job.messages
                )
            hits = await self.service._retrieve(
                job,
                words,
                self.config.query_default_limit if limit is None else limit,
                explicit=True,
                kind=query.kind if query else None,
                person=person,
                since=since,
                before=before,
            )
            if query:
                words = query.labels()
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
                image_handles=(child or self.budget).image_handles
                if self.service.images
                and self.config.image_query_tool_enabled
                and self.config.image_recall_enabled
                else None,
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
        await require_images(self.service.images, batches)
        for batch in batches:
            await self.service._require_sources(batch.session, batch.scope, batch.hits)
        hits = tuple(hit for batch in batches for hit in batch.hits)

        def commit() -> None:
            target.track(hits)
            child.image_handles.issued((), request)
            target.delegated_images.extend(
                batch
                for batch in batches
                if batch.image_hits and batch not in target.delegated_images
            )

        return await self.service.call_with_recall(request, call, set(), None, on_dispatch=commit)
