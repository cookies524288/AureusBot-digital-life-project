"""Read scoped, untrusted media descriptions without interpreting a catalog key as text.

Adapted from MaiBot 1.4.8, src/maisaka/builtin_tool/context.py (GPL-3.0).
"""

from typing import Literal

from aureus.memory import MAX_EMOJI_RECOGNITION_TAGS
from aureus.memory.emoji import MAX_EMOJI_DESCRIPTION
from aureus.memory.emoji_recognition_store import short_sticker_labels

from .inbox_notes import InboxImageNote
from .perception import MediaReference

type MediaOrigin = Literal["catalog", "direct", "exact", "legacy", "labels", "none"]
type MediaKind = Literal["image", "sticker", "record", "video", "file"]
EMOJI_PLACEHOLDER = "【表情包】"
_BRACKETS = str.maketrans("[]【】", "［］〔〕")


def clean_description(text: str) -> str:
    """Keep untrusted descriptions inside one marker and one logical line."""
    text = " ".join(text.split()).translate(_BRACKETS)
    if len(text) > MAX_EMOJI_DESCRIPTION:
        return text[: MAX_EMOJI_DESCRIPTION - 1] + "…"
    return text


def scoped_description(
    item: MediaReference, note: InboxImageNote | None
) -> tuple[str, MediaOrigin]:
    """A pre-D483 scoped sticker may contain both tag groups joined by Chinese commas."""
    if not note or note.source == "emoji_catalog":
        return "", "none"
    if note.source in ("vlm_direct", "vlm_exact"):
        return clean_description(note.value), "direct" if note.source == "vlm_direct" else "exact"
    if note.source != "vlm":
        return note.value.strip(), "direct"
    if not item.is_emoji:
        return clean_description(note.value), "legacy" if item.kind == "image" else "direct"
    labels = short_sticker_labels(note.value.split("，"), max_count=2 * MAX_EMOJI_RECOGNITION_TAGS)
    return clean_description(note.value), "labels" if labels else "direct"


def display_description(text: str | None, origin: MediaOrigin, *, similar: bool) -> str:
    """Preserve uncertainty and provenance inside a compact inline label."""
    if not text:
        return ""
    prefix = "（相似候选，未确认）" if similar else ""
    suffix = {"legacy": "（历史说明）", "labels": "（标签）"}.get(origin, "")
    return prefix + text + suffix


def marker_suffix(kind: MediaKind, origin: MediaOrigin, *, sent: bool) -> str:
    """Keep the suffix outside the generated description when tracking partial views."""
    if kind == "sticker" and origin == "labels":
        return "（标签）"
    if kind == "image":
        return "]（历史说明）" if origin == "legacy" else "]"
    return ""


def media_marker(
    kind: MediaKind,
    position: int,
    text: str,
    origin: MediaOrigin,
    *,
    sent: bool = False,
    similar: bool = False,
) -> str:
    """Keep labels distinct from scenes and preserve attachment positions."""
    if kind == "sticker":
        prefix = "（相似候选，未确认）" if similar else ""
        return f"{prefix}{EMOJI_PLACEHOLDER}{text}" + marker_suffix(kind, origin, sent=sent)
    if kind == "image":
        if not text:
            return "[图片]"
        return f"[图片：{text}" + marker_suffix(kind, origin, sent=sent)
    label = {"record": "语音", "file": "文件", "video": "视频"}[kind]
    return f"[附件 {position + 1} · {label}] {text}".rstrip()
