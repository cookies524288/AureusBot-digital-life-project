"""按本轮哨兵识别再审请求，清除混入公开正文的再审标记。"""

import re

from aureus.heartbeat.conversation_round import _MAX_REVIEW_REASON_CHARS, _REVIEW_SENTINEL_PREFIX
from aureus.heartbeat.planning import clean_text

_REVIEW_MARKER_TAG = re.compile(r"</?reply_review_[0-9a-fA-F]*>")


def _review_block(text: str, sentinel: str) -> str | None:
    """Strip 后恰好是本轮完整哨兵包裹时返回内部内容。"""
    if not sentinel:
        return None
    stripped = text.strip()
    opening, closing = f"<{sentinel}>", f"</{sentinel}>"
    if stripped.startswith(opening) and stripped.endswith(closing):
        return stripped[len(opening) : -len(closing)]
    return None


def strip_review_markers(text: str, sentinel: str) -> str:
    """移除回复正文中的再审标记及非完整包裹的理由片段。"""
    complete_blocks: list[tuple[int, int]] = []
    opening_positions: list[int] = []
    for marker in _REVIEW_MARKER_TAG.finditer(text):
        tag = marker.group()
        if tag.startswith("</"):
            if opening_positions:
                start = opening_positions.pop()
                if not opening_positions:
                    complete_blocks.append((start, marker.end()))
        else:
            opening_positions.append(marker.start())
    cleaned = text
    for start, end in reversed(complete_blocks):
        cleaned = cleaned[:start] + cleaned[end:]
    cleaned = _REVIEW_MARKER_TAG.sub("", cleaned)
    return cleaned.replace("{sentinel}", "")


def review_reason(text: str, sentinel: str) -> str | None:
    """正文返回 None，无法接受的再审理由返回空字符串。"""
    review_body = _review_block(text, sentinel)
    if review_body is None:
        return None
    body = review_body.removesuffix("\\")
    if _REVIEW_SENTINEL_PREFIX in body or "{sentinel}" in body:
        return ""
    return clean_text(body, _MAX_REVIEW_REASON_CHARS)
