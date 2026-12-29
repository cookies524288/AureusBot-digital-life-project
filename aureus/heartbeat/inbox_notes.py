"""Decode position-specific Inbox media notes for history and current media reads."""

import json
import logging
from dataclasses import dataclass
from typing import Literal

from .perception import MediaReference, Perception

logger = logging.getLogger(__name__)

OBSERVED_CAPTIONS = ("vlm_direct", "vlm_exact")
_ENCODED_SOURCES = frozenset(
    ("vlm", *OBSERVED_CAPTIONS, "emoji_catalog", "emoji_exact", "voice", "document", "video")
)


@dataclass(frozen=True)
class InboxImageNote:
    """A saved caption or an internal catalog lookup key for one original attachment."""

    source: Literal["vlm", "vlm_direct", "vlm_exact", "emoji_catalog", "voice", "document", "video"]
    value: str
    exact_emoji: bool = False


def _parse_notes(raw: str) -> dict[str, object]:
    try:
        notes = json.loads(raw)
        if not isinstance(notes, dict):
            raise ValueError("image_notes 不是对象")
        return notes
    except (TypeError, ValueError):
        logger.warning("收件箱图片说明格式损坏，按无说明处理")
        return {}


def read_attachment_note(raw: str | dict[str, object], position: int) -> InboxImageNote | None:
    """Read a saved note at its original position after validating its source and shape."""
    try:
        notes = _parse_notes(raw) if isinstance(raw, str) else raw
        note = notes.get(str(position))
        if note is None:
            return None
        if (
            isinstance(note, list)
            and len(note) == 2
            and note[0] in _ENCODED_SOURCES
            and isinstance(note[1], str)
        ):
            if note[0] == "emoji_exact":
                return InboxImageNote("emoji_catalog", note[1], exact_emoji=True)
            return InboxImageNote(note[0], note[1])
        raise ValueError("image_notes 条目格式不对")
    except (TypeError, ValueError):
        logger.warning("收件箱图片说明格式损坏，按无说明处理")
        return None


def _attachment_data(item: MediaReference) -> tuple[str | bool, ...]:
    base = (item.kind, item.file_id, item.is_emoji)
    if item.forward_sender:
        return (*base, item.name, item.forward_sender)
    return (*base, item.name) if item.name else base


def _note_source(item: MediaReference) -> str:
    return {
        "image": "emoji_catalog" if item.is_emoji else "vlm",
        "record": "voice",
        "file": "document",
        "video": "video",
    }[item.kind]


def _note_matches(item: MediaReference, source: str) -> bool:
    return (
        source == _note_source(item)
        or (item.kind == "image" and not item.is_emoji and source in OBSERVED_CAPTIONS)
        or (item.kind == "image" and item.is_emoji and source == "vlm")
        or (item.kind == "file" and source in ("voice", "vlm", "video"))
    )


def attachment_notes(
    perception: Perception, raw: str, *, include_catalog: bool = False
) -> tuple[InboxImageNote | None, ...]:
    """Keep catalog references internal and retain unresolved attachment positions."""
    if not perception.attachments:
        return ()
    notes = _parse_notes(raw)
    result: list[InboxImageNote | None] = []
    for position, item in enumerate(perception.attachments):
        note = read_attachment_note(notes, position)
        if (
            note is None
            or (note.source == "emoji_catalog" and not include_catalog)
            or not note.value.strip()
            or not _note_matches(item, note.source)
        ):
            note = None
        result.append(note)
    return tuple(result)
