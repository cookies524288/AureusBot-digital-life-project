"""Select and order calls without issuing tools or consuming loop budgets."""

from dataclasses import dataclass

from aureus.heartbeat.planner_arguments import is_meme_call
from aureus.heartbeat.planner_tool_catalog import PlannerToolLoopConfig
from aureus.organs import ToolCall

TERMINAL_TOOLS = frozenset({"wait", "stop", "robot_mark", "finish_subagent"})


@dataclass(frozen=True)
class ToolSelection:
    """Ordered calls, skipped reasons and any invalid final or legacy batch."""

    calls: tuple[ToolCall, ...]
    skipped: tuple[tuple[ToolCall, str], ...] = ()
    invalid: bool = False


def _final_decision_calls(calls: tuple[ToolCall, ...], enabled: set[str]) -> ToolSelection:
    """Keep a final reply and its permitted wait or stop actions (D361)."""
    reply = next((call for call in calls if call.name == "reply"), None)
    if reply is None or "reply" not in enabled:
        if len(calls) != 1:
            return ToolSelection((), invalid=True)
        if calls[0].name not in enabled:
            return ToolSelection((), ((calls[0], "预算耗尽后的最终调用必须选择终止工具"),))
        return ToolSelection(calls)
    selected = [reply]
    skipped = []
    for call in calls:
        if call is reply:
            continue
        if call.name in {"wait", "stop"} and call.name in enabled:
            selected.append(call)
        else:
            skipped.append((call, "终止工具已结束规划"))
    return ToolSelection(tuple(selected), tuple(skipped))


def _ordered(calls: tuple[ToolCall, ...]) -> tuple[ToolCall, ...]:
    """Preserve declared order within each priority group."""
    priorities: dict[str, int] = {}
    if any(call.name == "reply" for call in calls):
        priorities = {"reply": 1, "wait": 2}
    elif any(call.name in {"start_exploration", "visit_qzone"} for call in calls):
        priorities = {"start_exploration": 1, "visit_qzone": 1}
    # A later lookup cannot be moved ahead of the decision it would inform (D535).
    decided = False
    ordered: list[tuple[int, ToolCall]] = []
    for call in calls:
        priority = priorities.get(call.name, 3 if call.name in TERMINAL_TOOLS else 0)
        if decided and is_meme_call(call.name, call.arguments):
            priority = 4
        ordered.append((priority, call))
        decided |= call.name == "reply" or call.name in TERMINAL_TOOLS
    return tuple(call for _, call in sorted(ordered, key=lambda item: item[0]))


def select_calls(
    calls: tuple[ToolCall, ...],
    config: PlannerToolLoopConfig,
    total_calls: int,
    *,
    legacy: bool,
    final_tools: set[str] | None,
    resume_text: bool = False,
) -> ToolSelection:
    """Apply final-call rules and limits before sorting. Report skipped calls in audit order."""
    selection = (
        _final_decision_calls(calls, final_tools)
        if final_tools is not None
        else ToolSelection(calls)
    )
    calls = selection.calls
    if not calls:
        return selection
    skipped = list(selection.skipped)
    # 同批的预先终止不能挤占正文的最后一个调用名额，也不能写入已执行历史。
    if resume_text and any(
        call.name == "reply"
        and isinstance(call.arguments, dict)
        and call.arguments.get("reply_mode", "text") == "text"
        for call in calls
    ):
        skipped.extend(
            (call, "正文送达后再决定是否结束或等待")
            for call in calls
            if call.name in {"wait", "stop"}
        )
        calls = tuple(call for call in calls if call.name not in {"wait", "stop"})
    if legacy and len(calls) > 1:
        return ToolSelection(calls, tuple(skipped), invalid=True)
    selected = calls[: config.max_calls_per_round]
    skipped.extend((call, "超过单轮工具调用上限") for call in calls[config.max_calls_per_round :])
    remaining = config.max_total_calls - total_calls
    if final_tools is None and len(selected) > remaining:
        skipped.extend((call, "已达到工具总调用上限") for call in selected[remaining:])
        selected = selected[:remaining]
    return ToolSelection(selected if legacy else _ordered(selected), tuple(skipped))
