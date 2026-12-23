"""Prepare one complete or explicitly continued slice of a rolling summary (D489)."""

import json
from collections.abc import Sequence
from dataclasses import replace

from aureus.attention.experience import Experience
from aureus.attention.working_memory import build_working_memory_summary_request
from aureus.common.token_estimate import ASCII_CHARS_PER_TOKEN, estimate_tokens
from aureus.organs import ModelPreference, OrganCallError, OrganRequest


def _encode(value: object) -> str:
    """Use exactly the same compact representation for cost and dispatch."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def summary_page(
    previous: str,
    records: Sequence[Experience],
    cursor: tuple[int, int],
    preference: ModelPreference,
    max_chars: int,
    limit: int,
    activity: str | None,
) -> tuple[OrganRequest, tuple[int, int], bool]:
    """Pack whole originals before splitting a single oversized source at character offsets."""
    template = build_working_memory_summary_request(previous, (), preference, max_chars=max_chars)
    available = limit - estimate_tokens(template.system_context)
    start, offset = cursor
    entries: list[dict[str, object]] = []
    material = {"旧摘要": previous, "经历": entries}
    remaining = available - estimate_tokens(template.prompt)
    index = start
    while index < len(records) and not offset and remaining > 0:
        entry = records[index].as_row(summary=True)
        if len(records[index].text) > ASCII_CHARS_PER_TOKEN * remaining:
            break
        size = estimate_tokens(_encode(entry) + ("," if entries else ""))
        if size > remaining:
            break
        entries.append(entry)
        index += 1
        remaining -= size
    if not entries:
        entry = records[index].as_row(summary=True)
        text = records[index].text
        entries.append(entry)
        entry.update({"片段起点": offset, "原文总字数": len(text)})
        # The same message can span requests. Only the last slice advances its record cursor.
        low, high = offset, min(len(text), offset + max(0, remaining * ASCII_CHARS_PER_TOKEN))
        while low < high:
            end = (low + high + 1) // 2
            entry.update({"content": text[offset:end], "后续还有正文": end < len(text)})
            if estimate_tokens(_encode(material)) <= available:
                low = end
            else:
                high = end - 1
        if low == offset:
            raise OrganCallError(template.organ_id, ["工作记忆摘要输入上限不足以容纳必要材料。"])
        entry.update({"content": text[offset:low], "后续还有正文": low < len(text)})
        index, offset = (index + 1, 0) if low == len(text) else (index, low)
    prompt = _encode(material)
    if activity is not None and cursor == (0, 0):
        enriched = _encode({**material, "自我轨迹": activity})
        if estimate_tokens(enriched) <= available:
            return replace(template, prompt=enriched), (index, offset), True
    return replace(template, prompt=prompt), (index, offset), False
