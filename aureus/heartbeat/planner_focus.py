"""Pack the frozen focus selection without retrieving newer material (D487, D489)."""

import json
from collections.abc import Callable, Sequence

from aureus.attention.focus_memory import SHARED_MEMORY_NOTE, FocusContext
from aureus.common.token_estimate import estimate_tokens

_PREVIEW_CHARS = 32


def _render(
    total: int, rows: Sequence[dict[str, object]], summary: str, *, fragments: bool = False
) -> str:
    payload: dict[str, object] = {"精选消息": rows}
    if omitted := total - len(rows):
        payload["略去精选消息数"] = omitted
    if rows or summary:
        payload["提示"] = "【短期记忆】" + SHARED_MEMORY_NOTE
    if fragments:
        payload["片段说明"] = (
            "带 result_id 的消息仅显示片段，调用 read_tool_result 从 offset=0 读取完整原文。"
        )
    text = json.dumps(payload, ensure_ascii=False)
    return (f"【中期记忆】{summary}\n" if summary else "") + text


def compact_focus(focus: FocusContext, available: int) -> str:
    """Discard optional older rows before touching the protected suffix or rolling summary."""
    rows = focus.rows
    protected = min(len(rows), focus.retain)
    if not (focus.summary or rows):
        return ""
    selected = list(rows[len(rows) - protected :])
    required = _render(len(rows), selected, focus.summary)
    remaining = available - estimate_tokens(required)
    if not (selected or focus.summary):
        if remaining < 0:
            return ""
        remaining -= estimate_tokens(json.dumps({"提示": SHARED_MEMORY_NOTE}, ensure_ascii=False))
    older: list[dict[str, object]] = []
    start = 0
    boundaries: list[tuple[int, int]] = []
    for count in focus.group_sizes:
        end = start + count
        if end > len(rows) - protected:
            break
        boundaries.append((start, end))
        start = end
    for start, end in reversed(boundaries):
        if remaining <= 0:
            break
        group = rows[start:end]
        cost = sum(estimate_tokens(json.dumps(row, ensure_ascii=False) + ", ") for row in group)
        if cost <= remaining:
            older[:0] = group
            remaining -= cost
    if older:
        required = _render(len(rows), [*older, *selected], focus.summary)
    return FocusContext(required, [*older, *selected], summary=focus.summary, retain=focus.retain)


def fragment_focus(
    focus: FocusContext, available: int, retain: Callable[[object, str], str]
) -> str:
    """Keep time and attribution on every protected row. Page bodies only at a hard limit."""
    rows = list(focus.rows[max(0, len(focus.rows) - focus.retain) :])
    summary = focus.summary
    total = len(focus.rows)
    remaining = available - estimate_tokens(_render(total, rows, summary, fragments=True))
    fragmented = False
    for index, row in enumerate(rows):
        if remaining >= 0:
            break
        content = row.get("content")
        if not isinstance(content, str) or len(content) <= _PREVIEW_CHARS:
            continue
        fragment = {
            **row,
            "content": content[:_PREVIEW_CHARS] + "…",
            "total_chars": len(content),
            "result_id": "",
        }
        saving = estimate_tokens(json.dumps(row, ensure_ascii=False)) - estimate_tokens(
            json.dumps(fragment, ensure_ascii=False)
        )
        if saving > 0:
            handle = retain(row, content)
            fragment["result_id"] = handle
            fragmented = True
            rows[index] = fragment
            remaining += saving - estimate_tokens(handle) - 1
    text = _render(total, rows, summary, fragments=fragmented)
    excess = estimate_tokens(text) - available
    if excess > 0 and fragmented:
        # A fixed preview multiplied by the retention count can itself exceed the allowance.
        for index, row in enumerate(rows):
            if excess <= 0:
                break
            if "result_id" not in row:
                continue
            preview = str(row["content"])
            shorter = preview[:1] + "…"
            rows[index] = {**row, "content": shorter}
            excess -= estimate_tokens(preview) - estimate_tokens(shorter) - 1
        text = _render(total, rows, summary, fragments=True)
    if estimate_tokens(text) > available and len(summary) > _PREVIEW_CHARS:
        handle = retain(focus.summary, summary)
        marker = f"【摘要片段，调用 read_tool_result，result_id={handle}，offset=0 读取完整摘要】"
        short = _render(total, rows, f"{marker}\n{summary[:_PREVIEW_CHARS]}…", fragments=fragmented)
        if estimate_tokens(short) < estimate_tokens(text):
            return FocusContext(short, rows, retain=len(rows))
    return FocusContext(text, rows, retain=len(rows))
