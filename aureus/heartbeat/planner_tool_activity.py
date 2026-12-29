"""Separate the private tool audit from verified first-person experience (D500)."""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from aureus.heartbeat.meme_lookup import MemeReceipt
from aureus.heartbeat.planner_arguments import is_meme_call
from aureus.heartbeat.planner_navigation import EnterPlatformConversation, LeaveConversation
from aureus.heartbeat.planner_tool_catalog import _TOOL_NAMES
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.subagent_tools import _Arguments
from aureus.heartbeat.tool_result_store import ToolReceipt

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


# These values can be copies of independently revocable originals. A valid
# request proves the operation and its controls, not the quoted material.
_SOURCE_TEXT = {
    "monologue",
    "judgment",
    "reason",
    "intent",
    "reply_reference",
    "expression_intent",
    "commit",
    "select_emoji",
    "keywords",
    "keyword",
    "query",
    "task",
    "context_hint",
    "summary",
    "url",
    "text",
    "content",
    "title",
    "topic",
    "result_id",
}


def _controls(arguments: _Arguments) -> dict[str, Any]:
    controls = arguments.model_dump(
        exclude_none=True,
        exclude_unset=True,
        exclude={
            **dict.fromkeys(_SOURCE_TEXT, True),
            # The veto belongs only to this decision, never to future working memory (D533).
            "allow_sticker_followup": True,
            "interest": {"text", "reason"},
            "resolve": {"__all__": {"reason"}},
        },
    )
    if "task_id" in controls and not re.fullmatch(r"sa-[1-9][0-9]*", controls["task_id"]):
        del controls["task_id"]
    return controls


_PLAN_REASON = {
    "stop": "选择结束规划，不发言",
    "wait": "在当前会话等一次，不发言",
    "qq_open_private_chat": "已核验成员私聊，等待切换会话",
    "robot_mark": "提交机器人身份建议，不发言",
    "enter_conversation": "选择进入会话",
    "leave_conversation": "选择退出会话",
    "start_exploration": "选择开始探索",
    "visit_qzone": "选择访问 QQ 空间",
}

_QUERIES = {
    "query_memory",
    "query_image_memory",
    "query_meme",
    "read_tool_result",
    "read_platform_history",
    "read_merged_forward",
    "tool_search",
    "subagent_status",
    "web_search",
    "web_read",
    "qzone_browse_feeds",
}


def plan_reason(name: str, plan: Plan) -> str:
    """Keep the chosen operation separate from delivery or adoption by the heartbeat."""
    return plan.reason if plan.should_reply else _PLAN_REASON[name]


type _Evidence = QQNativeResult | ToolReceipt | Plan


def _activity_projection(
    name: str,
    arguments: _Arguments | None,
    status: str,
    evidence: _Evidence | None,
) -> str:
    if name not in _TOOL_NAMES:
        name, arguments, evidence = "unknown_tool", None, None
    controls = _controls(arguments) if arguments is not None else {}
    if name == "query_image_memory":
        controls = _image_controls(controls)
    if isinstance(evidence, Plan):
        if evidence.target_record_id is not None:
            controls["target_record_id"] = evidence.target_record_id
        navigation = evidence.navigation
        if isinstance(navigation, EnterPlatformConversation):
            controls["recipient_id"] = navigation.entry.key.recipient_id
        elif isinstance(navigation, LeaveConversation):
            controls["open_lobby"] = navigation.open_lobby
        decision = "选择回复，送达结果未知" if evidence.should_reply else _PLAN_REASON[name]
        return _format_tool_activity(name, controls, "计划", decision)
    if isinstance(evidence, QQNativeResult):
        if evidence.user_id:
            controls["user_id"] = evidence.user_id
        if evidence.message_id:
            controls["message_id"] = evidence.message_id
    if evidence is not None:
        return _format_tool_activity(name, controls, evidence.status, evidence.detail or "详情未知")
    if status == "completed":
        if arguments is not None and (
            name in _QUERIES
            or controls.get("action") == "list"
            or controls.get("operation") in ("meme", "groups", "assets", "reminders")
        ):
            return _format_tool_activity(name, controls, "已查询", "详情未知")
        return _format_tool_activity(name, controls, "已调用", "结果未知")
    return _format_tool_activity(name, controls, status, "详情未知")


def _image_controls(values: dict[str, Any]) -> dict[str, Any]:
    """Never persist ephemeral handles, original content or a free-form lookup."""
    return {k: v for k, v in values.items() if k in {"mode", "include_similar", "limit"}}


class ToolRecorder(Protocol):
    """Only a typed decision or verified receipt may supply outcome details."""

    async def __call__(
        self, status: str, detail: str = "", *, evidence: _Evidence | None = None
    ) -> None:
        """Record the audit and its independent account of the operation."""
        ...


def make_record_tool(
    record_activity: Callable[[str, str, str, str], Awaitable[None]] | None,
    tool_name: str,
    raw_args: dict[str, Any],
    validated: _Arguments | None = None,
    *,
    meme_page: bool = False,
) -> ToolRecorder:
    """Create a once-per-call activity recorder bound to the current tool invocation."""
    recorded = False

    async def _record(status: str, detail: str = "", *, evidence: _Evidence | None = None) -> None:
        nonlocal recorded
        if recorded or record_activity is None:
            return
        recorded = True
        if meme_page or is_meme_call(tool_name, raw_args):
            summary = evidence.detail if isinstance(evidence, MemeReceipt) else "详情未知"
            activity = _format_tool_activity(tool_name, {}, status, summary)
            await record_activity(tool_name, status, activity, activity)
            return
        arguments = raw_args
        if tool_name == "query_image_memory":
            arguments = _image_controls(_controls(validated)) if validated else {}
        await record_activity(
            tool_name,
            status,
            _format_tool_activity(tool_name, arguments, status, detail),
            _activity_projection(tool_name, validated, status, evidence),
        )

    return _record
