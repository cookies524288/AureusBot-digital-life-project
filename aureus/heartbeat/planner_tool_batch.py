"""单轮规划工具的调用批次、准入结果和待结算的查询结果。"""

from dataclasses import dataclass, field

from aureus.heartbeat.planner_tool_activity import ToolRecorder
from aureus.heartbeat.planner_tool_catalog import PlannerAction, PlannerToolRequest
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.round_timing import RoundToolCall
from aureus.organs import ToolCall, ToolExchange, ToolResult


@dataclass
class _Batch:
    """只有已匹配结果的调用才能进入历史或续接窗口。"""

    number: int
    final: bool
    selected: tuple[ToolCall, ...]
    calls: list[ToolCall] = field(default_factory=list)
    results: list[ToolResult] = field(default_factory=list)
    reply: Plan | None = None
    stop: bool = False

    def add(self, call: ToolCall, content: str) -> None:
        self.calls.append(call)
        self.results.append(ToolResult(call.call_id, content))

    def exchange(self) -> ToolExchange:
        return ToolExchange(tuple(self.calls), tuple(self.results))


@dataclass(frozen=True)
class _Attempt:
    """通过请求的动作判断取消是否发生在结算前。"""

    call: ToolCall
    requested: PlannerAction
    entry: RoundToolCall | None
    report: object


@dataclass(frozen=True)
class _Fetched[Recall]:
    """等待授权复核与结算的普通查询结果。"""

    value: tuple[str, Recall | None] | None


@dataclass(frozen=True)
class _Prepared:
    result: PlannerToolRequest
    monologue: str | None
    record: ToolRecorder
