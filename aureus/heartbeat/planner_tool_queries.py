"""Bound Planner operations and their query I/O, without loop accounting or settlement."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.meme_lookup import MemeQuery, MemeReceipt
from aureus.heartbeat.memo_runtime import MemoOperation
from aureus.heartbeat.memory_query import MemoryQuery
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_navigation import NavigationRequest
from aureus.heartbeat.planner_slimming import SearchPlannerTools, search_tools
from aureus.heartbeat.planner_tool_arguments import ImageLookup
from aureus.heartbeat.planner_tool_catalog import (
    PlannerTool,
    PlannerToolRequest,
    PlatformAction,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_history import ForwardFailure, HistoryQuery
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.qq_native_tools import QQNativeRequest
from aureus.heartbeat.session_notes import NoteChange
from aureus.heartbeat.subagent_tools import (
    SubagentManagement,
    SubagentRequest,
    SubagentToolResult,
    SubagentWebRequest,
)
from aureus.heartbeat.tool_result_store import HistoryToolText, ReadToolResult, ToolResultStore
from aureus.organs import ToolDefinition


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
    record_activity: Callable[[str, str, str, str], Awaitable[None]] | None = None
    continuation: PlannerContinuation | None = None
    screen: str = ""


@dataclass(frozen=True)
class PlannerOperations[Recall]:
    """Only the operations granted for this dispatcher. Retrieval must be bound explicitly."""

    retrieve: Callable[[tuple[str, ...], int | None], Awaitable[tuple[str, Recall | None] | None]]
    read_history: Callable[[HistoryQuery], Awaitable[str]] | None = None
    chat_lookup: Callable[[ChatRequest], Awaitable[str]] | None = None
    session_note: Callable[[NoteChange], Awaitable[str]] | None = None
    manage_memos: Callable[[MemoOperation], Awaitable[str]] | None = None
    preview_cleanup: Callable[[date], Awaitable[str]] | None = None
    platform_call: Callable[[PlatformAction], Awaitable[str]] | None = None
    retrieve_filtered: (
        Callable[[MemoryQuery], Awaitable[tuple[str, Recall | None] | None]] | None
    ) = None
    retrieve_images: Callable[[ImageLookup], Awaitable[str]] | None = None
    query_meme: Callable[[MemeQuery], Awaitable[MemeReceipt]] | None = None


async def execute_query[Recall](
    result: PlannerToolRequest,
    call_id: str,
    operations: PlannerOperations[Recall],
    delegates: SubagentDispatch[Recall],
    tools: tuple[PlannerTool, ...],
    visible: dict[str, ToolDefinition],
    store: ToolResultStore | None,
    *,
    with_monologue: bool,
    with_judgment: bool,
) -> tuple[str, Recall | None] | SubagentToolResult[Recall] | None:
    """Return raw query output. The loop checks authority before adopting evidence."""
    if isinstance(result, SubagentRequest):
        if delegates.spawn is not None:
            return delegates.spawn(result), None
        return await delegates.run(result) if delegates.run is not None else None
    if isinstance(result, SubagentManagement):
        return (await delegates.manage(result), None) if delegates.manage else None
    if isinstance(result, SubagentWebRequest):
        return (await delegates.web(result), None) if delegates.web else None
    if isinstance(result, SearchPlannerTools):
        found = search_tools(tools, result)
        visible.update(
            (tool.name, tool.definition(with_monologue=with_monologue, with_judgment=with_judgment))
            for tool in found
            if tool.name not in visible
        )
        summary = "；".join(f"{tool.name}：{tool.brief}" for tool in found)
        return (summary if found else "没有匹配的低频工具。"), None
    if isinstance(result, ReadToolResult):
        assert store is not None
        return store.read(result, call_id=call_id), None
    if isinstance(result, MemoOperation):
        operate = operations.manage_memos
        return (await operate(result), None) if operate is not None else None
    if isinstance(result, NoteChange):
        return (await operations.session_note(result), None) if operations.session_note else None
    if isinstance(result, PlatformAction):
        return (await operations.platform_call(result), None) if operations.platform_call else None
    if isinstance(result, MemeQuery):
        return (await operations.query_meme(result), None) if operations.query_meme else None
    if isinstance(result, ChatRequest):
        return (await operations.chat_lookup(result), None) if operations.chat_lookup else None
    if isinstance(result, HistoryQuery):
        if operations.read_history is None:
            return None
        page = await operations.read_history(result)
        return (page if isinstance(page, ForwardFailure) else HistoryToolText(page)), None
    if isinstance(result, date):
        return (
            (await operations.preview_cleanup(result), None) if operations.preview_cleanup else None
        )
    if isinstance(result, ImageLookup):
        return (
            (await operations.retrieve_images(result), None) if operations.retrieve_images else None
        )
    assert isinstance(result, MemoryQuery)
    if result.kind or result.person or result.from_date or result.before_date:
        if operations.retrieve_filtered is None:
            return None
        return await operations.retrieve_filtered(result)
    return await operations.retrieve(result.keywords, result.limit)
