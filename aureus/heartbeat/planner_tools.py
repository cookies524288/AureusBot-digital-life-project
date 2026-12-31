"""有界规划工具执行循环（D103、D339）。"""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import Any

from aureus.common.prompt_text import join_prompt
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.judging import planner_judgment
from aureus.heartbeat.meme_lookup import MemeReceipt
from aureus.heartbeat.memory_query import MemoryQueryRejectedError
from aureus.heartbeat.monologue import MonologueAction
from aureus.heartbeat.planner_arguments import (
    INVALID_TOOL_CALLS_FEEDBACK,
    MISSING_TOOL_CALLS_FEEDBACK,
    format_semantic_feedback,
    format_validation_feedback,
    is_meme_call,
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
    ScrollPage,
)
from aureus.heartbeat.planner_slimming import (
    PlannerSlimmingConfig,
    ToolMicroCompactor,
)
from aureus.heartbeat.planner_tool_activity import make_record_tool, plan_reason
from aureus.heartbeat.planner_tool_batch import _Attempt, _Batch, _Fetched, _Prepared
from aureus.heartbeat.planner_tool_catalog import (
    _MAX_ROUNDS,
    _TOOL_NAMES,
    PlannerAction,
    PlannerTool,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    PlatformAction,
    _validate_tool_arguments,
    planner_tools,
    result_reader,
)
from aureus.heartbeat.planner_tool_queries import PlannerOperations, SubagentDispatch, execute_query
from aureus.heartbeat.planner_tool_selection import TERMINAL_TOOLS, select_calls
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_history import ForwardFailure, HistoryQuery
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.qq_native_tools import QQNativeRequest
from aureus.heartbeat.round_timing import RoundTiming, ToolStatus, timing_now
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
    MemeToolText,
    MemoryToolText,
    ReadToolResult,
    ToolReceipt,
    ToolResultStore,
)
from aureus.organs import (
    OrganRequest,
    OrganResponse,
    ToolCall,
    ToolDefinition,
)
from aureus.safety import CallRejectedError

logger = logging.getLogger(__name__)

__all__ = [
    "PlannerAction",
    "PlannerExecutionPolicy",
    "PlannerOperations",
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


@dataclass(frozen=True, kw_only=True)
class PlannerExecutionPolicy:
    """Loop limits, request fitting and narration rules for this invocation."""

    loop_config: PlannerToolLoopConfig | None = None
    slimming: PlannerSlimmingConfig | None = None
    context_budget: PlannerBudget | None = None
    with_monologue: bool = True
    summarize_reply: bool = True
    must_reply: bool = False


async def dispatch_planner_tools[Recall](
    request: OrganRequest,
    tools: tuple[PlannerTool, ...],
    call_organ: Callable[[OrganRequest], Awaitable[OrganResponse]],
    operations: PlannerOperations[Recall],
    *,
    policy: PlannerExecutionPolicy = PlannerExecutionPolicy(),
    actions: list[PlannerAction] | None = None,
    still_authorized: Callable[[], bool] | None = None,
    subagent_dispatch: SubagentDispatch[Recall] | None = None,
    tool_timing: RoundTiming | None = None,
    prepare_request: Callable[[OrganRequest], Awaitable[OrganRequest]] | None = None,
    record_monologue: Callable[[MonologueAction, str], Awaitable[int | None]] | None = None,
) -> tuple[Plan | None, tuple[Recall, ...] | None]:
    """按声明顺序执行有界工具调用，结果通过请求历史回填。"""
    subagent_dispatch = subagent_dispatch or SubagentDispatch()
    continuation = subagent_dispatch.continuation
    if continuation and continuation.terminal_wait is not None:
        return Plan(
            False, "", None, "前一窗口已选择结束或等待", wait_seconds=continuation.terminal_wait
        ), None
    loop = _ToolLoop(
        request,
        tools,
        operations,
        policy,
        actions,
        still_authorized,
        subagent_dispatch,
        tool_timing,
        record_monologue,
    )
    start_round = continuation.rounds if continuation else 0
    last_round = loop.config.max_rounds
    if loop.reviewing_reply:
        # 等待投递期间可能调低上限，仍需一次有界的结束判断。
        last_round = max(start_round, last_round)
    for number in range(start_round, last_round + 1):
        outcome = await loop.dispatch_round(number, call_organ, prepare_request)
        if outcome is None:
            continue
        plan, recalled = outcome
        if plan is not None and plan.continuation is not None:
            # Capture time only once the final handler's finally clause has run.
            if plan.reply_mode != "text" and plan.after_reply == "continue" and loop._expired():
                return replace(plan, after_reply="stop", continuation=None), recalled
            carry = replace(plan.continuation, tool_seconds=loop.tool_seconds)
            return replace(plan, continuation=carry), recalled
        return outcome
    return None, None


type _Outcome[Recall] = tuple[Plan | None, tuple[Recall, ...] | None]


class _ToolLoop[Recall]:
    """Own per-dispatch accounting across model rounds and window transitions."""

    def __init__(
        self,
        request: OrganRequest,
        tools: tuple[PlannerTool, ...],
        operations: PlannerOperations[Recall],
        policy: PlannerExecutionPolicy,
        actions: list[PlannerAction] | None,
        still_authorized: Callable[[], bool] | None,
        delegates: SubagentDispatch[Recall],
        timing: RoundTiming | None,
        record_monologue: Callable[[MonologueAction, str], Awaitable[int | None]] | None,
    ) -> None:
        self.tools, self.operations, self.delegates = tools, operations, delegates
        self.policy = policy
        self.timing, self.record_monologue = timing, record_monologue
        self.still_authorized = still_authorized
        self.summarize_reply = policy.summarize_reply
        self.by_name = {tool.name: tool for tool in tools}
        self.config = policy.loop_config or PlannerToolLoopConfig(
            max_rounds=_MAX_ROUNDS,
            max_calls_per_round=1,
            max_total_calls=_MAX_ROUNDS,
            duplicate_call_limit=1,
            max_error_retries=0,
        )
        continuation = delegates.continuation
        self.reviewing_reply = continuation is not None and continuation.reviewing_reply
        self.tool_seconds = continuation.tool_seconds if continuation else 0.0
        self.total_calls = continuation.calls if continuation else 0
        self.retries = continuation.retries if continuation else 0
        self.seen: Counter[tuple[str, str]] = Counter()
        self.recalled: list[Recall] = []
        self.evidence = [] if actions is None else actions
        slimming = policy.slimming
        self.store = ToolResultStore(slimming.preview_chars) if slimming is not None else None
        self.compactor = ToolMicroCompactor(slimming) if slimming is not None else None
        self.visible = {
            tool.name: tool.definition(
                with_monologue=policy.with_monologue, with_judgment=self.config.with_judgment
            )
            for tool in tools
            if not (slimming and slimming.deferred_tools and tool.deferred)
        }
        if continuation and continuation.result_store is not None:
            self.store = continuation.result_store
        if self.store and self.store.has_results and policy.context_budget:
            self._enable_reader()
        self.request = replace(request, tools=tuple(self.visible.values()))
        if continuation and continuation.history:
            self.request = replace(
                self.request, tool_history=continuation.at_screen(delegates.screen)
            )
        self.used_ids = {
            call.call_id
            for exchange in self.request.tool_history
            for call in exchange.calls
            if call.call_id
        }
        if continuation:
            self.used_ids.update(continuation.used_ids)
            self.seen.update(dict(continuation.call_counts))

    def _authorized(self) -> bool:
        return self.still_authorized is None or self.still_authorized()

    def _expired(self) -> bool:
        return self.config.budget_seconds > 0 and self.tool_seconds >= self.config.budget_seconds

    def _enable_reader(self) -> tuple[ToolDefinition, ...]:
        if "read_tool_result" not in self.visible:
            reader = result_reader()
            self.by_name[reader.name] = reader
            self.visible[reader.name] = reader.definition(with_monologue=self.policy.with_monologue)
        return tuple(self.visible.values())

    def _skip(self, call: ToolCall, reason: str) -> None:
        name = call.name if call.name in _TOOL_NAMES else "unknown_tool"
        if self.timing is not None:
            self.timing.skip_tool(name, reason)
        self.evidence.append(PlannerAction(name, "not_run", reason))

    def _invalid(self, calls: tuple[ToolCall, ...]) -> None:
        self.evidence.extend(
            PlannerAction(c.name if c.name in _TOOL_NAMES else "unknown_tool", "requested")
            for c in calls
        )
        self.evidence.append(PlannerAction("planner", "rejected", "工具请求无效或不止一个，未执行"))

    def _finish(
        self,
        attempt: _Attempt,
        status: ToolStatus,
        reason: str,
        *,
        duration: bool = False,
        timing_reason: str | None = None,
    ) -> None:
        if attempt.entry is not None and self.timing is not None:
            self.timing.finish_tool(
                attempt.entry,
                status=status,
                reason=reason if timing_reason is None else timing_reason,
            )
        elapsed = attempt.entry.duration_ms if duration and attempt.entry else None
        self.evidence.append(
            PlannerAction(attempt.requested.action, status, reason, duration_ms=elapsed)
        )

    def _reject(
        self,
        batch: _Batch,
        attempt: _Attempt,
        reason: str,
        feedback: str,
        *,
        count_call: bool = True,
        final_reason: str | None = None,
    ) -> None:
        if (batch.final and self.reviewing_reply) or self.retries >= self.config.max_error_retries:
            self._finish(attempt, "rejected", reason if final_reason is None else final_reason)
            batch.stop = True
            return
        self.retries += 1
        if count_call:
            self.used_ids.add(attempt.call.call_id)
            self.total_calls += 1
        self._finish(attempt, "rejected", reason)
        batch.add(attempt.call, feedback)

    def _prepare(self, batch: _Batch, attempt: _Attempt) -> _Prepared | None:
        call = attempt.call
        name = attempt.requested.action
        tool = self.by_name.get(call.name)
        if tool is None or not call.call_id or call.call_id in self.used_ids:
            reason = "工具未启用或调用编号无效"
            if (
                not batch.final
                and tool is None
                and call.call_id
                and call.call_id not in self.used_ids
            ):
                self._reject(
                    batch,
                    attempt,
                    reason,
                    "该工具当前未启用，请仅使用已声明工具或调用 stop 结束本轮。",
                )
            else:
                self._finish(attempt, "rejected", reason)
                batch.stop = True
            return None
        data: Any = call.arguments
        if isinstance(data, dict):
            data = normalize_tool_arguments(call.name, data)
            if name == "query_meme" and not self.policy.with_monologue and "monologue" in data:
                self._reject(batch, attempt, "工具参数无效", format_semantic_feedback(name))
                return None
        key_data = (
            {k: v for k, v in data.items() if k != "monologue"} if isinstance(data, dict) else data
        )
        key = (
            call.name,
            json.dumps(key_data, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
        arguments, error = _validate_tool_arguments(tool, data)
        if error is not None or arguments is None:
            assert error is not None
            if is_meme_call(name, data):
                # Even a field name may contain the term or pasted dictionary material.
                self._reject(batch, attempt, "工具参数无效", format_semantic_feedback(name))
                return None
            reason = validation_reason(error)
            log_validation_failure(name, error)
            hidden = tool.deferred and name not in self.visible
            feedback = format_validation_feedback(name, error, deferred_hidden=hidden)
            self._reject(
                batch, attempt, feedback if hidden else reason, feedback, final_reason=reason
            )
            return None
        if self.seen[key] >= self.config.duplicate_call_limit:
            self._finish(attempt, "rejected", "重复工具调用超过上限")
            batch.stop = True
            return None
        self.seen[key] += 1
        self.used_ids.add(call.call_id)
        self.total_calls += 1
        result = tool.handle(arguments)
        if result is None:
            self.seen[key] -= 1
            if not self.seen[key]:
                del self.seen[key]
            self._reject(
                batch,
                attempt,
                "工具参数不能形成有效建议",
                format_semantic_feedback(name),
                count_call=False,
            )
            return None
        return _Prepared(
            result,
            arguments.monologue if isinstance(arguments, _ToolArguments) else None,
            make_record_tool(
                self.delegates.record_activity,
                name,
                data,
                arguments,
                meme_page=isinstance(result, ReadToolResult)
                and self.store is not None
                and self.store.is_meme_result(result.result_id),
            ),
        )

    async def _plan(
        self,
        batch: _Batch,
        attempt: _Attempt,
        prepared: _Prepared,
        result: Plan,
        later: tuple[ToolCall, ...],
    ) -> Plan | None:
        call = attempt.call
        name = call.name
        continuation = self.delegates.continuation
        text_reply = name == "reply" and result.reply_mode == "text"
        if continuation is not None and text_reply:
            result = replace(result, after_reply="continue")
        if self.reviewing_reply and name == "wait" and self.config.stay_in_conversation:
            result = replace(result, stay_in_conversation=True)
        # 强制回复由会话层采用，历史保留本次真实选择，不追加虚构的 reply。
        forced = self.policy.must_reply and not result.should_reply
        if (
            self.config.with_judgment
            and self.by_name[name].accepts_judgment
            and attempt.report is not None
        ):
            result = replace(result, judgment=planner_judgment(attempt.report))
        reason = plan_reason(name, result)
        summary = "已选择回复" if name == "reply" and not self.summarize_reply else reason
        self._finish(attempt, "completed", summary, duration=True, timing_reason="")
        await prepared.record("completed", summary, evidence=result)
        if continuation is not None and (
            forced
            or (
                name not in TERMINAL_TOOLS and (name != "reply" or result.after_reply == "continue")
            )
        ):
            batch.add(call, reason)
            result = replace(
                result,
                continuation=PlannerContinuation(
                    (*self.request.tool_history, batch.exchange()),
                    batch.number + 1,
                    self.total_calls,
                    self.retries,
                    frozenset(self.used_ids),
                    self.store,
                    tuple(self.seen.items()),
                    remembered=continuation.remembered,
                    queries=continuation.queries,
                    reply_delivered=continuation.reply_delivered and result.navigation is not None,
                ),
            )
        if (
            self.policy.loop_config is not None
            and not (continuation and (text_reply or forced))
            and (name == "reply" or (continuation and name not in TERMINAL_TOOLS))
            and any(
                item.name == "wait" or ((continuation or batch.final) and item.name == "stop")
                for item in later
            )
        ):
            batch.reply = result
            return None
        if batch.reply is not None:
            reply = batch.reply
            carry = reply.continuation
            result = replace(
                reply,
                continuation=replace(
                    carry, terminal_wait=result.wait_seconds, reply_delivered=False
                )
                if carry and not reply.should_reply
                else None,
                wait_seconds=max(reply.wait_seconds, result.wait_seconds),
                after_reply="stop",
                followup_seconds=0,
                stay_in_conversation=True
                if name == "wait" and self.config.stay_in_conversation
                else reply.stay_in_conversation,
            )
        for item in later:
            self._skip(item, "当前窗口的动作已交给心跳执行")
        return result

    def _history_used(self) -> None:
        self.summarize_reply = False
        if self.delegates.history_used is not None:
            self.delegates.history_used()

    async def _child_result(
        self,
        batch: _Batch,
        attempt: _Attempt,
        prepared: _Prepared,
        child: SubagentToolResult[Recall],
    ) -> None:
        authorized = self._authorized()
        if child.used_history:
            self._history_used()
        if not authorized:
            await self._revoked(batch, attempt, prepared, "会话已失去权限，丢弃子代理结果")
            return
        if child.status == "completed":
            self.recalled.extend(child.recalled)
        status: ToolStatus = "failed" if child.status == "timeout" else child.status
        reason = f"子代理状态 {child.status}"
        self._finish(attempt, status, reason, duration=True)
        detail = (
            reason if isinstance(child.summary, HistoryToolText) else f"{reason}：{child.summary}"
        )
        await prepared.record(status, detail, evidence=ToolReceipt(f"{reason}，详情未知", status))
        batch.add(
            attempt.call,
            json.dumps({"status": child.status, "summary": child.summary}, ensure_ascii=False),
        )

    async def _query(
        self, batch: _Batch, attempt: _Attempt, prepared: _Prepared
    ) -> _Fetched[Recall] | None:
        """Keep query failures distinct from native effects and post-query activity writes."""
        try:
            fetched = await execute_query(
                prepared.result,
                attempt.call.call_id,
                self.operations,
                self.delegates,
                self.tools,
                self.visible,
                self.store,
                with_monologue=self.policy.with_monologue,
                with_judgment=self.config.with_judgment,
            )
            if isinstance(fetched, SubagentToolResult):
                await self._child_result(batch, attempt, prepared, fetched)
                return None
        except (SubagentRejectedError, MemoryQueryRejectedError) as error:
            reason = str(error)
            self._finish(attempt, "rejected", reason)
            await prepared.record("rejected", reason, evidence=ToolReceipt(reason, "rejected"))
            batch.add(
                attempt.call,
                json.dumps({"status": "rejected", "detail": reason}, ensure_ascii=False),
            )
            return None
        except CallRejectedError as error:
            self._finish(attempt, "rejected", "安全网关拒绝查询")
            await prepared.record("rejected", str(error) or "安全网关拒绝查询")
            raise
        except _SummaryRecallChangedError as error:
            self._finish(attempt, "rejected", str(error))
            await prepared.record(
                "rejected", str(error), evidence=ToolReceipt(str(error), "rejected")
            )
            raise
        except Exception as error:
            self._finish(attempt, "failed", "查询失败")
            await prepared.record("failed", str(error) or type(error).__name__)
            raise
        return _Fetched(fetched)

    async def _accept_query(
        self,
        batch: _Batch,
        attempt: _Attempt,
        prepared: _Prepared,
        fetched: tuple[str, Recall | None] | None,
    ) -> None:
        if fetched is None:
            self._finish(attempt, "failed", "没有取得查询结果")
            reason = ToolReceipt("没有取得查询结果", "failed")
            await prepared.record("failed", reason, evidence=reason)
            batch.stop = True
            return
        if not self._authorized():
            await self._revoked(
                batch, attempt, prepared, "会话已被抢占或失去读取权限，丢弃查询结果"
            )
            return
        content, recall = fetched
        if isinstance(content, ForwardFailure):
            self._finish(attempt, "failed", content, duration=True)
            await prepared.record("failed", content, evidence=ToolReceipt(content, "failed"))
            batch.add(attempt.call, content)
            return
        if isinstance(content, MemeReceipt):
            content.accept()
            self._history_used()
            self._finish(attempt, content.status, content.detail, duration=True)
            await prepared.record(content.status, content.detail, evidence=content)
        else:
            outcome = "已查询，结果已交给规划器"
            self._finish(attempt, "completed", outcome, duration=True, timing_reason="")
            if isinstance(prepared.result, (HistoryQuery, ChatRequest)):
                self._history_used()
            # Never persist revocable text as a tool activity (D99, D433).
            detail = outcome if isinstance(content, (HistoryToolText, MemoryToolText)) else content
            evidence = content if isinstance(content, ToolReceipt) else None
            await prepared.record("completed", detail, evidence=evidence)
        # Preserve only the text and page provenance for direct and delegated reads.
        if is_meme_call(attempt.call.name, attempt.call.arguments):
            content = MemeToolText(str(content))
        if recall is not None:
            self.recalled.append(recall)
        if (
            self.store is not None
            and "read_tool_result" in self.visible
            and not isinstance(prepared.result, ReadToolResult)
        ):
            content = self.store.preview(attempt.call.call_id, content)
        batch.add(attempt.call, content)

    async def _revoked(
        self, batch: _Batch, attempt: _Attempt, prepared: _Prepared, reason: str
    ) -> None:
        self._finish(attempt, "rejected", reason)
        await prepared.record("rejected", reason, evidence=ToolReceipt(reason, "rejected"))
        batch.stop = True

    async def _act(
        self, batch: _Batch, attempt: _Attempt, prepared: _Prepared, later: tuple[ToolCall, ...]
    ) -> _Outcome[Recall] | _Fetched[Recall] | None:
        """Run the authorized action. The caller always accounts for elapsed time."""
        result = prepared.result
        name = attempt.call.name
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
            assert self.delegates.navigate is not None
            navigation = await self.delegates.navigate(result)
            if not self._authorized():
                await self._revoked(batch, attempt, prepared, "会话权限已变化")
                return None
            if isinstance(navigation, str):
                self._finish(attempt, "completed", "已返回会话目录或验证结果")
                detail = navigation
                if isinstance(navigation, HistoryToolText):
                    detail = (
                        "已查看会话目录"
                        if isinstance(result, ListPlatformConversations)
                        else "已查看会话页面"
                    )
                viewed = isinstance(navigation, HistoryToolText)
                receipt = ToolReceipt(detail, "completed" if viewed else "rejected")
                await prepared.record("completed", detail, evidence=receipt)
                batch.add(attempt.call, navigation)
                return None
            result = navigation
        if isinstance(result, SubagentFinish) and self.delegates.finish is not None:
            self.delegates.finish(result.summary)
            self._finish(attempt, "completed", "子代理完成")
            await prepared.record("completed", result.summary)
            return None, tuple(self.recalled) if self.recalled else None
        if self.record_monologue is not None and prepared.monologue is not None:
            kind: MonologueAction = name if name in ("reply", "wait", "stop") else "tool"
            event_id = await self.record_monologue(kind, prepared.monologue)
            if isinstance(result, Plan) and kind == "reply":
                result = replace(result, monologue_event_id=event_id)
            if not self._authorized():
                await self._revoked(batch, attempt, prepared, "会话已被抢占或失去读取权限")
                return None
        if isinstance(result, QQNativeRequest):
            native = self.delegates.native
            result = (
                await native(result)
                if native is not None
                else QQNativeResult("rejected", "当前会话没有 QQ 原生工具权限。")
            )
            if not self._authorized():
                await self._revoked(batch, attempt, prepared, "会话已被抢占或失去读取权限")
                return None
            if isinstance(result, QQNativeResult):
                self._finish(
                    attempt, result.status, "" if result.status == "completed" else result.detail
                )
                await prepared.record(result.status, result.detail, evidence=result)
                if name == "qq_recall" and result.status == "completed":
                    for item in later:
                        self._skip(item, "撤回已确认，本轮上下文已失效")
                    return None, None
                batch.add(attempt.call, result.detail)
                return None
        if isinstance(result, Plan):
            plan = await self._plan(batch, attempt, prepared, result, later)
            if plan is not None:
                return plan, tuple(self.recalled) if self.recalled else None
            return None
        if self.policy.loop_config is None and batch.number + 1 == _MAX_ROUNDS:
            self._finish(attempt, "not_run", "本轮已达到查询上限")
            return None
        return await self._query(batch, attempt, prepared)

    async def _execute(self, batch: _Batch) -> _Outcome[Recall] | None:
        """Keep reservation, cancellation and settlement in a single ordered loop."""
        for index, call in enumerate(batch.selected):
            if not batch.final and self._expired():
                for pending in batch.selected[index:]:
                    self._skip(pending, "工具时间预算已用完")
                break
            if batch.final and call.name not in {tool.name for tool in self.request.tools}:
                self._skip(call, "预算耗尽后的最终调用只允许终止工具")
                batch.stop = True
                break
            if batch.reply is not None and call.name not in ("wait", "stop"):
                self._skip(call, "终止工具已结束规划")
                continue
            if not self._authorized():
                self._skip(call, "会话已被抢占或失去读取权限")
                batch.stop = True
                break
            # Private assessments must never appear in retries or continuations.
            report = None
            has_judgment = isinstance(call.arguments, dict) and "judgment" in call.arguments
            if has_judgment:
                data = call.arguments.copy()
                report = data.pop("judgment")
                call = replace(call, arguments=data)
            name = call.name if call.name in _TOOL_NAMES else "unknown_tool"
            requested = PlannerAction(name, "requested")
            self.evidence.append(requested)
            entry = self.timing.begin_tool(name) if self.timing is not None else None
            attempt = _Attempt(call, requested, entry, report)
            if name == "query_meme" and has_judgment:
                self._reject(batch, attempt, "工具参数无效", format_semantic_feedback(name))
                if batch.stop:
                    break
                continue
            prepared = self._prepare(batch, attempt)
            if batch.stop:
                break
            if prepared is None:
                continue
            budget = self.config.budget_seconds
            started = timing_now() if budget > 0 and not batch.final else None
            timeout = asyncio.timeout(budget - self.tool_seconds) if started is not None else None
            later = batch.selected[index + 1 :]
            try:
                async with timeout if timeout is not None else nullcontext():
                    outcome = await self._act(batch, attempt, prepared, later)
            except asyncio.CancelledError:
                if self.evidence[-1] is requested:
                    self._finish(attempt, "cancelled", "")
                    await prepared.record("cancelled", "工具执行被取消")
                raise
            except TimeoutError:
                if timeout is None or not timeout.expired():
                    raise
                settled = self.evidence[-1] is not requested
                if not settled:
                    self._finish(attempt, "failed", "工具时间预算已用完")
                for pending in later:
                    self._skip(pending, "工具时间预算已用完")
                if settled:
                    self.evidence.append(
                        PlannerAction("planner", "failed", "记录工具结果时预算已用完")
                    )
                    return None, None
                reason = ToolReceipt("工具时间预算已用完", "failed")
                await prepared.record("failed", reason, evidence=reason)
                break
            finally:
                if started is not None:
                    self.tool_seconds += timing_now() - started
            # Ordinary query adoption is outside the execution timeout.
            if isinstance(outcome, _Fetched):
                await self._accept_query(batch, attempt, prepared, outcome.value)
            elif outcome is not None:
                return outcome
            if batch.stop:
                break
        return self._end_round(batch)

    def _end_round(self, batch: _Batch) -> _Outcome[Recall] | None:
        if batch.reply is not None and self._authorized():
            return batch.reply, tuple(self.recalled) if self.recalled else None
        if batch.calls:
            history = (*self.request.tool_history, batch.exchange())
            if self.compactor is not None and self.store is not None:
                history = self.compactor.compact(history, self.store)
            self.request = replace(
                self.request, tools=tuple(self.visible.values()), tool_history=history
            )
        if batch.stop or batch.final:
            return None, None
        return None

    def _malformed(
        self, calls: tuple[ToolCall, ...], number: int, *, invalid: bool, final: bool
    ) -> _Outcome[Recall] | None:
        if invalid:
            logger.warning(
                "规划器工具调用无效：轮次=%d 最终调用=%s 已重试=%d", number, final, self.retries
            )
        if (
            not final
            and self.policy.loop_config is not None
            and self.retries < self.config.max_error_retries
            and number + 1 < self.config.max_rounds
        ):
            self.retries += 1
            reason = "工具请求无效，正在重试" if invalid else "没有选择工具，正在重试"
            self.evidence.append(PlannerAction("planner", "rejected", reason))
            feedback = INVALID_TOOL_CALLS_FEEDBACK if invalid else MISSING_TOOL_CALLS_FEEDBACK
            if feedback not in self.request.prompt:
                self.request = replace(
                    self.request, prompt=join_prompt([self.request.prompt, feedback], "")
                )
            return None
        if invalid:
            self._invalid(calls)
        else:
            self.evidence.append(PlannerAction("planner", "not_run", "没有选择工具"))
        return None, None

    async def dispatch_round(
        self,
        number: int,
        call_organ: Callable[[OrganRequest], Awaitable[OrganResponse]],
        prepare_request: Callable[[OrganRequest], Awaitable[OrganRequest]] | None,
    ) -> _Outcome[Recall] | None:
        """None advances to a new round. A tuple always ends dispatch, even without a plan."""
        expired = self._expired()
        final = (
            expired
            or number >= self.config.max_rounds
            or self.total_calls >= self.config.max_total_calls
        )
        if final:
            if expired:
                reason = "工具时间预算已用完"
            elif self.total_calls >= self.config.max_total_calls:
                reason = "规划工具循环达到调用上限"
            else:
                reason = "规划工具循环达到轮数上限"
            self.evidence.append(PlannerAction("planner", "not_run", reason))
            if not expired and not self.reviewing_reply:
                return None, None
            if self.reviewing_reply:
                # 此时若允许 stop，会话层会强制改为正文，越过已耗尽的操作额度。
                if self.policy.must_reply:
                    return None, None
                terminal_names = frozenset({"stop"})
                instruction = "回复已送达，操作额度已用完。请单独调用 stop 结束本轮。"
            else:
                terminal_names = TERMINAL_TOOLS | {"reply"}
                instruction = "工具时间预算已用完，请立即在 reply/wait/stop 中选择，不要再查询。"
            self.request = replace(
                self.request,
                tools=tuple(tool for tool in self.request.tools if tool.name in terminal_names),
                prompt=join_prompt([self.request.prompt, instruction], "\n"),
            )
        if not self._authorized():
            self.evidence.append(PlannerAction("planner", "rejected", "会话已被抢占或失去读取权限"))
            return None, None
        try:
            current = await prepare_request(self.request) if prepare_request else self.request
            if self.policy.context_budget:
                current = self.policy.context_budget.fit(
                    current, self.store, None if final else self._enable_reader
                )
            response = await call_organ(current)
        except _SummaryRecallChangedError as error:
            self.evidence.append(PlannerAction("planner", "rejected", str(error)))
            raise
        except CallRejectedError:
            self.evidence.append(PlannerAction("planner", "rejected", "安全网关拒绝规划调用"))
            if final:
                return None, None
            raise
        except Exception:
            self.evidence.append(PlannerAction("planner", "failed", "规划调用失败"))
            if final:
                return None, None
            raise
        calls = response.tool_calls
        if not self._authorized():
            self.evidence.append(PlannerAction("planner", "rejected", "会话已被抢占或失去读取权限"))
            return None, None
        invalid = bool(response.metadata.get("tool_calls_invalid"))
        if invalid or (not calls and not final):
            return self._malformed(calls, number, invalid=invalid, final=final)
        selection = select_calls(
            calls,
            self.config,
            self.total_calls,
            legacy=self.policy.loop_config is None,
            resume_text=self.delegates.continuation is not None,
            final_tools={tool.name for tool in self.request.tools} if final else None,
        )
        for skipped, reason in selection.skipped:
            self._skip(skipped, reason)
        if selection.invalid:
            if final and not calls:
                logger.warning("规划器最终调用没有选择工具（可能只回了文字）：轮次=%d", number)
            elif final and not selection.calls:
                names = ",".join(call.name for call in calls)[:200]
                logger.warning(
                    "规划器最终调用返回了 %d 个工具：%s（轮次=%d）", len(calls), names, number
                )
            self._invalid(selection.calls or calls)
            return None, None
        if not selection.calls and final:
            return None, None
        return await self._execute(_Batch(number, final, selection.calls))
