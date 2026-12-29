"""Planner 工具参数基类与子代理调用约定（D339）。"""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

_SUBAGENT_GUIDANCE = (
    "需要多步查询、整理大量资料或执行获准操作时，用自然语言派发 subagent。"
    "收到结论后决定 reply、stop 或已声明的 wait。"
)
_ASYNC_SUBAGENT_GUIDANCE = (
    "需要多步查询、整理大量资料或执行获准操作时，可在同一轮派发一个或多个 subagent，"
    "仅在预计耗时较长（如联网搜索）且确实需要先打招呼时，才同轮使用 reply。"
    "结论会回到原会话，届时决定补充回复、继续派发或 stop。用 subagent_status 查看进度，"
    "用 subagent_cancel 取消不再需要的任务。后台子代理不提供平台历史清理预览。"
)
_DIRECT_RECALL_GUIDANCE = (
    ("query_memory", "查长期记忆（含人物画像、共同经历）直接用 query_memory"),
    ("query_image_memory", "查图片经历直接用 query_image_memory"),
)


def subagent_guidance(names: set[str]) -> str:
    """返回当前工具组合对应的规划说明。"""
    direct = "；".join(text for name, text in _DIRECT_RECALL_GUIDANCE if name in names)
    prefix = f"{direct}。" if direct else ""
    if "subagent_status" in names:
        return prefix + _ASYNC_SUBAGENT_GUIDANCE
    return prefix + _SUBAGENT_GUIDANCE if "subagent" in names else ""


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class _ToolArguments(_Arguments):
    monologue: str | None = Field(
        default=None,
        description="可选的角色自白，简短说明自己想做什么。",
    )


class SubagentRejectedError(ValueError):
    """A dispatch denied before the manager allocated a task."""


@dataclass(frozen=True)
class SubagentRequest:
    """主规划器发给子代理的自包含任务。"""

    task: str
    context_hint: str = ""


@dataclass(frozen=True)
class SubagentToolResult[Recall]:
    """返回主规划器的结论和内部审计读数。"""

    status: Literal["completed", "failed", "timeout", "cancelled"]
    summary: str
    tool_calls: int
    rounds: int
    duration_ms: int
    recalled: tuple[Recall, ...] = ()
    used_history: bool = False


@dataclass(frozen=True)
class SubagentFinish:
    """由子代理提议结束并汇报结论。"""

    summary: str


@dataclass(frozen=True)
class SubagentWebRequest:
    """联网工具提议，limit 只供搜索使用。"""

    argument: str
    limit: int | None = None


class _SubagentArguments(_ToolArguments):
    task: Annotated[str, Field(min_length=1, max_length=600, pattern=r"\S")]
    context_hint: Annotated[str, Field(max_length=400)] = ""


@dataclass(frozen=True)
class SubagentManagement:
    """查看或取消当前会话中的一项后台任务。"""

    task_id: str | None
    cancel: bool = False
    reason: str = ""


class _SubagentStatusArguments(_ToolArguments):
    task_id: str | None = Field(default=None, min_length=1, max_length=40)


class _SubagentCancelArguments(_ToolArguments):
    task_id: str = Field(min_length=1, max_length=40)
    reason: str = Field(default="", max_length=120)
