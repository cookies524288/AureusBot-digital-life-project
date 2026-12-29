"""Project eligible QQ media only on the selected request page, after Focus compaction."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace

from aureus.attention.experience import FocusRow
from aureus.attention.focus_memory import FocusContext, FocusMemory
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.media_context import (
    MediaContext,
    MediaWitness,
    media_witnesses,
    project_media_record,
)
from aureus.heartbeat.prompt_sources import _sections
from aureus.timeline import ActorType


class _MediaFocusRow(FocusRow):
    """A member's temporary evidence is not part of the JSON row."""

    witnesses: frozenset[MediaWitness]
    original: FocusRow


def focus_original(row: dict[str, object]) -> dict[str, object]:
    """Only raw selected content may enter a paged result without a media revision."""
    return row.original if isinstance(row, _MediaFocusRow) else row


async def request_focus(
    memory: FocusMemory,
    limit: int,
    reflection: str | None,
    media: MediaContext | None,
) -> tuple[str, FocusContext]:
    """Only the Planner and Replyer request pages carry additional evidence (D443)."""
    summary, context = await memory.context(limit, reflection_text=reflection)
    if media:
        context = await asyncio.to_thread(_project_focus_media, context, media)
    return summary, context


def _project_focus_media(context: FocusContext, media: MediaContext) -> FocusContext:
    """Keep the selected body if the original was withdrawn or has no visible media."""
    selected: dict[int, int] = {}
    for index, row in enumerate(context.rows):
        if not isinstance(row, FocusRow):
            continue
        member = row.member
        source, identifier = member.key
        if member.kind != "message":
            continue
        if source == "inbox":
            selected[index] = identifier
        elif member.verified_inbox_id:
            selected[index] = member.verified_inbox_id
    if not selected:
        return context
    originals = media.store.get_messages_by_ids(selected.values())
    page = media.resolve(tuple(originals.values()), purpose="live")
    if not page:
        return context
    rows = list(context.rows)
    for index, identifier in selected.items():
        parts = page.get(identifier)
        if not parts:
            continue
        original = originals[identifier]
        row = rows[index]
        assert isinstance(row, FocusRow)
        member = row.member
        if original.direction == "outgoing":
            if member.actor_type != ActorType.ME:
                continue
        elif member.actor != original.perception.sender_id:
            continue
        record = inbox_message_to_record(original)
        if member.key[0] == "inbox" and member.text != record.content:
            continue
        derived = project_media_record(record, original, parts)
        updated = _MediaFocusRow(
            replace(member, text=derived.content),
            {**row, "content": derived.content},
        )
        updated.original = row
        updated.witnesses = media_witnesses(derived)
        rows[index] = updated
    return context.render(rows)


def focus_witnesses(texts: Sequence[str]) -> set[MediaWitness]:
    """Carry only descriptions that survived deduplication and request fitting."""
    return {
        witness
        for text in texts
        for part in _sections(text)
        if isinstance(part, FocusContext)
        for row in part.rows
        if isinstance(row, _MediaFocusRow)
        for witness in row.witnesses
    }
