"""Render Planner location and lobby screens from the current authorized rows."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.navigation_enter import WEB_KEY
from aureus.heartbeat.navigation_pages import NavigationPages
from aureus.heartbeat.planner_navigation import ListPlatformConversations
from aureus.heartbeat.planner_tool_catalog import PlannerTool
from aureus.heartbeat.platform_directory import (
    ConversationDirectory,
    PlatformConversationEntry,
    UnreadPlatform,
)
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot, platform_layer_label, render_lobby_cli

_LOBBY_TITLE = "【当前界面】大厅（会话选择菜单）"


def _platform_title(platform: str) -> str:
    return f"【当前界面】大厅\\{platform_layer_label(platform)}"


def display_name(name: str) -> str:
    """Keep external names on one line without introducing extra path levels."""
    return " ".join(name.splitlines()).replace("\\", "＼")


def directory_body(entries: list[dict[str, object]], notices: Sequence[str]) -> str:
    """Render precisely the filtered directory and its notices for this visit."""
    rows = [
        f"{display_name(str(entry['display_name']))} [{entry['kind']}] "
        f"({entry['recipient_id']}) 未读 {entry['unread_count']}"
        + (
            f" · 临时群 temporary_group_id={entry['temporary_group_id']}"
            if entry.get("temporary_group_id")
            else ""
        )
        + (
            f" · 会话亲和度 {entry['conversation_affinity']}"
            if "conversation_affinity" in entry
            else ""
        )
        + (
            f" · 最近消息：{display_name(str(entry['last_message_preview']))}"
            if entry.get("last_message_preview")
            else ""
        )
        for entry in entries
    ]
    rows.extend(notices)
    return "\n".join(rows) if rows else "当前没有可用会话。"


def navigation_title(
    key: ConversationKey | None,
    entry: PlatformConversationEntry | None,
    rows: tuple[UnreadPlatform, ...],
) -> str:
    """Keep the active path and other unread counts in the dynamic title."""
    counts = "；".join(
        f"{row.platform} {row.unread_total} 条、{row.groups + row.private} 个会话"
        f"（群聊 {row.groups}、私聊 {row.private}）"
        + ("，@你/特别关心：" + "、".join(map(display_name, row.priority)) if row.priority else "")
        for row in rows
    )
    current = _LOBBY_TITLE
    if key is not None:
        name = entry.display_name if entry and entry.key == key else key.recipient_id
        kind = "群聊" if key.kind == "group" else "私聊"
        platform = _platform_title(key.platform)
        current = f"{platform}\\{kind}「{display_name(name)}」({key.recipient_id})"
    total = sum(row.unread_total for row in rows)
    return f"{current} ｜ 其他会话未读：共 {total} 条 {counts}"


def directory_entries(
    request: ListPlatformConversations, directory: ConversationDirectory
) -> list[dict[str, object]]:
    """Apply one filter and limit to the tool result and the live directory."""
    search = request.search
    return [
        item.to_tool_entry()
        for item in directory.entries
        if (
            search.kind == "all"
            or search.kind == item.key.kind
            or (search.kind == "private" and item.key == WEB_KEY)
        )
        and (not search.only_unread or item.unread_count)
    ][: search.limit]


def lobby_body(
    platforms: tuple[str, ...],
    unread: tuple[UnreadPlatform, ...],
    *,
    browsing: bool,
    affinity_enabled: bool,
) -> str:
    """Show only connected platforms, even when other inbox rows exist."""
    overview = {row.platform: row for row in unread}
    rows = ["【收件箱】"]
    if not browsing:
        rows.append("当前暂停自主翻阅收件箱。")
    elif not platforms:
        rows.append("当前没有可用会话。")
    for platform in platforms if browsing else ():
        row = overview.get(platform)
        count = row.unread_total if row is not None else 0
        priority = "、".join(map(display_name, row.priority)) if row is not None else ""
        rows.append(
            f"{platform} 未读 {count} 条" + (f" · 优先提醒：{priority}" if priority else "")
        )
    if browsing and "qq" in platforms and affinity_enabled:
        rows.append(
            "想主动聊天时可用 qq_list_conversations 查看会话亲和度。"
            "条件相近时优先考虑亲和度高的会话，也可以不打扰。"
        )
    return "\n".join(rows)


def lobby_screen(
    body: str,
    tools: tuple[PlannerTool, ...],
    now: datetime,
    *,
    platform: str | None = None,
) -> PseudoCliSnapshot:
    """A platform directory is another view within the same lobby."""
    title = _LOBBY_TITLE
    if platform is not None:
        title = f"{_platform_title(platform)}\n【{platform} 收件箱 · 会话列表】"
    return render_lobby_cli(title, body, NavigationPages.group_tools(tools), now, platform=platform)
