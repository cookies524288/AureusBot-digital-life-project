"""Planner 的延迟工具发现、前缀微压缩与历史预算（D297）。"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from aureus.heartbeat.tool_result_store import ToolResultStore
from aureus.organs import ToolExchange

CORE_TOOL_NAMES = frozenset(
    {
        "reply",
        "stop",
        "wait",
        "query_memory",
        "tool_search",
        "read_tool_result",
        "subagent",
        "subagent_status",
        "subagent_cancel",
        "qq_list_conversations",
        "web_list_conversations",
        "enter_conversation",
        "leave_conversation",
        "scroll_page",
    }
)


@dataclass(frozen=True)
class SearchPlannerTools:
    """一次列出匹配的低频工具的建议。"""

    query: str
    limit: int


@dataclass(frozen=True)
class PlannerSlimmingConfig:
    """工具循环每轮单独使用的瘦身参数。"""

    deferred_tools: bool = True
    preview_chars: int = 1000
    compact: bool = True
    compact_min_steps: int = 5
    compact_keep_recent: int = 3


class _ToolDirectoryItem(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def brief(self) -> str: ...
    @property
    def deferred(self) -> bool: ...


def tool_directory(tools: Sequence[_ToolDirectoryItem]) -> str:
    """给 Planner 的一行工具名与简短用途。"""
    return "；".join(f"{tool.name}：{tool.brief}" for tool in tools if tool.deferred)


def search_tools[Tool: _ToolDirectoryItem](
    tools: Sequence[Tool], request: SearchPlannerTools
) -> tuple[Tool, ...]:
    """精确命中优先，再按目录顺序排列部分匹配。"""
    query = request.query.casefold()
    terms = tuple(filter(None, re.split(r"[\s、，,]+", query)))
    enabled = [tool for tool in tools if tool.deferred]
    exact = [tool for tool in enabled if tool.name == query]
    partial = [
        tool
        for tool in enabled
        if tool not in exact
        and all(term in f"{tool.name} {tool.brief}".casefold() for term in terms)
    ]
    return tuple((*exact, *partial)[: request.limit]) if terms else ()


class ToolMicroCompactor:
    """一次规划最多改写一次前缀，最近几步照原样发送。"""

    def __init__(self, settings: PlannerSlimmingConfig) -> None:
        self._settings = settings
        self._compacted = False

    def compact(
        self, history: tuple[ToolExchange, ...], store: ToolResultStore
    ) -> tuple[ToolExchange, ...]:
        """超过步数或累计输出阈值时批量折叠最早的大结果。"""
        settings = self._settings
        keep = settings.compact_keep_recent
        if not settings.compact or self._compacted or len(history) <= keep:
            return history
        if len(history) < settings.compact_min_steps:
            characters = sum(len(result.content) for step in history for result in step.results)
            if characters < settings.preview_chars * settings.compact_min_steps:
                return history
        earlier = tuple(
            replace(
                step,
                results=tuple(
                    replace(result, content=store.archive(result.call_id, result.content))
                    for result in step.results
                ),
            )
            for step in history[:-keep]
        )
        if earlier == history[:-keep]:
            return history
        self._compacted = True
        return (*earlier, *history[-keep:])


def estimate_tokens(text: str) -> int:
    """以 ASCII 四字符和非 ASCII 字符约 1.5 Token 估算文本大小。"""
    ascii_count = sum(character.isascii() for character in text)
    return (ascii_count + (len(text) - ascii_count) * 6 + 3) // 4


def trim_history[Record](
    records: Sequence[Record], render: Callable[[Record], str], budget: int
) -> Sequence[Record]:
    """优先保留最近的消息，并且始终保底保留最近两条。"""
    keep = min(2, len(records))
    budget -= sum(estimate_tokens(render(record)) for record in records[len(records) - keep :])
    for index in range(len(records) - keep - 1, -1, -1):
        budget -= estimate_tokens(render(records[index]))
        if budget < 0:
            break
        keep += 1
    return records[len(records) - keep :]
