"""Pack the frozen focus selection without retrieving newer material (D487, D489)."""

from collections.abc import Callable

from aureus.attention.experience import SummaryText
from aureus.attention.focus_memory import FocusContext
from aureus.attention.focus_render import memory_row
from aureus.common.token_estimate import estimate_tokens
from aureus.heartbeat.focus_media import focus_original

_PREVIEW_CHARS = 32


def _suffix(focus: FocusContext) -> tuple[int, tuple[int, ...]]:
    """Expand a protected suffix to whole admission groups."""
    protected = 0
    group = len(focus.group_sizes)
    while group and protected < focus.retain:
        group -= 1
        protected += focus.group_sizes[group]
    return len(focus.rows) - protected, focus.group_sizes[group:]


def compact_focus(focus: FocusContext, available: int) -> str:
    """Discard optional older rows before touching the protected suffix or rolling summary."""
    if not (focus.summary or focus.rows):
        return ""
    end, protected = _suffix(focus)
    selected = list(focus.rows[end:])
    required = focus.render(selected, compact=True, group_sizes=protected)
    remaining = available - estimate_tokens(required)
    if not (selected or focus.summary) and remaining < 0:
        return ""
    sizes = list(protected)
    for count in reversed(focus.group_sizes[: len(focus.group_sizes) - len(protected)]):
        if remaining <= 0:
            break
        group = focus.rows[end - count : end]
        end -= count
        cost = sum(estimate_tokens(memory_row(row, focus.timezone) + "\n") for row in group)
        if cost <= remaining:
            selected[:0] = group
            sizes.insert(0, count)
            remaining -= cost
    if len(sizes) == len(protected):
        return required
    result = focus.render(selected, compact=True, group_sizes=tuple(sizes))
    # The first row of each kind also needs a title. Drop a complete group if necessary.
    if estimate_tokens(result) > available:
        return focus.render(selected[sizes[0] :], compact=True, group_sizes=tuple(sizes[1:]))
    return result


def fragment_focus(
    focus: FocusContext, available: int, retain: Callable[[object, str], str]
) -> str:
    """Keep time and attribution on every protected row. Page bodies only at a hard limit."""
    start, protected = _suffix(focus)
    rows = list(focus.rows[start:])
    summary = focus.summary

    def render(body: str) -> FocusContext:
        return focus.render(rows, compact=True, summary=body, group_sizes=protected)

    remaining = available - estimate_tokens(render(summary))
    fragmented = False
    for index, row in enumerate(rows):
        if remaining >= 0:
            break
        content = row.get("content")
        if not isinstance(content, str) or len(content) <= _PREVIEW_CHARS:
            continue
        original = focus_original(row)
        if original is not row:
            # A partial body loses its media witness. Page the verified original instead.
            remaining += estimate_tokens(memory_row(row, focus.timezone)) - estimate_tokens(
                memory_row(original, focus.timezone)
            )
            row = rows[index] = original
            content = str(original["content"])
            if remaining >= 0 or len(content) <= _PREVIEW_CHARS:
                continue
        fragment = {
            **row,
            "content": content[:_PREVIEW_CHARS] + "…",
            "total_chars": len(content),
            "result_id": "",
        }
        saving = estimate_tokens(memory_row(row, focus.timezone)) - estimate_tokens(
            memory_row(fragment, focus.timezone)
        )
        if saving > 0:
            handle = retain(row, content)
            fragment["result_id"] = handle
            if not fragmented:
                remaining -= estimate_tokens(
                    "带 result_id 的片段可调用 read_tool_result 从 offset=0 读取完整原文。"
                )
            fragmented = True
            rows[index] = fragment
            remaining += saving - estimate_tokens(handle) - 1
    text = render(summary)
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
        text = render(summary)
    if estimate_tokens(text) > available and len(summary) > _PREVIEW_CHARS:

        def excerpt(value: str, label: str) -> str:
            if len(value) <= _PREVIEW_CHARS:
                return value
            handle = retain(value, value)
            marker = (
                f"【{label}片段，调用 read_tool_result，result_id={handle}，"
                f"offset=0 读取完整{label}】"
            )
            return f"{marker} {value[:_PREVIEW_CHARS]}…"

        if isinstance(summary, SummaryText):
            body = SummaryText(
                excerpt(summary.rolling, "摘要"),
                excerpt(summary.reflection, "反思"),
                summary.state,
                summary.identifier,
                summary.updated_at,
                summary.source_count,
            )
        else:
            body = excerpt(summary, "摘要")
        short = render(body)
        if estimate_tokens(short) < estimate_tokens(text):
            return short
    return text
