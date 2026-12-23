"""入箱通知更新当前导航视野，独立于已交给器官的回合快照。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from aureus.body import EnergyTier
from aureus.heartbeat.inbox_store import ConversationKey, InboxConversation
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
    if (
        snapshot is None
        or snapshot.page_kind == "qzone"
        or (entry is not None and entry.key != key)
    ):
        return
    if entry is not None and snapshot.mode != "in_conversation":
        return
    if entry is None and (
        snapshot.mode != "lobby" or (directory and directory.platform != key.platform)
    ):
        return
    pages = navigation.pages
    if entry is not None and pages.page_index > 0:
        pages.pending_newer_count += count
        status = (
            f"第 {snapshot.page_index + 1} 页 · 有 {pages.pending_newer_count} 条新消息，"
            "输入 scroll_page('latest') 查看"
        )
        before, _, after = snapshot.full_screen_text.rpartition(snapshot.status_bar)
        host.set_pseudo_cli_snapshot(
            replace(
                snapshot,
                status_bar=status,
                full_screen_text=before + status + after,
                pending_newer_count=pages.pending_newer_count,
            )
        )
        return

    current = navigation.window_check()

    async def refresh() -> None:
        if not current():
            return
        if entry is not None:
            await refresh_latest_page(navigation, key)
        elif directory is not None and navigation._can_browse(directory.platform):
            rows = await navigation.directory.list_platform_conversations(
                directory.platform, read_roster=False
            )
            view = host.pseudo_cli_snapshot()
            if (
                current()
                and navigation.current is None
                and navigation._lobby_directory is directory
                and view is not None
                and view.page_kind != "qzone"
            ):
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
    owns_window = navigation.window_check()
    page = await navigation.pages.conversation_page(key)
    current = host.pseudo_cli_snapshot()
    if (
        not owns_window()
        or navigation.current is None
        or navigation.current.key != key
        or navigation.pages.page_index
        or current is None
        or current.page_kind == "qzone"
        or current.mode != "in_conversation"
        or not navigation.allows(key)
    ):
        return
    navigation.pages.pending_newer_count = 0
    screen = render_conversation_cli(
        current.title_bar,
        replace(page, pending_newer_count=0),
        current.tools_by_category,
        host._clock.now(),
        platform=key.platform,
        user_name=host._identity.user.name,
        timezone=host._timezone,
    )
    host.set_pseudo_cli_snapshot(screen.with_request_from(current))


def unread_fingerprint(
    navigation: PlannerNavigation, unread: tuple[InboxConversation, ...]
) -> dict[ConversationKey, int]:
    """Bind routine admission to the latest allowed incoming original per window."""
    inbox = navigation.host._platform_inbox
    return {
        item.key: item.last_message_id
        for item in unread
        if inbox and inbox.allows(item.key) and navigation.directory.includes(item.key)
    }


async def natural_lobby_wakeup(
    navigation: PlannerNavigation, *, unread: tuple[InboxConversation, ...] | None, patrol: bool
) -> None:
    """空闲达到配置间隔后自然打开大厅。"""
    host = navigation.host
    if patrol and unread and not navigation._thought_active():
        entry = navigation.current
        if entry is not None and host._reply_outbox.has_pending_conversation(entry.key):
            return
        navigation.leave_idle_conversation()
    if (
        navigation.pending_lobby is not None
        or navigation.lobby_due is not None
        or navigation.pending_entry is not None
        or navigation.current is not None
        or navigation._thought_active()
        or navigation.conversation_wait is not None
        or host._pending
        or host._unanswered
        or host._priority_inbox_pending
        or host._inbox_followups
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
    motive = await navigation.motives.choose(host)
    if motive is not None:
        navigation.motives.offered = motive
        navigation.activity_at = now
        navigation.open_lobby("有新的主动联系缘由。")
        await navigation.start(unread=unread)
        return
    natural = interval > 0 and now - navigation.activity_at >= timedelta(minutes=interval)
    if not natural and minutes and not patrol:
        return
    if not navigation._can_browse():
        # Do not consume the zero-interval unread fingerprint during fatigue.
        if natural:
            navigation.activity_at = now
            navigation.open_lobby("空闲自然醒来，看看大厅里有没有想做的事。")
        return
    inbox = host._platform_inbox
    if unread is None:
        unread = (
            tuple(await asyncio.to_thread(inbox.store.list_unread_conversations)) if inbox else ()
        )
    visible = unread_fingerprint(navigation, unread)
    inbox_due = (
        bool(visible and patrol)
        if minutes
        else any(
            record_id > navigation._last_natural_unread.get(key, 0)
            for key, record_id in visible.items()
        )
    )
    if not natural and not inbox_due:
        return
    navigation.activity_at = now
    if patrol and visible:
        navigation.open_lobby("空闲巡检收件箱。")
        await navigation.start(unread=unread)
        return
    if bored:
        navigation.open_lobby("闲了一阵，去翻翻群消息或看看 QQ 空间动态，有意思再参与。")
        return
    navigation.open_lobby(
        "空闲自然醒来，看看大厅里有没有想聊或想做的事。"
        if visible
        else "空闲自然醒来，看看大厅里有没有想做的事。"
    )
