"""Transient similar-image hints for current dialogue views.

Kind labeling and deduplication adapted from MaiBot 1.4.8, src/maisaka/memory/image_injector.py
(GPL-3.0). See THIRD_PARTY.md.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from aureus.timeline import TimelineRecord

from .inbox_projection import record_source_kind
from .inbox_store import ConversationKey
from .media_context import RENDERED_ATTACHMENTS, MediaWitness, media_witnesses, with_witnesses
from .media_description import clean_description
from .pseudo_cli import sync_viewport_page

if TYPE_CHECKING:
    from .conversation_round import _ReplyJob, _RoundRecall
    from .inbox_media import InboxMedia


def with_hints(record: TimelineRecord, hints: Sequence[MediaWitness]) -> TimelineRecord:
    """Keep possible matches separate from actual observations and attachment slots."""
    shown = record.metadata.get(RENDERED_ATTACHMENTS, ())
    previous = media_witnesses(record)
    hints = [hint for hint in hints if hint not in previous and hint.position not in shown]
    if not hints:
        return record
    lines = [record.content]
    for hint in hints:
        match = hint.hint
        assert match is not None
        lines.append(
            f"[附件 {hint.position + 1} · 相似图片参考 {match.score:.2f}，非本图说明："
            f"{clean_description(match.text)}]"
        )
    result = record.model_copy(update={"content": "\n".join(lines)})
    return with_witnesses(result, previous.union(hints))


async def refresh_hints(
    reader: InboxMedia,
    key: ConversationKey,
    records: Sequence[TimelineRecord],
) -> Sequence[TimelineRecord]:
    """Refresh the original slots, keeping only still-unresolved, permitted hints."""
    media = reader.media
    if not media:
        return records
    current = await reader.cached_descriptions(records, key)
    hints = {w for record in records for w in media_witnesses(record) if w.hint}
    invalid = await asyncio.to_thread(media.invalid, hints)
    return [
        with_hints(
            row,
            sorted(
                (w for w in media_witnesses(old) if w.hint and w not in invalid),
                key=lambda w: w.position,
            ),
        )
        for old, row in zip(records, current, strict=True)
    ]


async def refresh_reply_hints(
    job: _ReplyJob, reader: InboxMedia, recall: _RoundRecall
) -> _ReplyJob:
    """Let a direct observation replace the Planner hint before D485 handoff."""
    if not job.history_route:
        return job
    selected = {
        (record_source_kind(row), row.id): row
        for row in (*job.window_records(), *job.messages)
        if any(w.hint for w in media_witnesses(row))
    }
    if not selected:
        return job
    updated = await refresh_hints(reader, job.history_route, tuple(selected.values()))
    by_id = {(record_source_kind(row), row.id): row for row in updated}
    for row in updated:
        recall.media.update(media_witnesses(row))

    def refresh(rows: Sequence[TimelineRecord]) -> tuple[TimelineRecord, ...]:
        return tuple(by_id.get((record_source_kind(row), row.id), row) for row in rows)

    viewport = job.viewport
    if viewport and viewport.page and job.viewport_render:
        page = sync_viewport_page(viewport.page, updated)
        snapshot = job.viewport_render(page, job.navigation_title, ())
        viewport = replace(viewport, page=page, snapshot=snapshot)
    return replace(
        job, history=refresh(job.history), messages=refresh(job.messages), viewport=viewport
    )
