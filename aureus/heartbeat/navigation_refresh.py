"""入箱通知更新当前导航视野，独立于已交给器官的回合快照。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.pseudo_cli import render_conversation_cli

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation

logger = logging.getLogger(__name__)


def note_new_messages(navigation: PlannerNavigation, key: ConversationKey, count: int) -> None:
    """新原件只改变观察视野；旧页保持位置和正文。"""
    host = navigation.host
    snapshot = host.pseudo_cli_snapshot()
    entry = navigation.current
    directory = navigation._lobby_directory
    if snapshot is None or (entry is not None and entry.key != key):
        return
    if entry is not None and snapshot.mode != "in_conversation":
        return
    if entry is None and (
        snapshot.mode != "lobby" or (directory and directory.platform != key.platform)
    ):
        return
    if entry is not None and navigation.page_index > 0:
        navigation.pending_newer_count += count
        status = (
            f"第 {snapshot.page_index + 1} 页 · 有 {navigation.pending_newer_count} 条新消息，"
            "输入 scroll_page('latest') 查看"
        )
        before, _, after = snapshot.full_screen_text.rpartition(snapshot.status_bar)
        host.set_pseudo_cli_snapshot(
            replace(
                snapshot,
                status_bar=status,
                full_screen_text=before + status + after,
                pending_newer_count=navigation.pending_newer_count,
            )
        )
        return

    async def refresh() -> None:
        if entry is not None:
            await refresh_latest_page(navigation, key)
        elif directory is not None:
            rows = await navigation.directory.list_platform_conversations(
                directory.platform, read_roster=False
            )
            if navigation.current is None and navigation._lobby_directory is directory:
                navigation._render_platform_directory(directory, rows)
        else:
            await navigation.render_lobby(background=True)

    def finished(task: asyncio.Task[None]) -> None:
        host._focus_tasks.discard(task)
        if navigation._viewport_task is task:
            navigation._viewport_task = None
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error("导航视野刷新失败", exc_info=error)

    if navigation._viewport_task is not None:
        navigation._viewport_task.cancel()
    task = asyncio.create_task(refresh(), name="aureus-viewport-refresh")
    navigation._viewport_task = task
    host._focus_tasks.add(task)
    task.add_done_callback(finished)


async def refresh_latest_page(navigation: PlannerNavigation, key: ConversationKey) -> None:
    """复用会话页的路由和投影，并补进已入箱尚未进入时间线的来信。"""
    host = navigation.host
    inbox = host._platform_inbox
    if inbox is None or not navigation.allows(key):
        return
    navigation.pending_newer_count = 0
    page = await navigation.conversation_page(key)
    current = host.pseudo_cli_snapshot()
    if (
        navigation.current is None
        or navigation.current.key != key
        or navigation.page_index
        or current is None
        or current.mode != "in_conversation"
        or not navigation.allows(key)
    ):
        return
    screen = render_conversation_cli(
        current.title_bar,
        page,
        current.tools_by_category,
        host._clock.now(),
        user_name=host._identity.user.name,
        timezone=host._timezone,
    )
    host.set_pseudo_cli_snapshot(replace(screen, model_context_text=current.model_context_text))
