"""心跳中的 Planner 大厅、会话切换与未读角标（D340）。"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Literal

from aureus.common.time_format import format_local_time
from aureus.common.web_identity import WEB_CHANNEL_NAME
from aureus.heartbeat import thought_slot
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey, InboxConversation
from aureus.heartbeat.interaction_context import interaction_prompt
from aureus.heartbeat.interaction_page import ViewedPage
from aureus.heartbeat.lobby_motives import MotiveReview, record_dispatch
from aureus.heartbeat.memo_runtime import format_memos_prompt
from aureus.heartbeat.navigation_context import (
    directory_body,
    display_name,
    lobby_context,
    lobby_state,
)
from aureus.heartbeat.navigation_enter import ENTERED_TASK as ENTERED_TASK
from aureus.heartbeat.navigation_enter import WEB_KEY as WEB_KEY
from aureus.heartbeat.navigation_enter import destination, enter
from aureus.heartbeat.navigation_pages import NavigationPages
from aureus.heartbeat.navigation_refresh import (
    natural_lobby_wakeup,
    note_new_messages,
    unread_fingerprint,
)
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.planner_continuation import PlannerContinuation, RecallEvidence
from aureus.heartbeat.planner_navigation import (
    EnterPlatformConversation,
    LeaveConversation,
    ListPlatformConversations,
    LobbyAction,
    NavigationPlan,
    NavigationRequest,
    PlannerUiSnapshot,
    ScrollPage,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import (
    ConversationDirectory,
    DirectoryReader,
    PlatformConversationEntry,
    PlatformDirectory,
)
from aureus.heartbeat.pseudo_cli import (
    PseudoCliSnapshot,
    platform_layer_label,
    render_lobby_cli,
)
from aureus.heartbeat.pseudo_cli_context import DispatchRecorder
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.thought_runtime import format_thoughts_prompt
from aureus.safety import ACTION_CALL_ORGAN, ACTION_REPLY_TO_USER
from aureus.timeline import TimelineQuery, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)

LOBBY_TASK = "aureus-lobby"
_LOBBY_TITLE = "【当前界面】大厅（会话选择菜单）"


def _platform_title(platform: str) -> str:
    return f"【当前界面】大厅\\{platform_layer_label(platform)}"


class PlannerNavigation:
    """在心跳拍锁内保管界面和连续换房次数。"""

    def __init__(self, heartbeat: Heartbeat) -> None:
        self.host = heartbeat
        self.dispatch = DispatchRecorder(heartbeat)
        self.motives = MotiveReview(heartbeat._timeline)
        self.directory = PlatformDirectory(
            heartbeat._platform_inbox.store if heartbeat._platform_inbox else None,
            self.allows,
            self._special_accounts,
            self._web_entry,
            conversation_affinity_enabled=heartbeat._config.conversation_affinity_enabled,
        )
        self.qq_native: QQNativePlatform | None = None
        self._current: PlatformConversationEntry | None = None
        self._window_generation = 0
        self.pending_lobby: str | None = None
        self.pending_entry: EnterPlatformConversation | None = None
        self.continuation: PlannerContinuation | None = None
        self.pending_lobby_action: LobbyAction | None = None
        self.hops = 0
        self.boredom = False
        self.boredom_reply_id: int | None = None
        self.lobby_due: datetime | None = None
        self.conversation_wait: tuple[datetime, EnterPlatformConversation] | None = None
        self.pages = NavigationPages(self)
        self.activity_at: datetime | None = None
        self._last_natural_unread: dict[ConversationKey, int] = {}
        self._lobby_directory: ListPlatformConversations | None = None
        self._viewport_task: asyncio.Task[None] | None = None

    @property
    def current(self) -> PlatformConversationEntry | None:
        """Return the conversation currently occupying the foreground window."""
        return self._current

    @current.setter
    def current(self, value: PlatformConversationEntry | None) -> None:
        self._cancel_pending_reply()
        self._current = value
        if value is not None:
            self._window_generation += 1

    def _cancel_pending_reply(self) -> None:
        """An unrelated foreground turn supersedes a waiting delivery chain."""
        if (
            self.continuation
            and self.continuation.reply_delivered
            and (self.pending_entry or self.pending_lobby is not None)
        ):
            self.pending_entry = None
            self.pending_lobby = None
            self.continuation = None

    def resume_after_reply(
        self, key: ConversationKey, generation: int, continuation: PlannerContinuation
    ) -> None:
        """Queue the next decision behind background work without taking its slot."""
        host = self.host
        current = self.current
        thought = host._thought
        if (
            current is None
            or current.key != key
            or self.window_generation != generation
            or host._pending
            or host._unanswered
            or host._priority_inbox_pending
            or self.pending_entry is not None
            or self.pending_lobby is not None
            or self.pending_lobby_action is not None
            or self.conversation_wait is not None
            or (
                thought is not None
                and (
                    thought.replying_to
                    or thought.initiative is not None
                    or thought.lobby_action_continuation is not None
                    or thought.task.get_name() == LOBBY_TASK
                )
            )
            or not self._can_act()
        ):
            return
        self.continuation = replace(continuation, reply_delivered=True)
        self.pending_entry = EnterPlatformConversation(current, host._config.viewport_page_size)
        host._wake.set()

    @property
    def window_generation(self) -> int:
        """Return the monotonic generation incremented whenever a window turn takes ownership."""
        return self._window_generation

    def window_check(self) -> Callable[[], bool]:
        """Bind an asynchronous operation to this window, including same-key reentry."""
        entry = self.current
        generation = self.window_generation
        return lambda: self.current is entry and self.window_generation == generation

    def note_new_messages(self, key: ConversationKey, count: int) -> None:
        """实时刷新大厅或当前会话窗口。"""
        note_new_messages(self, key, count)

    async def refresh_after_clear(self, key: ConversationKey) -> None:
        """Invalidate frozen prompts and reproject only the cleared foreground chat."""
        self._cancel_pending_reply()
        self.continuation = None
        self.dispatch.clear()
        snapshot = self.host.pseudo_cli_snapshot()
        if self.current is not None and self.current.key == key:
            self._window_generation += 1
            current = self.window_check()
            self.pages.reset()
            try:
                page = await self.pages.conversation_page(key)
            except sqlite3.Error:
                # The reset already committed. Intake still needs its IDs to retire queued rows.
                logger.exception("工作记忆已清除，刷新当前会话视野失败")
                if current():
                    self.host.set_pseudo_cli_snapshot(None)
                return
            if current():
                self.pages.render_page(page, self.pages.title, self.pages.tools, reset_context=True)
            return
        if snapshot is not None:
            snapshot = (
                None
                if self.current is None and snapshot.mode == "in_conversation"
                else replace(snapshot, model_context_text="", request=None)
            )
        self.host.set_pseudo_cli_snapshot(snapshot)

    async def natural_lobby_wakeup(
        self, *, unread: tuple[InboxConversation, ...] | None = None, patrol: bool = False
    ) -> None:
        """根据自然巡检间隔与体感唤醒大厅。"""
        await natural_lobby_wakeup(self, unread=unread, patrol=patrol)

    def _thought_active(self) -> bool:
        return self.host._thought is not None

    def register_qq(
        self, account_id: str, groups: DirectoryReader, friends: DirectoryReader
    ) -> None:
        """绑定运行账号的 QQ 实时名单。"""
        self.directory.register("qq", account_id, {"group": groups, "private": friends})
        self.motives.invalidate()

    def platforms(self) -> tuple[str, ...]:
        """已接入并支持目录的通道。"""
        return tuple(name for name in ("qq", WEB_CHANNEL_NAME) if name in self.host._sinks)

    def _special_accounts(self):
        inbox = self.host._platform_inbox
        return inbox._special_accounts() if inbox is not None else ()

    def allows(self, key: ConversationKey) -> bool:
        """复核具体接入账号、显式会话开关和平台范围。"""
        host = self.host
        return (
            key.platform in host._sinks
            and host._session_enabled(key)
            and (key.kind == "local" or host._platform_route_allowed(key))
        )

    def observe(self, target: Perception, record: TimelineRecord) -> None:
        """当前的自然聊天也切换顶栏。"""
        self._cancel_pending_reply()
        key = social_scope(target)
        self.conversation_wait = None
        self.activity_at = self.host._clock.now()
        if self._current is None or self._current.key != key:
            self.pages.reset()
            if key == WEB_KEY:
                name = self.host._identity.user.name
            elif key.platform == "qq" and key.kind == "group":
                name = record.metadata.get("conversation_name") or key.recipient_id
            elif key.platform == "qq" and key.kind == "private":
                name = (
                    target.sender_nickname or record.metadata.get("person_name") or key.recipient_id
                )
            else:
                name = record.metadata.get("person_name") or key.recipient_id
            self._current = PlatformConversationEntry(key, name)
        self._window_generation += 1

    def _can_browse(
        self, platform: str | None = None, *, continuation: PlannerContinuation | None = None
    ) -> bool:
        """D94 leaves local Web navigation independent of the platform inbox switch."""
        reading = self.host._reading
        return (platform == WEB_CHANNEL_NAME or self.host._config.inbox_attention_enabled) and (
            reading is None
            or not reading.fatigue.high
            or bool(continuation and continuation.reply_delivered)
        )

    def _can_act(self) -> bool:
        host = self.host
        return (
            not host._halt_status.halted
            and not host._stop_requested
            and not host._maintenance_paused
            and host._permissions.check(ACTION_CALL_ORGAN).allowed
        )

    def native_allowed(self, key: ConversationKey) -> bool:
        """复核原生动作的当前窗口、平台与发送权限。"""
        return (
            self.current is not None
            and self.current.key == key
            and self._can_act()
            and self.allows(key)
            and self.host._permissions.check(ACTION_REPLY_TO_USER).allowed
        )

    def open_private(self, key: ConversationKey, name: str, count: int) -> str | Plan:
        """把已验证成员的窗口交给普通导航流程复核并进入。"""
        if self.hops >= self.host._config.planner_max_lobby_hops:
            return "已达到连续换房上限。"
        if not self._can_act() or not self.allows(key):
            return "该私聊被禁用或超出当前 QQ 允许范围。"
        return Plan(
            False,
            "",
            None,
            "打开成员私聊",
            navigation=EnterPlatformConversation(
                PlatformConversationEntry(key, name),
                count,
            ),
        )

    async def _web_entry(self) -> PlatformConversationEntry | None:
        host = self.host
        if not self.allows(WEB_KEY):
            return None
        unread = sum(p.channel == WEB_CHANNEL_NAME for p, _ in host._pending)
        unread += sum(heard.perception.channel == WEB_CHANNEL_NAME for heard in host._unanswered)
        records = await host._timeline.async_query(
            TimelineQuery(
                event_type=EVENT_MESSAGE,
                metadata={"channel": WEB_CHANNEL_NAME},
                without_metadata=(INTERNAL_REPLY_RECORD,),
                latest=True,
                limit=1,
            )
        )
        last = await host._conversation.chat_history.project(records[-1]) if records else None
        return PlatformConversationEntry(
            WEB_KEY,
            host._identity.user.name,
            unread,
            last_message_preview=last.content[:180] if last else None,
            last_timestamp=last.timestamp if last else None,
        )

    async def title(self, target: Perception | None) -> str:
        """生成当前 Planner 顶栏及其他会话的未读提示。"""
        key = social_scope(target) if target is not None else None
        rows = await self.directory.unread_overview(exclude=key)
        counts = "；".join(
            f"{row.platform} {row.unread_total} 条、{row.groups + row.private} 个会话"
            f"（群聊 {row.groups}、私聊 {row.private}）"
            + (
                "，@你/特别关心：" + "、".join(map(display_name, row.priority))
                if row.priority
                else ""
            )
            for row in rows
        )
        current = _LOBBY_TITLE
        if key is not None:
            entry = self.current
            name = entry.display_name if entry and entry.key == key else key.recipient_id
            kind = "群聊" if key.kind == "group" else "私聊"
            platform = _platform_title(key.platform)
            current = f"{platform}\\{kind}「{display_name(name)}」({key.recipient_id})"
        total = sum(row.unread_total for row in rows)
        return f"{current} ｜ 其他会话未读：共 {total} 条 {counts}"

    async def snapshot(
        self, unread_stage: AbstractContextManager[None] | None = None
    ) -> PlannerUiSnapshot:
        """只公开界面位置和全局未读数量。"""
        entry = self.current
        inbox = self.host._platform_inbox
        thought = self.host._thought
        if (
            entry is not None
            and thought is None
            and (inbox is None or inbox.active_conversation != entry.key)
        ):
            entry = None
        if entry is not None and not self.allows(entry.key):
            entry = None
        lobby = self.pending_lobby is not None or (
            thought is not None and thought.task.get_name() == LOBBY_TASK
        )
        with unread_stage if unread_stage is not None else nullcontext():
            rows = await self.directory.unread_overview()
            unread_total = sum(row.unread_total for row in rows)
        return PlannerUiSnapshot(
            mode="in_conversation" if entry else "lobby" if lobby else "idle",
            platform=entry.key.platform if entry else None,
            kind=("group" if entry.key.kind == "group" else "private") if entry else None,
            conversation_name=entry.display_name if entry else None,
            unread_total=unread_total,
        )

    async def tool(
        self, request: NavigationRequest, *, continuation: PlannerContinuation | None = None
    ) -> str | Plan:
        """目录查询和验证只返回建议，由心跳在采用时重新核对权限。"""
        if isinstance(request, ScrollPage):
            return await self.pages.scroll(request.direction)
        if isinstance(request, LobbyAction):
            if not self._can_act():
                return "当前权限或心跳状态不允许执行大厅行动。"
            return Plan(False, "", None, "已选择大厅行动", lobby_action=request)
        if isinstance(request, LeaveConversation):
            if request.open_lobby and self.hops >= self.host._config.planner_max_lobby_hops:
                request = request.model_copy(update={"open_lobby": False})
            return Plan(False, "", None, "离开会话", navigation=request)
        if request.platform not in self.platforms() or not self._can_act():
            return "该平台当前不可用。"
        if not self._can_browse(request.platform, continuation=continuation):
            return "当前不能自主翻阅收件箱。"
        current = self.window_check()
        directory = await self.directory.list_platform_conversations(request.platform)
        if (
            not current()
            or not self._can_act()
            or not self._can_browse(request.platform, continuation=continuation)
        ):
            return "当前会话目录已失效。"
        if isinstance(request, ListPlatformConversations):
            rows = self._render_platform_directory(request, directory)
            snapshot = self.host.pseudo_cli_snapshot()
            assert snapshot is not None
            return ViewedPage(
                json.dumps(
                    {
                        "screen": snapshot.full_screen_text,
                        "conversations": rows,
                        "notices": directory.notices,
                    },
                    ensure_ascii=False,
                ),
                snapshot.full_screen_text,
            )
        if self.hops >= self.host._config.planner_max_lobby_hops:
            return "已达到连续换房上限，请在当前窗口选择其他操作。"
        matches = [
            entry
            for entry in directory.entries
            if (
                (
                    entry.key.kind == request.kind
                    or (entry.key == WEB_KEY and request.kind == "private")
                )
                and entry.key.recipient_id == request.recipient_id
                and (
                    "temporary_group_id" not in request.model_fields_set
                    or entry.key.temporary_group_id == request.temporary_group_id
                )
            )
        ]
        if len(matches) > 1:
            candidates = json.dumps([entry.key.temporary_group_id for entry in matches])
            return f"有多个同号会话，请选择 temporary_group_id：{candidates}，普通私聊用 null。"
        if not matches or not self.allows(matches[0].key) or not self._can_act():
            return "未找到仍可进入的会话，请查目录后重新选择。"
        return Plan(
            False,
            "",
            None,
            "进入会话",
            navigation=EnterPlatformConversation(
                matches[0],
                request.read_count,
            ),
        )

    def _render_platform_directory(
        self,
        request: ListPlatformConversations,
        directory: ConversationDirectory,
    ) -> list[dict[str, object]]:
        """模型工具与实时目录共用相同的筛选、数量限制及画面。"""
        host = self.host
        platform, search = request.platform, request.search
        entries = [
            item.to_tool_entry()
            for item in directory.entries
            if (
                search.kind == "all"
                or search.kind == item.key.kind
                or (search.kind == "private" and item.key == WEB_KEY)
            )
            and (not search.only_unread or item.unread_count)
        ][: search.limit]
        body = directory_body(entries, directory.notices)
        tools = host._conversation.planning._lobby_tools(self.platforms())
        snapshot = render_lobby_cli(
            f"{_platform_title(platform)}\n【{platform} 收件箱 · 会话列表】",
            body,
            self.pages.group_tools(tools),
            host._clock.now(),
            platform=platform,
        )
        previous = host.pseudo_cli_snapshot()
        if previous is not None:
            snapshot = snapshot.with_request_from(previous)
        host.set_pseudo_cli_snapshot(snapshot)
        self._lobby_directory = request
        return entries

    def open_lobby(self, reason: str, *, boredom: bool = False) -> None:
        """安排一个大厅回合，复用主思考槽。"""
        self.pending_lobby = reason
        self.boredom = boredom or self.boredom
        self.host._wake.set()

    def take_continuation(self) -> PlannerContinuation | None:
        """目的窗口领取已执行动作的规划历史。"""
        continuation, self.continuation = self.continuation, None
        return continuation

    async def record_activity(
        self,
        kind: Literal["monologue", "navigation", "action"],
        summary: str,
        scope: str | None = None,
        *,
        publish: bool = True,
    ) -> None:
        """保存实际动作并触发观察页更新。"""
        host = self.host
        await host._focus_memory.record_activity(
            kind,
            summary,
            scope_label=scope,
            now=host._clock.now(),
        )
        if publish:
            host._publish_pseudo_cli_change()

    async def apply(
        self,
        navigation: NavigationPlan,
        continuation: PlannerContinuation | None = None,
    ) -> None:
        """离开会话或请求立即进入经授权的目的窗口。"""
        if not self._can_act():
            self.rest()
            return
        host = self.host
        inbox = host._platform_inbox
        if isinstance(navigation, EnterPlatformConversation) and (
            self.hops >= host._config.planner_max_lobby_hops
            or not self.allows(navigation.entry.key)
        ):
            self.rest()
            return
        if inbox is not None:
            if isinstance(navigation, LeaveConversation):
                inbox.leave()
                if inbox.residence is not None:
                    host._release_residence_batches(inbox.residence)
            else:
                host._interrupt_inbox(
                    inbox,
                    "Planner 切换会话，结束当前停留。",
                    preserve_queued=True,
                )
        self.current = None
        self.pages.reset()
        self.conversation_wait = None
        self.activity_at = host._clock.now()
        await self.render_lobby(continuation=continuation)
        self.continuation = continuation
        if isinstance(navigation, LeaveConversation):
            if continuation and not continuation.can_resume(
                host._config.planner_max_rounds, host._config.planner_max_total_calls
            ):
                self.rest()
                if continuation.terminal_wait:
                    self.wait(continuation.terminal_wait)
                return
            if navigation.open_lobby and self.hops < host._config.planner_max_lobby_hops:
                self.hops += 1
                self.open_lobby("你退出了上一个会话。")
            else:
                self.rest()
        else:
            self.hops += 1
            self.pending_entry = navigation
            host._wake.set()

    def rest(self) -> None:
        """一次导航活动结束，下一次可重新使用完整换房额度。"""
        self.current = None
        self.pages.reset()
        self.hops = 0
        self.pending_entry = None
        self.pending_lobby = None
        self.pending_lobby_action = None
        self.continuation = None
        self.boredom = False
        self.lobby_due = None
        self.conversation_wait = None
        self.activity_at = self.host._clock.now()
        self.host._thought_runtime.selected = None
        self.motives.offered = None

    def _thought_owns_current(self) -> bool:
        """Return whether the active thought slot actually owns the foreground window."""
        thought = self.host._thought
        if thought is None or self._current is None:
            return False
        if thought.navigation_opened:
            return True
        if not thought.replying_to:
            return False
        return social_scope(thought.replying_to[-1].perception) == self._current.key

    def leave_idle_conversation(
        self,
        *,
        key: ConversationKey | None = None,
        window_generation: int | None = None,
    ) -> None:
        """Release an idle window while keeping active waits, navigation, or newer turns."""
        if (
            self.conversation_wait is not None
            or self.pending_entry is not None
            or self.pending_lobby is not None
            or self.pending_lobby_action is not None
            or self.continuation is not None
        ):
            return
        if self._current is None:
            return
        if key is not None and self._current.key != key:
            return
        if window_generation is not None and self._window_generation != window_generation:
            return
        if self._thought_owns_current():
            return
        self._current = None
        self.pages.reset()
        if self.activity_at is None:
            self.activity_at = self.host._clock.now()

    async def render_lobby(
        self, *, background: bool = False, continuation: PlannerContinuation | None = None
    ) -> PseudoCliSnapshot:
        """用本地收件箱聚合生成大厅画面，查看平台时再读取实时名单。"""
        host = self.host
        browsing = self._can_browse(continuation=continuation)
        overview = (
            {row.platform: row for row in await self.directory.unread_overview()}
            if browsing
            else {}
        )
        snapshot = host.pseudo_cli_snapshot()
        if background and (
            self.current is not None
            or self._lobby_directory is not None
            or (snapshot and snapshot.page_kind == "qzone")
        ):
            assert snapshot is not None
            return snapshot
        platforms = self.platforms()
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
        if browsing and "qq" in platforms and host._config.conversation_affinity_enabled:
            rows.append(
                "想主动聊天时可用 qq_list_conversations 查看会话亲和度。"
                "条件相近时优先考虑亲和度高的会话，也可以不打扰。"
            )
        tools = host._conversation.planning._lobby_tools(platforms)
        snapshot = render_lobby_cli(
            _LOBBY_TITLE, "\n".join(rows), self.pages.group_tools(tools), host._clock.now()
        )
        previous = host.pseudo_cli_snapshot()
        if previous is not None:
            snapshot = snapshot.with_request_from(previous)
        host.set_pseudo_cli_snapshot(snapshot)
        self._lobby_directory = None
        return snapshot

    def wait(self, seconds: int) -> None:
        """定时重新打开大厅，同时释放主思考槽。"""
        self.lobby_due = self.host._clock.now() + timedelta(seconds=seconds)

    def wait_conversation(self, key: ConversationKey, seconds: int) -> bool:
        """定时重看仍获准、仍在前台的会话。"""
        self.activity_at = self.host._clock.now()
        if self.current is None or self.current.key != key:
            self.pages.reset()
            return False
        self.conversation_wait = (
            self.host._clock.now() + timedelta(seconds=seconds),
            EnterPlatformConversation(self.current, 12),
        )
        self.host._wake.set()
        return True

    def remaining(self) -> float:
        """报告距离下一个规划界面回看的秒数。"""
        due = [
            item
            for item in (
                self.lobby_due,
                self.conversation_wait[0] if self.conversation_wait else None,
            )
            if item is not None
        ]
        if not due:
            return float("inf")
        return max(0.0, (min(due) - self.host._clock.now()).total_seconds())

    async def start(self, *, unread: tuple[InboxConversation, ...] | None = None) -> None:
        """前台来信优先。随后立即打开排队的会话或大厅。"""
        host = self.host
        if host._priority_inbox_pending:
            self._cancel_pending_reply()
        if self.pending_lobby_action is not None and not self._thought_active():
            action, self.pending_lobby_action = self.pending_lobby_action, None
            if not self._can_act():
                self.rest()
                return
            await self.run_lobby_action(action)
            return
        if host._thought is not None:
            return
        now = host._clock.now()
        timed = False
        if self.conversation_wait is not None and now >= self.conversation_wait[0]:
            _, entry = self.conversation_wait
            self.conversation_wait = None
            if self.pending_entry is None and self.pending_lobby is None:
                self.pending_entry = entry
                timed = True
        if self.lobby_due is not None and now >= self.lobby_due:
            if host._unanswered or host._pending or host._priority_inbox_pending:
                return
            self.motives.offered = await self.motives.choose(host, revisit=True)
            if host._unanswered or host._pending or host._priority_inbox_pending:
                return
            self.lobby_due = None
            self.open_lobby("大厅的等待时间到了。")
        if self.pending_entry is None and self.pending_lobby is None:
            if host.pseudo_cli_snapshot() is None:
                await self.render_lobby()
            return
        if not self._can_act() or host._unanswered or host._pending:
            self.rest()
            return
        if (entry := self.pending_entry) is not None:
            self.pending_entry = None
            await enter(self, entry, timed=timed)
            return
        reason, self.pending_lobby = self.pending_lobby, None
        assert reason is not None
        if not self._can_act() or host._pending:
            self.rest()
            return
        if host._serial_organ_calls:
            host._cancel_background_images()
        self.current = None
        generation = self.window_generation
        strategy = host._current_strategy()
        thoughts = host._thought_runtime
        hint = format_thoughts_prompt(
            await thoughts.scoped_thoughts(None, lobby=True, allows=self.allows),
            lobby=True,
            selected=thoughts.selected,
        )
        memos = host._memo_runtime
        memos_hint = format_memos_prompt(await memos.list_memos(), timezone=host._timezone)
        soft_hints = await lobby_state(host, now, strategy)
        continuation = self.take_continuation() or PlannerContinuation()
        snapshot = await self.render_lobby(continuation=continuation)
        reflection = await host._reflection.snapshot()
        system_context, memories, revision = await lobby_context(host, now, reflection=reflection)
        if (
            host._priority_inbox_pending
            or host._pending
            or host._unanswered
            or generation != self.window_generation
            or not self._can_act()
        ):
            self.motives.invalidate()
            self.motives.offered = None
            return
        if continuation.working_revision is None:
            continuation = replace(continuation, working_revision=revision)
        if reflection[0] is not None:
            proof = RecallEvidence("大厅", None, (), reflection_id=reflection[0])
            if proof not in continuation.recall:
                continuation = replace(continuation, recall=(*continuation.recall, proof))
        trace = _RoundTrace(0)

        thought_slot.start(
            host,
            host._conversation.planning.plan_lobby(
                interaction_prompt(
                    memory=memories,
                    state=(f"【当前时间】{format_local_time(now, host._timezone)}", *soft_hints),
                    activity=(
                        hint,
                        memos_hint,
                        self.motives.offered.hint() if self.motives.offered else "",
                    ),
                    page=snapshot.full_screen_text,
                    trigger=reason,
                    task="查看目录并决定进入会话、等待或休息。",
                ),
                self.platforms(),
                strategy,
                partial(self.tool, continuation=continuation),
                lambda: generation == self.window_generation and self._can_act(),
                system_context=system_context,
                memo_operation=lambda operation: memos.operate(operation, self._can_act),
                memos_enabled=memos.enabled,
                record_context=record_dispatch(self.dispatch.prepare, trace),
                continuation=continuation,
                screen=snapshot.full_screen_text,
                background=(memories, *soft_hints),
            ),
            name=LOBBY_TASK,
            round_trace=trace,
            strategy=strategy,
        )
        if unread is not None and self._can_browse():
            self._last_natural_unread = {
                key: max(record_id, self._last_natural_unread.get(key, 0))
                for key, record_id in unread_fingerprint(self, unread).items()
            }

    async def run_lobby_action(self, action: LobbyAction) -> None:
        """在大厅规划释放思考槽后，使用既有动作入口。"""
        continuation = self.continuation
        self.rest()
        if continuation and not self.host._conversation.context.working_current(
            continuation.working_revision
        ):
            return
        host = self.host
        if not self._can_act() or host._pending or host._unanswered:
            return
        if action.kind == "qzone":
            platform = host._conversation.qzone
            if platform is not None:
                if platform.config.browse_enabled and platform.config.max_browses_per_day != 0:
                    await host._maybe_visit_qzone()
                elif await platform.write_available("delete"):
                    await host._maybe_visit_qzone(deletion_only=True)
        else:
            thought = None
            if action.thought_id is not None:
                rows = await host._thought_runtime.scoped_thoughts(
                    None, lobby=True, allows=self.allows
                )
                thought = next(
                    (row for row in rows if row.id == action.thought_id and row.explorable),
                    None,
                )
                if thought is None or not self._can_act():
                    self.resume_lobby_action(continuation, "探索念头已不可用。")
                    return
            await host._maybe_start_exploration(thought=thought, topic=action.topic)
        if host._thought is not None:
            thought_slot.set_lobby_continuation(host, host._thought, continuation)
        else:
            self.resume_lobby_action(continuation, "当前条件不允许启动这项行动。")

    def resume_lobby_action(self, continuation: PlannerContinuation | None, result: str) -> None:
        """行动任务已收取结果且没有来信抢占时，返回大厅继续原规划。"""
        config = self.host._config
        if continuation and continuation.terminal_wait and self._can_act():
            self.wait(continuation.terminal_wait)
            return
        if (
            continuation is not None
            and continuation.can_resume(config.planner_max_rounds, config.planner_max_total_calls)
            and self._can_act()
            and not self.host._pending
            and not self.host._unanswered
        ):
            self.continuation = continuation
            self.open_lobby(result)

    def _destination(self, key: ConversationKey) -> Perception:
        return destination(self, key)


async def planner_ui_snapshot(
    self: Heartbeat, unread_stage: AbstractContextManager[None] | None = None
) -> PlannerUiSnapshot:
    """读取控制台顶栏的脱敏快照。"""
    return await self._navigation.snapshot(unread_stage)
