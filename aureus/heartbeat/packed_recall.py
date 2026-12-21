"""Per-request evidence after the D454 budget, before D443 adoption."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from aureus.common.prompt_text import join_prompt
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_recall_status import RecallStatus
from aureus.heartbeat.conversation_round import _ReplyJob, _RoundRecall, _RoundTrace
from aureus.heartbeat.planner_budget import _sections
from aureus.memory import MemoryHit
from aureus.organs import OrganRequest


@dataclass
class PackedRecall:
    """Check a tentative union without committing an unsent request to the draft."""

    draft: _RoundRecall
    checked: _RoundRecall
    hits: Sequence[MemoryHit]
    profiles: int

    def commit(self, status: RecallStatus, trace: _RoundTrace | None) -> None:
        """Retain all dispatched sources but report exposure for this request only."""
        if trace is not None:
            trace.planner_dispatched = True
        self.draft.seen = self.checked.seen
        self.draft.jargon = self.checked.jargon
        self.draft.social_threads = self.checked.social_threads
        self.draft.retained = self.checked.retained
        status.selected = len(self.hits)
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
            social_threads=draft.social_threads.copy(),
        )
        hits = self.hits if kept(self.natural) else ()
        checked.track(hits)
        if kept(self.jargon):
            checked.jargon.extend(
                entry for entry in self.proposed.jargon if entry not in checked.jargon
            )
        if kept(self.social):
            checked.social_threads.extend(
                topic
                for topic in self.proposed.social_threads
                if topic not in checked.social_threads
            )
        profiles = 0
        if self.brief and kept(self.brief):
            for batch in self.proposed.retained:
                if batch.briefs:
                    profiles += len(batch.briefs[1])
                    if batch not in checked.retained:
                        checked.retained = (*checked.retained, batch)
        return PackedRecall(draft, checked, hits, profiles)
