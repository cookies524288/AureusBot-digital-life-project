"""Record one full tool event and a redacted projection for each attempted call."""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from aureus.heartbeat.planner_tool_catalog import _TOOL_NAMES

_ACTIVITY_STATUS_LABELS: dict[str, str] = {
    "completed": "成功",
    "failed": "失败",
    "rejected": "已拒绝",
    "not_run": "未执行",
    "cancelled": "已取消",
}


def _format_activity_value(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.splitlines()).strip()
    return json.dumps(value, ensure_ascii=False)


def _format_tool_activity(
    name: str, raw_arguments: dict[str, Any], status: str, detail: str
) -> str:
    """Format a tool call with key arguments and one-line result, untruncated (D432)."""
    args_parts = [
        f"{key}={_format_activity_value(value)}"
        for key, value in raw_arguments.items()
        if key not in ("monologue", "judgment")
    ]
    call_text = f"{name}({', '.join(args_parts)})" if args_parts else name
    status_label = _ACTIVITY_STATUS_LABELS.get(status, status)
    one_line_detail = " ".join(detail.splitlines()).strip()
    if one_line_detail:
        return f"{call_text} -> {status_label}：{one_line_detail}"
    return f"{call_text} -> {status_label}"


# D440: accept flat, validated controls only. Details, nested expressions and
# identifiers supplied as free text cannot establish the original's eligibility.
_ACTIVITY_INTEGERS = frozenset(
    {
        "limit",
        "offset",
        "inbox_id",
        "card",
        "seconds",
        "days",
        "target_record_id",
        "open_loop_id",
        "note_id",
        "read_count",
        "duration_seconds",
        "followup_seconds",
        "face_id",
        "image_number",
        "times",
        "page",
    }
)
_ACTIVITY_FLAGS = frozenset(
    {
        "only_unread",
        "open_lobby",
        "is_robot",
        "include_read",
        "unlike",
        "reject_add_request",
    }
)
_ACTIVITY_ENUMS = {
    "direction": {"older", "newer", "latest"},
    "kind": {"group", "private", "all"},
    "platform": {"qq", "web", "terminal"},
    "reply_mode": {"text", "sticker", "sticker_duel", "repeat"},
    "after_reply": {"stop", "continue"},
    "action": {"add", "update", "remove", "list", "close"},
    "quote_source": {"auto", "always", "never"},
}


def _activity_projection(name: str, arguments: dict[str, Any], status: str) -> str:
    safe = {
        key: value
        for key, value in arguments.items()
        if (type(value) is int and key in _ACTIVITY_INTEGERS)
        or (type(value) is bool and key in _ACTIVITY_FLAGS)
        or (
            isinstance(value, str)
            and (
                value in _ACTIVITY_ENUMS.get(key, ())
                or (key == "task_id" and re.fullmatch(r"sa-[1-9][0-9]*", value))
            )
        )
    }
    # The dispatcher resolves tools against the catalog before recording.
    return _format_tool_activity(name if name in _TOOL_NAMES else "unknown_tool", safe, status, "")


def make_record_tool(
    record_activity: Callable[[str, str, str, str], Awaitable[None]] | None,
    tool_name: str,
    raw_args: dict[str, Any],
) -> Callable[[str, str], Awaitable[None]]:
    """Create a once-per-call activity recorder bound to the current tool invocation."""
    recorded = False

    async def _record(status: str, detail: str = "") -> None:
        nonlocal recorded
        if recorded or record_activity is None:
            return
        recorded = True
        await record_activity(
            tool_name,
            status,
            _format_tool_activity(tool_name, raw_args, status, detail),
            _activity_projection(tool_name, raw_args, status),
        )

    return _record
