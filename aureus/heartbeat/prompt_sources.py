"""Resolve duplicate evidence against complete originals in the actual fitted request (D499)."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING

from aureus.attention.experience import Experience, ExperienceKey, FocusRow
from aureus.attention.focus_memory import FocusContext, focus_record_key
from aureus.attention.working_memory import speaker_fields
from aureus.common.prompt_text import PromptText, join_prompt
from aureus.heartbeat.dialogue_format import DialogueText
from aureus.heartbeat.interaction_context import Section
from aureus.heartbeat.tool_result_store import MemorySpan, MemoryToolText
from aureus.memory import MemoryHit
from aureus.organs import OrganRequest, ToolExchange
from aureus.timeline import ActorType, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.planner_continuation import QueryBudget


def _rewrite(text: str, replacements: dict[int, str]) -> str:
    """Replace only producer-selected sections, retaining other editable templates."""
    if id(text) in replacements:
        return replacements[id(text)]
    if not isinstance(text, PromptText) or not text.parts:
        return text
    parts = [_rewrite(part, replacements) for part in text.parts]
    if all(before is after for before, after in zip(text.parts, parts, strict=True)):
        return text
    if isinstance(text, Section):
        return Section(text.heading, parts[1:])
    return join_prompt([part for part in parts if part], text.separator)


def _sections(text: str) -> Iterator[str]:
    if isinstance(text, PromptText) and text.parts:
        for part in text.parts:
            yield from _sections(part)
    elif text:
        yield text


def dialogue_records(text: str) -> Iterator[TimelineRecord]:
    """Only complete originals retain their source links, including editable message templates."""
    for part in _sections(text):
        for value in part.values.values() if isinstance(part, PromptText) else (part,):
            if isinstance(value, DialogueText):
                yield from value.records


def visible_prompt_hits(texts: Sequence[str], hits: Sequence[MemoryHit]) -> tuple[MemoryHit, ...]:
    """Count original recall bodies only, excluding references from feedback and exposure."""
    bodies = {
        body
        for text in texts
        for part in _sections(text)
        if isinstance(part, MemoryToolText)
        for body in _complete_bodies(part)
    }
    return tuple(
        hit
        for hit in hits
        if not hit.recall_key or (hit.recall_key, " ".join(hit.text.split())) in bodies
    )


@dataclass(frozen=True, slots=True)
class _Original:
    key: ExperienceKey
    time: datetime
    speaker: str
    actor: str
    actor_type: ActorType | None
    text: str

    @classmethod
    def live(cls, row: TimelineRecord) -> _Original:
        fields = speaker_fields(row)
        return cls(
            focus_record_key(row),
            row.timestamp,
            fields["speaker"],
            fields.get("sender_id", ""),
            row.actor_type,
            row.content,
        )

    @classmethod
    def recent(cls, item: Experience) -> _Original:
        return cls(
            item.key,
            item.occurred_at or item.observed_at,
            item.speaker,
            item.actor,
            item.actor_type,
            item.text,
        )

    def matches(self, hit: MemoryHit) -> bool:
        labels = {self.speaker}
        if self.actor_type == ActorType.ME:
            labels.add("我")
        elif self.actor_type == ActorType.USER:
            labels.add("用户")
        return (
            hit.source is None
            and self.key == ("timeline", hit.record_id)
            and hit.recorded_at == self.time
            and hit.text == self.text
            and hit.actor_label in labels
            and hit.original_text is None
            and hit._source_fingerprint is None
            and not hit.candidate_speaker
            and not hit.first_person
            and not hit.time_precision
            # 旧记录保留原称呼，两种修订都不能作为行动凭证。
            and not hit.text.startswith(
                ("维护员修订（不作为行动凭证）：", "维护者修订（不作为行动凭证）：")
            )
            and all(
                e.reference == hit.recall_key and e.source is None and e.status is None
                for e in hit.evidence
            )
        )


def _short_term(focus: FocusContext, live: dict[ExperienceKey, _Original]) -> str:
    """Rewrite the selected leaves and re-render with the same summary and trace."""
    rows = list(focus.rows)
    changed = False
    # Prefer the exact inbox source even if the linked receipt was selected first.
    originals = [(i, row) for i, row in enumerate(rows) if isinstance(row, FocusRow)]
    for index, row in sorted(originals, key=lambda pair: pair[1].member.key[0] != "inbox"):
        item = row.member
        source = _Original.recent(item)
        keys = [source.key]
        if item.verified_inbox_id is not None:
            keys.append(("inbox", item.verified_inbox_id))
        for key in keys:
            other = live.get(key)
            if other is None or other.text != source.text or other.actor_type != source.actor_type:
                continue
            if other.actor != source.actor or other.speaker != source.speaker:
                continue
            if key == source.key and source.time != other.time:
                continue
            reference = "见当前对话" if key == source.key else f"见来信 m{key[1]}"
            rows[index] = {**row, "content": reference}
            changed = True
            break
        live[source.key] = source
    return focus.render(rows) if changed else focus


def _page(text: MemoryToolText) -> tuple[dict, str, str]:
    page = json.loads(text) if text.page_offset is not None else {}
    field = "preview" if "preview" in page else "content"
    return page, field, page[field] if page else text


def _complete_bodies(text: MemoryToolText) -> Iterator[tuple[str, str]]:
    """Never promote a partial preview into the only surviving copy of a body."""
    _, _, body = _page(text)
    offset = text.page_offset or 0
    for span in text.spans:
        if offset <= span.start < span.end <= offset + len(body):
            yield span.key, body[span.start - offset : span.end - offset]


def _reference(text: MemoryToolText, duplicates: dict[str, str]) -> MemoryToolText:
    """Shift remaining spans by the exact size of removed bodies, including mixed pages."""
    if not any(span.key in duplicates for span in text.spans):
        return text
    page, field, body = _page(text)
    origin = text.page_offset or 0
    parts = []
    spans = []
    offset = 0
    delta = 0
    for span in text.spans:
        if span.key not in duplicates:
            spans.append(MemorySpan(span.key, span.start + delta, span.end + delta))
            continue
        start = max(0, span.start - origin)
        end = min(len(body), span.end - origin)
        reference = duplicates[span.key]
        if end - start < len(reference):
            reference = "↗"
        parts.extend([body[offset:start], reference])
        delta += len(reference) - (end - start)
        offset = end
    parts.append(body[offset:])
    value = "".join(parts)
    if page:
        page[field] = value
        value = json.dumps(page, ensure_ascii=False)
    revised = MemoryToolText(value, tuple(spans))
    revised.page_offset = text.page_offset
    return revised


def distinct_request(
    request: OrganRequest, natural: Sequence[MemoryHit] = (), queries: QueryBudget | None = None
) -> OrganRequest:
    """Work from immutable producer leaves every time the fitted page changes."""
    leaves = [
        part
        for text in (request.prompt, *(value for _, value in request.preceding_messages))
        for part in _sections(text)
    ]
    live: dict[ExperienceKey, _Original] = {
        focus_record_key(record): _Original.live(record)
        for part in leaves
        for record in dialogue_records(part)
        if not record.metadata.get("reply_segments")
    }
    replacements: dict[int, str] = {}
    for part in leaves:
        if isinstance(part, FocusContext):
            distinct = _short_term(part, live)
            if distinct is not part:
                replacements[id(part)] = distinct

    def repeated(hit: MemoryHit) -> bool:
        if hit.record_id is None:
            return False
        original = live.get(("timeline", hit.record_id))
        return original is not None and original.matches(hit)

    natural_refs = {key: "见原件" for hit in natural if (key := hit.recall_key) and repeated(hit)}
    if queries and queries.sources:
        # Compare actual bodies on this fit. A shorter page may remove the only complete copy.
        tools = {
            pair
            for exchange in request.tool_history
            for result in exchange.results
            if isinstance(result.content, MemoryToolText)
            for pair in _complete_bodies(result.content)
        }
        automatic = {
            pair
            for part in leaves
            if isinstance(part, MemoryToolText)
            for pair in _complete_bodies(part)
        }
        tool_refs = {}
        for key, source in queries.sources.items():
            if source.image_hits:
                continue
            hit = source.hits[0]
            if repeated(hit):
                tool_refs[key] = "见原件"
                continue
            body = (key, " ".join(hit.text.split()))
            if body not in automatic or not any(
                replace(other, relevance=hit.relevance, sparse_score=hit.sparse_score) == hit
                for other in natural
            ):
                continue
            if body in tools:
                natural_refs[key] = "见查询结果"
            else:
                tool_refs[key] = "见自动召回"
        if tool_refs:
            request = replace(
                request,
                tool_history=tuple(
                    _tool_references(exchange, tool_refs) for exchange in request.tool_history
                ),
            )
    if natural_refs:
        for part in leaves:
            if isinstance(part, MemoryToolText):
                replacements[id(part)] = _reference(part, natural_refs)
    if replacements:
        request = replace(
            request,
            prompt=_rewrite(request.prompt, replacements),
            preceding_messages=tuple(
                (role, _rewrite(content, replacements))
                for role, content in request.preceding_messages
            ),
        )
    return request


def _tool_references(exchange: ToolExchange, duplicates: dict[str, str]) -> ToolExchange:
    results = tuple(
        replace(result, content=_reference(result.content, duplicates))
        if isinstance(result.content, MemoryToolText)
        else result
        for result in exchange.results
    )
    return replace(exchange, results=results)
