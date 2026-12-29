"""Query already acquired image evidence without exposing private asset identifiers.

Message/path selection, score labels and observation grouping adapted from
MaiBot 1.4.8, src/maisaka/builtin_tool/query_image_memory.py (GPL-3.0).
Use the current Planner's authorized handles, P9 and the shared explicit
allowance. See THIRD_PARTY.md.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, replace
from datetime import tzinfo
from typing import TYPE_CHECKING
from uuid import uuid4

from aureus.common import MemoryConfig
from aureus.memory import MemoryHit
from aureus.memory.image_search import ImageHit, ImageQuery, ImageSearchResult

from .conversation_recall_status import source_id
from .image_material import observation_label
from .image_tool_handles import ImageHandles
from .planner_continuation import QueryBudget, RecallEvidence
from .planner_tool_arguments import ImageLookup
from .tool_result_store import READ_MAX_CHARS, ImageToolText, MemorySpan

if TYPE_CHECKING:
    from .conversation_recall import ConversationRecall
    from .conversation_round import _ReplyJob
    from .image_recall import ImageRecall


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _envelope(status: str, entries: list[str], truncated: bool) -> str:
    return (
        '{"status":'
        + _json(status)
        + ',"hits":['
        + ",".join(entries)
        + '],"truncated":'
        + _json(truncated)
        + "}"
    )


_MATCH = {
    "exact": "同一图片",
    "visual_similar": "相似图片，仅为视觉联想，不能据此认人或确认事实",
    "linked": "关联记忆",
    "text": "文字匹配",
}
_SOURCE = {
    "received": "当时的发言者发送",
    "sent": "我已确认发送",
    "forward": "转发内图片，原作者未核实",
    "imported": "外部导入",
}


@dataclass(slots=True)
class ImageMemoryTool:
    """One read-only lookup service for a Planner loop or explicitly authorized child."""

    service: ConversationRecall
    job: _ReplyJob
    config: MemoryConfig
    zone: tzinfo | None
    budget: QueryBudget
    delegated: bool = False

    async def __call__(self, args: ImageLookup) -> str:
        """Resolve only issued references and verify the bounded result before exposure."""
        images = self.service.images
        if not (
            images
            and self.service._can_recall()
            and self.config.image_recall_enabled
            and self.config.image_query_tool_enabled
        ):
            return self.render(ImageSearchResult("disabled"), args.limit)
        if self.budget.used >= self.config.max_recall_chars:
            return self.render(ImageSearchResult("budget"), args.limit)
        result = await self._lookup(images, args)
        if result.hits and not await asyncio.to_thread(images.current, self.job, result.hits):
            result = ImageSearchResult("unavailable")
        if not self.delegated:
            self.service.status.observe_images(result, explicit=True)
        return self.render(result, args.limit)

    async def _lookup(self, images: ImageRecall, args: ImageLookup) -> ImageSearchResult:
        handles = self.budget.image_handles
        missing = ImageSearchResult("unavailable")
        if args.mode == "by_message":
            assert args.message_id and args.component_path
            item = handles.messages.get((args.message_id, args.component_path))
            if not item:
                return missing
            return await asyncio.to_thread(
                images.for_message,
                self.job,
                item.identifier,
                item.position.position,
                args.include_similar,
                args.limit,
                position_kind=item.position.kind,
                expected=item.source,
            )
        target = None
        if args.mode == "by_memory":
            if not args.memory_id or args.memory_id not in handles.displayed:
                return missing
            target, source = handles.targets[args.memory_id]
            if isinstance(source, MemoryHit):
                if not await self.service._verified_memory(self.job.summary_scope, (source,)):
                    return missing
            elif not await asyncio.to_thread(images.current, self.job, (source,)):
                return missing
        query = ImageQuery(
            args.mode,
            text=args.query or "",
            target=target,
            include_similar=bool(args.include_similar),
        )
        return await asyncio.to_thread(images.search, self.job, query, limit=args.limit)

    def _entry(self, hit: ImageHit, handles: ImageHandles, reference: str) -> str:
        entry = hit.encounters[0]
        witness = entry.ref.witness
        observed = witness.observed_at
        at = observed.astimezone(self.zone).isoformat(timespec="minutes") if observed else None
        origin = _SOURCE[witness.origin]
        field: dict[str, object] = {
            "image_ref": reference,
            "match_kind": hit.match_kind,
            "event_time": at,
            "provenance": origin,
            "source_status": "active",
            "source": source_id(entry.recall_key),
            "original_available": entry.available,
            "summary": f"{_MATCH[hit.match_kind]} · {at or '时间未知'} · {origin}",
            "observations": [
                observation_label(note, self.zone)
                for note in entry.observations
                if note.text and note.kind != "self_action"
            ],
            "targets": [
                {
                    "kind": target.kind,
                    "memory_id": handles.new_target(target, hit),
                }
                for target in dict.fromkeys(link.target for link in entry.targets)
                if hit.match_kind != "visual_similar"
            ],
        }
        if hit.similarity is not None:
            field["similarity"] = round(hit.similarity, 6)
        return _json(field)

    def render(self, result: ImageSearchResult, limit: int) -> ImageToolText:
        """Reserve whole entries once. All page reads retain only their own witnesses."""
        budget = self.budget
        separator = 2 if budget.used else 0
        remaining = self.config.max_recall_chars - budget.used - separator
        entries: list[str] = []
        spans = []
        truncated = result.truncated or len(result.hits) > limit
        status = result.status
        for hit in result.hits[:limit]:
            reference = "i" + uuid4().hex[:12]
            for item in hit.encounters:
                if len(entries) >= limit:
                    truncated = True
                    break
                bound = replace(hit, encounters=(item,))
                key = item.recall_key
                if key in budget.sources:
                    continue
                pending = ImageHandles()
                body = self._entry(bound, pending, reference)
                candidate = _envelope(status, [*entries, body], False)
                if len(body) > READ_MAX_CHARS or len(candidate) > remaining:
                    truncated = True
                    continue
                offset = candidate.rindex(body)
                spans.append(MemorySpan(key, offset, offset + len(body)))
                budget.image_handles.targets.update(pending.targets)
                budget.sources[key] = RecallEvidence(
                    self.job.session_scope, self.job.summary_scope, (), image_hits=(bound,)
                )
                entries.append(body)
        if result.hits and not entries:
            status = "budget" if truncated else "empty"
        content = _envelope(status, entries, truncated)
        if len(content) > remaining:
            return ImageToolText(_envelope("budget", [], True), ())
        budget.used += separator + len(content)
        return ImageToolText(content, tuple(spans))
