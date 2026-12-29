"""Planner 与 Replyer 共用的纯文字界面及运行态快照。"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from aureus.common.prompt_text import PromptRuns
from aureus.heartbeat.dialogue_format import _dialogue_line
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.pseudo_cli_context import RequestOrigin
from aureus.timeline import TimelineRecord

ToolCategory = Literal["communicate", "navigation", "memory", "lobby"]
_CATEGORY_LABELS = {
    "communicate": "发声与互动",
    "navigation": "窗口与翻页",
    "memory": "记忆与助手",
    "lobby": "大厅行动",
}
_PLATFORM_LABELS = {
    "qq": "QQ",
    "web": "网页",
    "terminal": "终端",
}


def platform_layer_label(platform: str) -> str:
    """把平台标识映射为观察页终端标签显示的中文层级名。"""
    return _PLATFORM_LABELS.get(platform.lower(), platform)


@dataclass(frozen=True)
class ViewportPage:
    """一个会话的固定分页内容与翻页状态。"""

    scope_label: str
    page_index: int
    total_pages: int | None
    has_older: bool
    has_newer: bool
    pending_newer_count: int
    last_scroll_note: str | None
    messages: tuple[TimelineRecord, ...]


def sync_viewport_page(page: ViewportPage, enriched: Iterable[TimelineRecord]) -> ViewportPage:
    """把已富化的真实时间线记录投影回当前固定页面。"""
    replacements = {
        (record_source_kind(record), record.id): record for record in enriched if record.id > 0
    }
    if not replacements:
        return page
    messages = tuple(
        replacements.get((record_source_kind(record), record.id), record)
        for record in page.messages
    )
    if messages == page.messages:
        return page
    return ViewportPage(
        page.scope_label,
        page.page_index,
        page.total_pages,
        page.has_older,
        page.has_newer,
        page.pending_newer_count,
        page.last_scroll_note,
        messages,
    )


@dataclass(frozen=True)
class PseudoCliSnapshot:
    """Planner、Replyer 和观察页共享的渲染快照。"""

    mode: Literal["lobby", "in_conversation", "idle"]
    updated_at: datetime
    title_bar: str
    body_text: str
    status_bar: str
    tools_by_category: dict[str, list[dict[str, str]]]
    full_screen_text: str
    model_context_text: str
    active_scope: str | None
    page_index: int
    has_older: bool
    has_newer: bool
    pending_newer_count: int
    layers: tuple[str, ...] = ()
    request: RequestOrigin | None = None
    page_kind: Literal["lobby", "conversation", "qzone", "idle"] | None = None

    def with_request_from(self, previous: "PseudoCliSnapshot") -> "PseudoCliSnapshot":
        """Refresh only the current viewport, keeping the last request intact."""
        return replace(
            self, model_context_text=previous.model_context_text, request=previous.request
        )


def _tool_text(tools_by_category: dict[str, list[dict[str, str]]]) -> str:
    sections = []
    for category, label in _CATEGORY_LABELS.items():
        tools = tools_by_category.get(category, [])
        if tools:
            sections.append(
                f"[{label}]\n"
                + "\n".join(f"{tool['name']} — {tool['description']}" for tool in tools)
            )
    return "\n".join(sections)


def render_lobby_cli(
    title_bar: str,
    body_text: str,
    tools_by_category: dict[str, list[dict[str, str]]],
    now: datetime,
    *,
    platform: str | None = None,
) -> PseudoCliSnapshot:
    """渲染大厅与工具目录，并生成供观察页读取的同源快照。"""
    toolbar = _tool_text(tools_by_category)
    screen = "\n".join(part for part in (title_bar, body_text, toolbar) if part)
    layers = ("大厅", platform_layer_label(platform)) if platform else ("大厅",)
    return PseudoCliSnapshot(
        "lobby",
        now,
        title_bar,
        body_text,
        "当前位于大厅。",
        tools_by_category,
        screen,
        "",
        None,
        0,
        False,
        False,
        0,
        layers,
        page_kind="lobby",
    )


def render_conversation_cli(
    title_bar: str,
    page: ViewportPage,
    tools_by_category: dict[str, list[dict[str, str]]],
    now: datetime,
    *,
    platform: str | None = None,
    user_name: str = "用户",
    timezone=None,
) -> PseudoCliSnapshot:
    """渲染当前会话页与分页状态。"""
    body = PromptRuns.combine(
        (
            PromptRuns.combine(
                (f"[来信编号 m{record.id}] ", _dialogue_line(record, user_name, timezone))
            )
            for record in page.messages
        ),
        "\n",
    )
    page_label = f"第 {page.page_index + 1} 页"
    if page.total_pages is not None:
        page_label += f" / 共 {page.total_pages} 页"
    flags = []
    if page.last_scroll_note:
        flags.append(page.last_scroll_note)
    if page.pending_newer_count:
        flags.append(f"有 {page.pending_newer_count} 条新消息，输入 scroll_page('latest') 查看")
    status = " · ".join((page_label, *flags))
    toolbar = _tool_text(tools_by_category)
    screen = "\n".join(part for part in (title_bar, body, status, toolbar) if part)
    layers = tuple(
        part
        for part in ("大厅", platform_layer_label(platform) if platform else "", page.scope_label)
        if part
    )
    return PseudoCliSnapshot(
        "in_conversation",
        now,
        title_bar,
        body,
        status,
        tools_by_category,
        screen,
        "",
        page.scope_label,
        page.page_index,
        page.has_older,
        page.has_newer,
        page.pending_newer_count,
        layers,
        page_kind="conversation",
    )
