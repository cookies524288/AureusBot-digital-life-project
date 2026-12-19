"""入箱通知更新当前导航视野，独立于已交给器官的回合快照。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from aureus.body import EnergyTier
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
        elif directory is not None and navigation._can_browse(directory.platform):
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
        platform=key.platform,
        user_name=host._identity.user.name,
        timezone=host._timezone,
    )
    host.set_pseudo_cli_snapshot(replace(screen, model_context_text=current.model_context_text))


async def natural_lobby_wakeup(navigation: PlannerNavigation) -> None:
    """空闲达到配置间隔后自然打开大厅。"""
    host = navigation.host
    if (
        navigation.pending_lobby is not None
        or navigation.lobby_due is not None
        or navigation.pending_entry is not None
        or navigation.current is not None
        or navigation._thought_active()
    ):
        return
    if (
        host._halt_status.halted
        or host._stop_requested
        or host._maintenance_paused
        or host._config.roleplay_mode
        or not navigation._can_act()
        or host._current_strategy().effective_tier is EnergyTier.OVERDRAFT
    ):
        return
    reading = host._reading
    bored = bool(reading and reading.boredom.enabled and reading.boredom.high)
    body = host._body
    now = host._clock.now()
    if navigation.activity_at is None:
        navigation.activity_at = now
        return
    minutes = host._config.lobby_idle_wakeup_minutes
    interval = minutes
    if bored and body is not None and minutes > 0:
        interval = min(minutes, body.config.boredom_retry_cooldown_minutes)
        last = host._boredom_stimulation.last_stimulation_at
        if last and now - last < timedelta(minutes=body.config.boredom_action_cooldown_minutes):
            interval = minutes
            bored = False
    if (
        reading is not None
        and reading.sleep.night
        and not (bored and body and body.config.boredom_allow_at_night)
    ):
        return
    if interval > 0 and now - navigation.activity_at < timedelta(minutes=interval):
        return
    if not navigation._can_browse():
        # Do not consume the zero-interval unread fingerprint during fatigue.
        if minutes > 0:
            navigation.activity_at = now
            navigation.open_lobby("空闲自然醒来，看看大厅里有没有想做的事。")
        return
    entries = await navigation.directory.local_entries()
    unread = frozenset(
        (key, entry.unread_count, entry.last_timestamp)
        for key, entry in entries.items()
        if entry.unread_count
    )
    if minutes == 0:
        fresh_unread = unread - navigation._last_natural_unread
        navigation._last_natural_unread = unread
        if not fresh_unread:
            return
        unread = fresh_unread
    else:
        navigation._last_natural_unread = unread
    navigation.activity_at = now
    if bored:
        navigation.open_lobby("闲了一阵，去翻翻群消息或看看 QQ 空间动态，有意思再参与。")
        return
    navigation.open_lobby(
        "空闲自然醒来，看看大厅里有没有想聊或想做的事。"
        if unread
        else "空闲自然醒来，看看大厅里有没有想做的事。"
    )
