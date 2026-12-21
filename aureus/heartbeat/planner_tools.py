"""有界规划工具执行循环（D103、D339）。"""

import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import date
from functools import partial
from typing import Any

from aureus.common.prompt_text import join_prompt
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.judging import planner_judgment
from aureus.heartbeat.monologue import MonologueAction
from aureus.heartbeat.open_loop_runtime import OpenLoopOperation
from aureus.heartbeat.planner_arguments import (
    INVALID_TOOL_CALLS_FEEDBACK,
    MISSING_TOOL_CALLS_FEEDBACK,
    format_semantic_feedback,
    format_validation_feedback,
    log_validation_failure,
    normalize_tool_arguments,
    validation_reason,
)
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_continuation import PlannerContinuation, _SummaryRecallChangedError
from aureus.heartbeat.planner_navigation import (
    EnterConversation,
    LeaveConversation,
    ListPlatformConversations,
    LobbyAction,
    NavigationRequest,
    ScrollPage,
)
from aureus.heartbeat.planner_slimming import (
    PlannerSlimmingConfig,
    SearchPlannerTools,
    ToolMicroCompactor,
    search_tools,
)
from aureus.heartbeat.planner_tool_catalog import (
    _MAX_ROUNDS,
    _TOOL_NAMES,
    PlannerAction,
    PlannerTool,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    PlatformAction,
    _MemoryQuery,
    _validate_tool_arguments,
    planner_tools,
    result_reader,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_history import HistoryQuery
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.qq_native_tools import QQNativeRequest
from aureus.heartbeat.round_timing import RoundTiming, RoundToolCall, ToolStatus, timing_now
from aureus.heartbeat.session_notes import NoteChange
from aureus.heartbeat.subagent_tools import (
    SubagentFinish,
    SubagentManagement,
    SubagentRejectedError,
    SubagentRequest,
    SubagentToolResult,
    SubagentWebRequest,
    _ToolArguments,
)
from aureus.heartbeat.tool_result_store import (
    HistoryToolText,
    MemoryToolText,
    ReadToolResult,
    ToolResultStore,
)
from aureus.organs import (
    OrganRequest,
    OrganResponse,
    ToolCall,
    ToolDefinition,
    ToolExchange,
    ToolResult,
)
from aureus.safety import CallRejectedError

logger = logging.getLogger(__name__)

__all__ = [
    "PlannerAction",
    "PlannerTool",
    "PlannerToolLoopConfig",
    "PlannerToolOptions",
    "PlatformAction",
    "SubagentDispatch",
    "SubagentFinish",
    "SubagentManagement",
    "SubagentRequest",
    "SubagentToolResult",
    "SubagentWebRequest",
    "_ToolArguments",
    "dispatch_planner_tools",
    "planner_tools",
]


@dataclass(frozen=True)
class SubagentDispatch[Recall]:
    """本轮委派与资料读取的回调。"""

    run: Callable[[SubagentRequest], Awaitable[SubagentToolResult[Recall]]] | None = None
    finish: Callable[[str], None] | None = None
    web: Callable[[SubagentWebRequest], Awaitable[str]] | None = None
    history_used: Callable[[], None] | None = None
    spawn: Callable[[SubagentRequest], str] | None = None
    manage: Callable[[SubagentManagement], Awaitable[str]] | None = None
    navigate: Callable[[NavigationRequest], Awaitable[str | Plan]] | None = None
    native: Callable[[QQNativeRequest], Awaitable[QQNativeResult | Plan]] | None = None
    manage_open_loops: Callable[[OpenLoopOperation], Awaitable[str]] | None = None
    record_activity: Callable[[str, str, str, str], Awaitable[None]] | None = None
    continuation: PlannerContinuation | None = None
    screen: str = ""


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


def _make_record_tool(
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


_TERMINAL_TOOLS = frozenset({"wait", "stop", "robot_mark", "finish_subagent"})


def _final_decision_calls(
    calls: tuple[ToolCall, ...],
    enabled_names: set[str],
    round_number: int,
    mark_not_run: Callable[[ToolCall, str], None],
) -> tuple[ToolCall, ...] | None:
    """D361：保留最终回复及可合并的终止动作，并为其他动作留痕。"""
    if not calls:
        logger.warning("规划器最终调用没有选择工具（可能只回了文字）：轮次=%d", round_number)
        return None
    first_call = calls[0]
    reply = next((call for call in calls if call.name == "reply"), None)
    if reply is None:
        if len(calls) > 1:
            names = ",".join(call.name for call in calls)[:200]
            logger.warning(
                "规划器最终调用返回了 %d 个工具：%s（轮次=%d）", len(calls), names, round_number
            )
            return None
        if first_call.name not in enabled_names:
            mark_not_run(first_call, "预算耗尽后的最终调用必须选择终止工具")
            return ()
        return calls
    selected = [reply]
    for call in calls:
        if call is reply:
            continue
        if call.name in {"wait", "stop"} and call.name in enabled_names:
            selected.append(call)
        else:
            mark_not_run(call, "终止工具已结束规划")
    return tuple(selected)


async def dispatch_planner_tools[Recall](
    request: OrganRequest,
    tools: tuple[PlannerTool, ...],
    call_organ: Callable[[OrganRequest], Awaitable[OrganResponse]],
    retrieve: Callable[[tuple[str, ...], int | None], Awaitable[tuple[str, Recall | None] | None]],
    *,
    actions: list[PlannerAction] | None = None,
    read_history: Callable[[HistoryQuery], Awaitable[str]] | None = None,
    chat_lookup: Callable[[ChatRequest], Awaitable[str]] | None = None,
    session_note: Callable[[NoteChange], Awaitable[str]] | None = None,
    preview_cleanup: Callable[[date], Awaitable[str]] | None = None,
    platform_call: Callable[[PlatformAction], Awaitable[str]] | None = None,
    still_authorized: Callable[[], bool] | None = None,
    subagent_dispatch: SubagentDispatch[Recall] | None = None,
    summarize_reply: bool = True,
    loop_config: PlannerToolLoopConfig | None = None,
    tool_timing: RoundTiming | None = None,
    slimming: PlannerSlimmingConfig | None = None,
    context_budget: PlannerBudget | None = None,
    prepare_request: Callable[[OrganRequest], Awaitable[OrganRequest]] | None = None,
    with_monologue: bool = True,
    record_monologue: Callable[[MonologueAction, str], Awaitable[int | None]] | None = None,
) -> tuple[Plan | None, tuple[Recall, ...] | None]:
    """按声明顺序执行有界工具调用，结果通过请求历史回填。"""
    subagent_dispatch = subagent_dispatch or SubagentDispatch()
    continuation = subagent_dispatch.continuation
    if continuation and continuation.terminal_wait is not None:
        return Plan(
            False, "", None, "前一窗口已选择结束或等待", wait_seconds=continuation.terminal_wait
        ), None
    by_name = {tool.name: tool for tool in tools}
    legacy_mode = loop_config is None
    loop_config = loop_config or PlannerToolLoopConfig(
        max_rounds=_MAX_ROUNDS,
        max_calls_per_round=1,
        max_total_calls=_MAX_ROUNDS,
        duplicate_call_limit=1,
        max_error_retries=0,
    )
    tool_time_used = continuation.tool_seconds if continuation else 0.0

    def budget_expired() -> bool:
        return loop_config.budget_seconds > 0 and tool_time_used >= loop_config.budget_seconds

    store = ToolResultStore(slimming.preview_chars) if slimming is not None else None
    if continuation and continuation.result_store is not None:
        store = continuation.result_store
    compactor = ToolMicroCompactor(slimming) if slimming is not None else None
    with_judgment = loop_config.with_judgment
    visible = {
        tool.name: tool.definition(with_monologue=with_monologue, with_judgment=with_judgment)
        for tool in tools
        if not (slimming and slimming.deferred_tools and tool.deferred)
    }

    def enable_reader() -> tuple[ToolDefinition, ...]:
        if "read_tool_result" not in visible:
            reader = result_reader()
            by_name[reader.name] = reader
            visible[reader.name] = reader.definition(with_monologue=with_monologue)
        return tuple(visible.values())

    if store and store.has_results and context_budget:
        enable_reader()
    request = replace(request, tools=tuple(visible.values()))
    if continuation and continuation.history:
        request = replace(request, tool_history=continuation.at_screen(subagent_dispatch.screen))

    recalled_results: list[Recall] = []
    evidence = [] if actions is None else actions
    seen_calls: Counter[tuple[str, str]] = Counter()
    if continuation:
        seen_calls.update(dict(continuation.call_counts))
    used_call_ids = {
        call.call_id for exchange in request.tool_history for call in exchange.calls if call.call_id
    }
    if continuation:
        used_call_ids.update(continuation.used_ids)
    total_calls = continuation.calls if continuation else 0
    error_retries = continuation.retries if continuation else 0

    def canonical_call(name: str, arguments: Any) -> tuple[str, str]:
        return (
            name,
            json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )

    def mark_not_run(call: Any, reason: str) -> None:
        if tool_timing is not None:
            tool_timing.skip_tool(call.name if call.name in _TOOL_NAMES else "unknown_tool", reason)
        evidence.append(
            PlannerAction(
                call.name if call.name in _TOOL_NAMES else "unknown_tool", "not_run", reason
            )
        )

    def mark_invalid_calls(calls: tuple[Any, ...]) -> None:
        evidence.extend(
            PlannerAction(c.name if c.name in _TOOL_NAMES else "unknown_tool", "requested")
            for c in calls
        )
        evidence.append(PlannerAction("planner", "rejected", "工具请求无效或不止一个，未执行"))

    def finish_entry(entry: RoundToolCall | None, status: ToolStatus, reason: str = "") -> None:
        if entry is not None and tool_timing is not None:
            tool_timing.finish_tool(entry, status=status, reason=reason)

    def record_tool_status(
        action_name: str, finish_fn: Callable[..., None], status: ToolStatus, reason: str
    ) -> None:
        finish_fn(status, reason)
        evidence.append(PlannerAction(action_name, status, reason))

    def retry_rejected(
        action_name: str,
        reason: str,
        feedback: str,
        finish_fn: Callable[..., None],
        tool_call: Any,
        q_calls: list[Any],
        q_results: list[ToolResult],
        *,
        count_call: bool = True,
        final_reason: str | None = None,
    ) -> bool:
        nonlocal error_retries, total_calls
        if error_retries >= loop_config.max_error_retries:
            record_tool_status(
                action_name, finish_fn, "rejected", reason if final_reason is None else final_reason
            )
            return False
        error_retries += 1
        if count_call:
            used_call_ids.add(tool_call.call_id)
            total_calls += 1
        record_tool_status(action_name, finish_fn, "rejected", reason)
        q_calls.append(tool_call)
        q_results.append(ToolResult(tool_call.call_id, feedback))
        return True

    async def dispatch_round(
        round_number: int,
    ) -> tuple[Plan | None, tuple[Recall, ...] | None] | None:
        """Return None to continue, (None, None) to stop without a plan, or the final result.

        The request, call and retry counts, tool time and reply policy span all rounds.
        """
        nonlocal request, total_calls, tool_time_used, summarize_reply, error_retries
        final_call = budget_expired()
        if final_call:
            evidence.append(PlannerAction("planner", "not_run", "工具时间预算已用完"))
            terminal_names = _TERMINAL_TOOLS | {"reply"}
            request = replace(
                request,
                tools=tuple(tool for tool in request.tools if tool.name in terminal_names),
                prompt=join_prompt(
                    [
                        request.prompt,
                        "工具时间预算已用完，请立即在 reply/wait/stop 中选择，不要再查询。",
                    ],
                    "\n",
                ),
            )
        elif round_number >= loop_config.max_rounds or total_calls >= loop_config.max_total_calls:
            return None, None
        if still_authorized is not None and not still_authorized():
            evidence.append(PlannerAction("planner", "rejected", "会话已被抢占或失去读取权限"))
            return None, None
        try:
            current = await prepare_request(request) if prepare_request else request
            if context_budget:
                current = context_budget.fit(current, store, None if final_call else enable_reader)
            response = await call_organ(current)
        except _SummaryRecallChangedError as error:
            evidence.append(PlannerAction("planner", "rejected", str(error)))
            raise
        except CallRejectedError:
            evidence.append(PlannerAction("planner", "rejected", "安全网关拒绝规划调用"))
            if final_call:
                return None, None
            raise
        except Exception:
            evidence.append(PlannerAction("planner", "failed", "规划调用失败"))
            if final_call:
                return None, None
            raise
        calls = response.tool_calls
        if still_authorized is not None and not still_authorized():
            evidence.append(PlannerAction("planner", "rejected", "会话已被抢占或失去读取权限"))
            return None, None
        if response.metadata.get("tool_calls_invalid"):
            logger.warning(
                "规划器工具调用无效：轮次=%d 最终调用=%s 已重试=%d",
                round_number,
                final_call,
                error_retries,
            )
            if (
                not final_call
                and not legacy_mode
                and error_retries < loop_config.max_error_retries
                and round_number + 1 < loop_config.max_rounds
            ):
                error_retries += 1
                evidence.append(PlannerAction("planner", "rejected", "工具请求无效，正在重试"))
                if INVALID_TOOL_CALLS_FEEDBACK not in request.prompt:
                    request = replace(
                        request,
                        prompt=join_prompt([request.prompt, INVALID_TOOL_CALLS_FEEDBACK], ""),
                    )
                return None
            mark_invalid_calls(calls)
            return None, None
        if final_call:
            enabled_names = {tool.name for tool in request.tools}
            final_calls = _final_decision_calls(calls, enabled_names, round_number, mark_not_run)
            if final_calls is None:
                mark_invalid_calls(calls)
                return None, None
            if not final_calls:
                return None, None
            calls = final_calls
        if legacy_mode and len(calls) > 1:
            mark_invalid_calls(calls)
            return None, None
        if not calls:
            if (
                not final_call
                and not legacy_mode
                and error_retries < loop_config.max_error_retries
                and round_number + 1 < loop_config.max_rounds
            ):
                error_retries += 1
                evidence.append(PlannerAction("planner", "rejected", "没有选择工具，正在重试"))
                if MISSING_TOOL_CALLS_FEEDBACK not in request.prompt:
                    request = replace(
                        request,
                        prompt=join_prompt([request.prompt, MISSING_TOOL_CALLS_FEEDBACK], ""),
                    )
                return None
            evidence.append(PlannerAction("planner", "not_run", "没有选择工具"))
            return None, None
        if not final_call and total_calls >= loop_config.max_total_calls:
            for call in calls:
                mark_not_run(call, "已达到工具总调用上限")
            evidence.append(PlannerAction("planner", "not_run", "规划工具循环达到总调用上限"))
            return None, None
        selected = calls[: loop_config.max_calls_per_round]
        for call in calls[loop_config.max_calls_per_round :]:
            mark_not_run(call, "超过单轮工具调用上限")
        remaining = loop_config.max_total_calls - total_calls
        if not final_call and len(selected) > remaining:
            for call in selected[remaining:]:
                mark_not_run(call, "已达到工具总调用上限")
            selected = selected[:remaining]
        if not legacy_mode:
            has_reply = any(call.name == "reply" for call in selected)
            has_lobby_action = any(
                call.name in ("start_exploration", "visit_qzone") for call in selected
            )
            terminal_order = (
                {"reply": 1, "wait": 2}
                if has_reply
                else {"start_exploration": 1, "visit_qzone": 1}
                if has_lobby_action
                else {}
            )
            selected = tuple(
                sorted(
                    selected,
                    key=lambda call: terminal_order.get(
                        call.name, 3 if call.name in _TERMINAL_TOOLS else 0
                    ),
                )
            )

        query_calls: list[Any] = []
        query_results: list[ToolResult] = []
        stop_after_queries = False
        reply_plan: Plan | None = None

        for index, call in enumerate(selected):
            # Never echo this private suggestion in validation retries or continuations.
            report = None
            if isinstance(call.arguments, dict) and "judgment" in call.arguments:
                arguments_without_report = call.arguments.copy()
                report = arguments_without_report.pop("judgment")
                call = replace(call, arguments=arguments_without_report)
            if not final_call and budget_expired():
                for pending_call in selected[index:]:
                    mark_not_run(pending_call, "工具时间预算已用完")
                break
            name = call.name if call.name in _TOOL_NAMES else "unknown_tool"
            if final_call and call.name not in {tool.name for tool in request.tools}:
                mark_not_run(call, "预算耗尽后的最终调用只允许终止工具")
                stop_after_queries = True
                break
            if reply_plan is not None and name not in ("wait", "stop"):
                mark_not_run(call, "终止工具已结束规划")
                continue
            if still_authorized is not None and not still_authorized():
                mark_not_run(call, "会话已被抢占或失去读取权限")
                stop_after_queries = True
                break
            requested = PlannerAction(name, "requested")
            evidence.append(requested)
            tool_entry = tool_timing.begin_tool(name) if tool_timing is not None else None
            finish_tool = partial(finish_entry, tool_entry)

            tool = by_name.get(call.name)
            if tool is None or not call.call_id or call.call_id in used_call_ids:
                reason = "工具未启用或调用编号无效"
                can_retry = (
                    not final_call
                    and tool is None
                    and bool(call.call_id)
                    and call.call_id not in used_call_ids
                )
                if can_retry and retry_rejected(
                    name,
                    reason,
                    "该工具当前未启用，请仅使用已声明工具或调用 stop 结束本轮。",
                    finish_tool,
                    call,
                    query_calls,
                    query_results,
                ):
                    continue
                if not can_retry:
                    record_tool_status(name, finish_tool, "rejected", reason)
                stop_after_queries = True
                break
            arguments_data: Any = call.arguments
            if isinstance(arguments_data, dict):
                arguments_data = normalize_tool_arguments(call.name, arguments_data)
            call_key = canonical_call(
                call.name,
                {k: v for k, v in arguments_data.items() if k != "monologue"}
                if isinstance(arguments_data, dict)
                else arguments_data,
            )
            arguments, validation_error = _validate_tool_arguments(tool, arguments_data)
            if validation_error is not None or arguments is None:
                assert validation_error is not None
                reason = validation_reason(validation_error)
                log_validation_failure(name, validation_error)
                deferred_hidden = tool.deferred and name not in visible
                feedback = format_validation_feedback(
                    name, validation_error, deferred_hidden=deferred_hidden
                )
                action_reason = feedback if deferred_hidden else reason
                if retry_rejected(
                    name,
                    action_reason,
                    feedback,
                    finish_tool,
                    call,
                    query_calls,
                    query_results,
                    final_reason=reason,
                ):
                    continue
                stop_after_queries = True
                break
            if seen_calls[call_key] >= loop_config.duplicate_call_limit:
                record_tool_status(name, finish_tool, "rejected", "重复工具调用超过上限")
                stop_after_queries = True
                break
            seen_calls[call_key] += 1
            used_call_ids.add(call.call_id)
            if not final_call:
                total_calls += 1
            result = tool.handle(arguments)
            if result is None:
                seen_calls[call_key] -= 1
                if seen_calls[call_key] == 0:
                    del seen_calls[call_key]
                if retry_rejected(
                    name,
                    "工具参数不能形成有效建议",
                    format_semantic_feedback(name),
                    finish_tool,
                    call,
                    query_calls,
                    query_results,
                    count_call=False,
                ):
                    continue
                stop_after_queries = True
                break
            tool_started = (
                timing_now() if loop_config.budget_seconds > 0 and not final_call else None
            )
            tool_timeout = (
                asyncio.timeout(loop_config.budget_seconds - tool_time_used)
                if tool_started is not None
                else None
            )
            _record_tool = _make_record_tool(
                subagent_dispatch.record_activity,
                name,
                arguments_data if isinstance(arguments_data, dict) else {},
            )

            try:
                async with tool_timeout if tool_timeout is not None else nullcontext():
                    if isinstance(
                        result,
                        (
                            EnterConversation,
                            LeaveConversation,
                            ListPlatformConversations,
                            ScrollPage,
                            LobbyAction,
                        ),
                    ):
                        assert subagent_dispatch.navigate is not None
                        navigation = await subagent_dispatch.navigate(result)
                        if still_authorized is not None and not still_authorized():
                            record_tool_status(name, finish_tool, "rejected", "会话权限已变化")
                            await _record_tool("rejected", "会话权限已变化")
                            stop_after_queries = True
                            break
                        if isinstance(navigation, str):
                            record_tool_status(
                                name, finish_tool, "completed", "已返回会话目录或验证结果"
                            )
                            detail = navigation
                            if isinstance(navigation, HistoryToolText):
                                detail = (
                                    "已查看会话目录"
                                    if isinstance(result, ListPlatformConversations)
                                    else "已查看会话页面"
                                )
                            await _record_tool("completed", detail)
                            query_calls.append(call)
                            query_results.append(ToolResult(call.call_id, navigation))
                            continue
                        result = navigation
                    if isinstance(result, SubagentFinish) and subagent_dispatch.finish is not None:
                        subagent_dispatch.finish(result.summary)
                        record_tool_status(name, finish_tool, "completed", "子代理完成")
                        await _record_tool("completed", result.summary)
                        return None, tuple(recalled_results) if recalled_results else None
                    if (
                        record_monologue is not None
                        and result is not None
                        and isinstance(arguments, _ToolArguments)
                        and arguments.monologue is not None
                    ):
                        action_kind: MonologueAction = "tool"
                        if call.name in ("reply", "wait", "stop"):
                            action_kind = call.name
                        event_id = await record_monologue(action_kind, arguments.monologue)
                        if isinstance(result, Plan) and action_kind == "reply":
                            result = replace(result, monologue_event_id=event_id)
                        if still_authorized is not None and not still_authorized():
                            record_tool_status(
                                name, finish_tool, "rejected", "会话已被抢占或失去读取权限"
                            )
                            await _record_tool("rejected", "会话已被抢占或失去读取权限")
                            stop_after_queries = True
                            break
                    if isinstance(result, QQNativeRequest):
                        native = subagent_dispatch.native
                        result = (
                            await native(result)
                            if native is not None
                            else QQNativeResult("rejected", "当前会话没有 QQ 原生工具权限。")
                        )
                        if still_authorized is not None and not still_authorized():
                            record_tool_status(
                                name, finish_tool, "rejected", "会话已被抢占或失去读取权限"
                            )
                            await _record_tool("rejected", "会话已被抢占或失去读取权限")
                            stop_after_queries = True
                            break
                        if isinstance(result, QQNativeResult):
                            reason = "" if result.status == "completed" else result.detail
                            record_tool_status(name, finish_tool, result.status, reason)
                            await _record_tool(result.status, result.detail)
                            if name == "qq_recall" and result.status == "completed":
                                for pending_call in selected[index + 1 :]:
                                    mark_not_run(pending_call, "撤回已确认，本轮上下文已失效")
                                return None, None
                            query_calls.append(call)
                            query_results.append(ToolResult(call.call_id, result.detail))
                            continue
                    if isinstance(result, Plan):
                        if with_judgment and tool.accepts_judgment and report is not None:
                            result = replace(result, judgment=planner_judgment(report))
                        reason = (
                            result.reason
                            if result.should_reply
                            else {
                                "stop": "选择结束规划，不发言",
                                "wait": "在当前会话等一次，不发言",
                                "qq_open_private_chat": "已核验成员私聊，等待切换会话",
                                "robot_mark": "提交机器人身份建议，不发言",
                                "enter_conversation": "选择进入会话",
                                "leave_conversation": "选择退出会话",
                                "start_exploration": "选择开始探索",
                                "visit_qzone": "选择访问 QQ 空间",
                            }[name]
                        )
                        if name == "reply" and not summarize_reply:
                            finish_tool("completed")
                            evidence.append(
                                PlannerAction(
                                    name,
                                    "completed",
                                    "已选择回复",
                                    duration_ms=tool_entry.duration_ms if tool_entry else None,
                                )
                            )
                            await _record_tool("completed", "已选择回复")
                        else:
                            finish_tool("completed")
                            evidence.append(
                                PlannerAction(
                                    name,
                                    "completed",
                                    reason,
                                    duration_ms=tool_entry.duration_ms if tool_entry else None,
                                )
                            )
                            await _record_tool("completed", reason)
                        later_calls = selected[index + 1 :]
                        if continuation is not None and name not in _TERMINAL_TOOLS:
                            query_calls.append(call)
                            query_results.append(ToolResult(call.call_id, reason))
                            exchange = ToolExchange(tuple(query_calls), tuple(query_results))
                            result = replace(
                                result,
                                continuation=PlannerContinuation(
                                    (*request.tool_history, exchange),
                                    round_number + 1,
                                    total_calls,
                                    error_retries,
                                    frozenset(used_call_ids),
                                    store,
                                    tuple(seen_calls.items()),
                                    remembered=continuation.remembered,
                                    queries=continuation.queries,
                                ),
                            )
                        if (
                            not legacy_mode
                            and (name == "reply" or (continuation and name not in _TERMINAL_TOOLS))
                            and any(
                                later.name == "wait"
                                or ((continuation or final_call) and later.name == "stop")
                                for later in later_calls
                            )
                        ):
                            reply_plan = result
                            continue
                        if reply_plan is not None:
                            carry = reply_plan.continuation
                            result = replace(
                                reply_plan,
                                continuation=(
                                    replace(carry, terminal_wait=result.wait_seconds)
                                    if carry and not reply_plan.should_reply
                                    else None
                                ),
                                wait_seconds=max(reply_plan.wait_seconds, result.wait_seconds),
                                followup_seconds=0,
                                stay_in_conversation=(
                                    True
                                    if name == "wait" and loop_config.stay_in_conversation
                                    else reply_plan.stay_in_conversation
                                ),
                            )
                        for later in later_calls:
                            mark_not_run(later, "当前窗口的动作已交给心跳执行")
                        return result, tuple(recalled_results) if recalled_results else None
                    if legacy_mode and round_number + 1 == _MAX_ROUNDS:
                        record_tool_status(name, finish_tool, "not_run", "本轮已达到查询上限")
                        break
                    try:
                        if isinstance(result, SubagentRequest):
                            if subagent_dispatch.spawn is not None:
                                fetched = (subagent_dispatch.spawn(result), None)
                            elif subagent_dispatch.run is None:
                                fetched = None
                            else:
                                subagent = await subagent_dispatch.run(result)
                                authorized = still_authorized is None or still_authorized()
                                if subagent.used_history:
                                    summarize_reply = False
                                    if subagent_dispatch.history_used is not None:
                                        subagent_dispatch.history_used()
                                if authorized and subagent.status == "completed":
                                    recalled_results.extend(subagent.recalled)
                                status: ToolStatus = (
                                    "failed" if subagent.status == "timeout" else subagent.status
                                )
                                reason = f"子代理状态 {subagent.status}"
                                finish_tool(status, reason)
                                evidence.append(
                                    PlannerAction(
                                        name,
                                        status,
                                        reason,
                                        duration_ms=tool_entry.duration_ms if tool_entry else None,
                                    )
                                )
                                detail = (
                                    reason
                                    if isinstance(subagent.summary, HistoryToolText)
                                    else f"{reason}：{subagent.summary}"
                                )
                                await _record_tool(status, detail)
                                if not authorized:
                                    stop_after_queries = True
                                    break
                                query_calls.append(call)
                                query_results.append(
                                    ToolResult(
                                        call.call_id,
                                        json.dumps(
                                            {
                                                "status": subagent.status,
                                                "summary": subagent.summary,
                                            },
                                            ensure_ascii=False,
                                        ),
                                    )
                                )
                                continue
                        elif isinstance(result, SubagentManagement):
                            fetched = (
                                (await subagent_dispatch.manage(result), None)
                                if subagent_dispatch.manage
                                else None
                            )
                        elif isinstance(result, SubagentWebRequest):
                            fetched = (
                                (await subagent_dispatch.web(result), None)
                                if subagent_dispatch.web
                                else None
                            )
                        elif isinstance(result, SearchPlannerTools):
                            found = search_tools(tools, result)
                            visible.update(
                                (
                                    m.name,
                                    m.definition(
                                        with_monologue=with_monologue, with_judgment=with_judgment
                                    ),
                                )
                                for m in found
                                if m.name not in visible
                            )
                            summary = "；".join(f"{m.name}：{m.brief}" for m in found)
                            fetched = (summary if found else "没有匹配的低频工具。", None)
                        elif isinstance(result, ReadToolResult):
                            assert store is not None
                            fetched = (store.read(result, call_id=call.call_id), None)
                        elif isinstance(result, OpenLoopOperation):
                            operate = subagent_dispatch.manage_open_loops
                            fetched = (await operate(result), None) if operate is not None else None
                        elif isinstance(result, NoteChange):
                            fetched = (await session_note(result), None) if session_note else None
                        elif isinstance(result, PlatformAction):
                            fetched = (await platform_call(result), None) if platform_call else None
                        elif isinstance(result, ChatRequest):
                            fetched = (await chat_lookup(result), None) if chat_lookup else None
                        elif isinstance(result, HistoryQuery):
                            fetched = (
                                (HistoryToolText(await read_history(result)), None)
                                if read_history
                                else None
                            )
                        elif isinstance(result, date):
                            fetched = (
                                (await preview_cleanup(result), None) if preview_cleanup else None
                            )
                        else:
                            assert isinstance(result, _MemoryQuery)
                            fetched = await retrieve(result.keywords, result.limit)
                    except SubagentRejectedError as error:
                        reason = str(error)
                        record_tool_status(name, finish_tool, "rejected", reason)
                        await _record_tool("rejected", reason)
                        query_calls.append(call)
                        query_results.append(
                            ToolResult(
                                call.call_id,
                                json.dumps(
                                    {"status": "rejected", "detail": reason}, ensure_ascii=False
                                ),
                            )
                        )
                        continue
                    except CallRejectedError as error:
                        record_tool_status(name, finish_tool, "rejected", "安全网关拒绝查询")
                        await _record_tool("rejected", str(error) or "安全网关拒绝查询")
                        raise
                    except _SummaryRecallChangedError as error:
                        reason = str(error)
                        record_tool_status(name, finish_tool, "rejected", reason)
                        await _record_tool("rejected", reason)
                        raise
                    except Exception as error:
                        record_tool_status(name, finish_tool, "failed", "查询失败")
                        await _record_tool("failed", str(error) or type(error).__name__)
                        raise
            except asyncio.CancelledError:
                # The timeout context converts its own cancellation to TimeoutError. A tool
                # interrupted while writing its activity already has a terminal action.
                if evidence[-1] is requested:
                    record_tool_status(name, finish_tool, "cancelled", "")
                    await _record_tool("cancelled", "工具执行被取消")
                raise
            except TimeoutError:
                if tool_timeout is None or not tool_timeout.expired():
                    raise
                settled = evidence[-1] is not requested
                if not settled:
                    record_tool_status(name, finish_tool, "failed", "工具时间预算已用完")
                for pending_call in selected[index + 1 :]:
                    mark_not_run(pending_call, "工具时间预算已用完")
                if settled:
                    # Do not repeat a settled action when recording it exhausted the budget.
                    evidence.append(PlannerAction("planner", "failed", "记录工具结果时预算已用完"))
                    return None, None
                await _record_tool("failed", "工具时间预算已用完")
                break
            finally:
                if tool_started is not None:
                    tool_time_used += timing_now() - tool_started
            if fetched is None:
                record_tool_status(name, finish_tool, "failed", "没有取得查询结果")
                await _record_tool("failed", "没有取得查询结果")
                stop_after_queries = True
                break
            if still_authorized is not None and not still_authorized():
                reason = "会话已被抢占或失去读取权限，丢弃查询结果"
                record_tool_status(name, finish_tool, "rejected", reason)
                await _record_tool("rejected", reason)
                stop_after_queries = True
                break
            finish_tool("completed")
            outcome_text = "已查询，结果已交给规划器"
            evidence.append(
                PlannerAction(
                    name,
                    "completed",
                    outcome_text,
                    duration_ms=tool_entry.duration_ms if tool_entry else None,
                )
            )
            if isinstance(result, (HistoryQuery, ChatRequest)):
                summarize_reply = False
                if subagent_dispatch.history_used is not None:
                    subagent_dispatch.history_used()
            content, recall_result = fetched
            # A persistent copy of a revocable result would bypass later checks (D99, D433).
            detail = (
                outcome_text if isinstance(content, (HistoryToolText, MemoryToolText)) else content
            )
            await _record_tool("completed", detail)
            if recall_result is not None:
                recalled_results.append(recall_result)
            query_calls.append(call)
            if (
                store is not None
                and "read_tool_result" in visible
                and not isinstance(result, ReadToolResult)
            ):
                content = store.preview(call.call_id, content)
            query_results.append(ToolResult(call.call_id, content))

        if reply_plan is not None and (still_authorized is None or still_authorized()):
            return reply_plan, tuple(recalled_results) if recalled_results else None
        if query_calls:
            history = (
                *request.tool_history,
                ToolExchange(tuple(query_calls), tuple(query_results)),
            )
            if compactor is not None and store is not None:
                history = compactor.compact(history, store)
            request = replace(request, tools=tuple(visible.values()), tool_history=history)
        if stop_after_queries or final_call:
            return None, None
        if budget_expired():
            return None
        if total_calls >= loop_config.max_total_calls:
            evidence.append(PlannerAction("planner", "not_run", "规划工具循环达到调用上限"))
            return None, None
        if round_number + 1 >= loop_config.max_rounds:
            evidence.append(PlannerAction("planner", "not_run", "规划工具循环达到轮数上限"))
            return None, None
        return None

    start_round = continuation.rounds if continuation else 0
    for round_number in range(start_round, loop_config.max_rounds + 1):
        outcome = await dispatch_round(round_number)
        if outcome is not None:
            # The final handler (including navigation) is timed in its finally clause.
            plan, recalled = outcome
            if plan is not None and plan.continuation is not None:
                carry = replace(plan.continuation, tool_seconds=tool_time_used)
                return replace(plan, continuation=carry), recalled
            return outcome
    return None, None
