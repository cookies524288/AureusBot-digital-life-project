"""心跳中的 Planner 大厅、会话切换与未读角标（D340）。"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from aureus.body import EnergyTier
from aureus.common.time_format import format_local_time
from aureus.common.web_identity import WEB_CHANNEL_NAME
from aureus.heartbeat.chat_history import CHAT_EVENTS, record_route
from aureus.heartbeat.conversation_round import _Thought
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.navigation_context import lobby_context, lobby_state
from aureus.heartbeat.navigation_enter import WEB_KEY as WEB_KEY
from aureus.heartbeat.navigation_enter import enter
from aureus.heartbeat.navigation_refresh import note_new_messages
from aureus.heartbeat.open_loop_runtime import prompt_text
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_continuation import PlannerContinuation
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
from aureus.heartbeat.planner_tool_catalog import PlannerTool
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import (
    ConversationDirectory,
    DirectoryReader,
    PlatformConversationEntry,
    PlatformDirectory,
)
from aureus.heartbeat.pseudo_cli import (
    PseudoCliSnapshot,
    ViewportPage,
    render_conversation_cli,
    render_lobby_cli,
)
from aureus.heartbeat.pseudo_cli_context import model_context_text
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.social_observer import social_scope
from aureus.organs import OrganRequest
from aureus.organs.topology import resolve_task_organ
from aureus.safety import ACTION_CALL_ORGAN, ACTION_REPLY_TO_USER
from aureus.timeline import TimelineQuery, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)

LOBBY_TASK = "aureus-lobby"
ENTERED_TASK = "aureus-navigation-conversation"


class PlannerNavigation:
    """在心跳拍锁内保管界面和连续换房次数。"""

    def __init__(self, heartbeat: Heartbeat) -> None:
        self.host = heartbeat
        self.directory = PlatformDirectory(
            heartbeat._platform_inbox.store if heartbeat._platform_inbox else None,
            self.allows,
            self._special_accounts,
            self._web_entry,
        )
        self.qq_native: QQNativePlatform | None = None
        self.current: PlatformConversationEntry | None = None
        self.pending_lobby: str | None = None
        self.pending_entry: EnterPlatformConversation | None = None
        self.continuation: PlannerContinuation | None = None
        self.pending_lobby_action: LobbyAction | None = None
        self.hops = 0
        self.boredom = False
        self.boredom_reply_id: int | None = None
        self.lobby_due: datetime | None = None
        self.conversation_wait: tuple[datetime, EnterPlatformConversation] | None = None
        self.page_anchor: int | None = None
        self._page_title = ""
        self._page_tools: tuple[PlannerTool, ...] = ()
        self.page_index = 0
        self.page_hops = 0
        self.pending_newer_count = 0
        self.last_scroll_note: str | None = None
        self.activity_at: datetime | None = None
        self._last_natural_unread: frozenset[tuple[ConversationKey, int, datetime | None]] = (
            frozenset()
        )
        self._focus_review_ids: set[int] = set()
        self._lobby_directory: ListPlatformConversations | None = None
        self._viewport_task: asyncio.Task[None] | None = None

    def note_new_messages(self, key: ConversationKey, count: int) -> None:
        """实时刷新大厅或当前会话窗口。"""
        note_new_messages(self, key, count)

    def begin_round(self) -> None:
        """重置当前会话在新 Planner 轮次内的翻页计数。"""
        self.page_hops = 0

    async def natural_lobby_wakeup(self) -> None:
        """空闲达到配置间隔后自然打开大厅。"""
        host = self.host
        if (
            self.pending_lobby is not None
            or self.pending_entry is not None
            or self.current is not None
            or self._thought_active()
        ):
            return
        if (
            host._halt_status.halted
            or host._stop_requested
            or host._maintenance_paused
            or host._config.roleplay_mode
            or not self._can_act()
            or host._current_strategy().effective_tier is EnergyTier.OVERDRAFT
        ):
            return
        reading = host._reading
        if reading is not None and reading.sleep.night:
            return
        now = host._clock.now()
        if self.activity_at is None:
            self.activity_at = now
            return
        minutes = host._config.lobby_idle_wakeup_minutes
        if minutes > 0 and now - self.activity_at < timedelta(minutes=minutes):
            return
        entries = await self.directory.local_entries()
        unread = frozenset(
            (key, entry.unread_count, entry.last_timestamp)
            for key, entry in entries.items()
            if entry.unread_count
        )
        if minutes == 0:
            fresh_unread = unread - self._last_natural_unread
            self._last_natural_unread = unread
            if not fresh_unread:
                return
            unread = fresh_unread
        else:
            self._last_natural_unread = unread
        self.activity_at = now
        self.open_lobby(
            "空闲自然醒来，看看大厅里有没有想聊或想做的事。"
            if unread
            else "空闲自然醒来，看看大厅里有没有想做的事。"
        )

    def _thought_active(self) -> bool:
        return self.host._thought is not None

    def register_qq(
        self, account_id: str, groups: DirectoryReader, friends: DirectoryReader
    ) -> None:
        """绑定运行账号的 QQ 实时名单。"""
        self.directory.register("qq", account_id, {"group": groups, "private": friends})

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
        key = social_scope(target)
        self.conversation_wait = None
        self.activity_at = self.host._clock.now()
        if self.current is None or self.current.key != key:
            self.page_index = self.page_hops = self.pending_newer_count = 0
            self.page_anchor = None
            self.last_scroll_note = None
            name = (
                self.host._identity.user.name
                if key == WEB_KEY
                else record.metadata.get("person_name") or key.recipient_id
            )
            self.current = PlatformConversationEntry(key, name)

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
                latest=True,
                limit=1,
            )
        )
        last = records[-1] if records else None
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
            + ("，@你/特别关心：" + "、".join(row.priority) if row.priority else "")
            for row in rows
        )
        current = "大厅"
        if key is not None:
            entry = self.current
            name = entry.display_name if entry and entry.key == key else key.recipient_id
            kind = "群聊" if key.kind == "group" else "私聊"
            current = f"{key.platform} {kind}「{name}」({key.recipient_id})"
        total = sum(row.unread_total for row in rows)
        return f"【当前界面】{current} ｜ 其他会话未读：共 {total} 条 {counts}"

    async def snapshot(self) -> PlannerUiSnapshot:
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
        rows = await self.directory.unread_overview()
        return PlannerUiSnapshot(
            mode="in_conversation" if entry else "lobby" if lobby else "idle",
            platform=entry.key.platform if entry else None,
            kind=("group" if entry.key.kind == "group" else "private") if entry else None,
            conversation_name=entry.display_name if entry else None,
            unread_total=sum(row.unread_total for row in rows),
        )

    async def tool(self, request: NavigationRequest) -> str | Plan:
        """目录查询和验证只返回建议，由心跳在采用时重新核对权限。"""
        if isinstance(request, ScrollPage):
            return await self.scroll(request.direction)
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
        directory = await self.directory.list_platform_conversations(request.platform)
        if isinstance(request, ListPlatformConversations):
            rows = self._render_platform_directory(request, directory)
            snapshot = self.host.pseudo_cli_snapshot()
            assert snapshot is not None
            return json.dumps(
                {"conversations": rows, "notices": directory.notices,
                 "screen": snapshot.full_screen_text},
                ensure_ascii=False,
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
        self, request: ListPlatformConversations, directory: ConversationDirectory,
    ) -> list[dict[str, object]]:
        """模型工具与实时目录共用相同的筛选、数量限制及画面。"""
        host = self.host
        platform, search = request.platform, request.search
        entries = [
            item.to_tool_entry() for item in directory.entries
            if (search.kind == "all" or search.kind == item.key.kind
                or (search.kind == "private" and item.key == WEB_KEY))
            and (not search.only_unread or item.unread_count)
        ][:search.limit]
        rows = [
            f"{entry['display_name']} [{entry['kind']}] ({entry['recipient_id']}) "
            f"未读 {entry['unread_count']}"
            for entry in entries
        ]
        rows.extend(directory.notices)
        body = "\n".join(rows) if rows else "当前没有可用会话。"
        title = f"【当前界面】{platform} 收件箱"
        tools = host._conversation.planning._lobby_tools(self.platforms())
        snapshot = render_lobby_cli(
            f"{title}\n【{platform} 收件箱 · 会话列表】",
            body,
            self.group_tools(tools),
            host._clock.now(),
        )
        previous = host.pseudo_cli_snapshot()
        if previous is not None:
            snapshot = replace(snapshot, model_context_text=previous.model_context_text)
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

    async def scroll(self, direction: str) -> str:
        """翻页后直接将新的屏幕交还给同一轮 Planner。"""
        result = await self.navigate_page(direction)
        return result if isinstance(result, str) else result[1].full_screen_text

    async def navigate_page(
        self, direction: str
    ) -> tuple[ViewportPage, PseudoCliSnapshot] | str:
        """为当前 Planner 轮翻页并发布一次新屏幕。"""
        if self.current is None or not self._can_act() or not self.allows(self.current.key):
            return "当前会话不可用。"
        if self.page_hops >= self.host._config.viewport_max_page_hops:
            return "本轮翻页次数已到上限。"
        key = self.current.key
        old = await self.conversation_page(key) if direction == "older" else None
        self.page_hops += 1
        if old is not None and old.has_older:
            if self.page_index == 0:
                self.page_anchor = old.messages[-1].id + 1
            self.page_index += 1
            self.last_scroll_note = "已翻到更早一页"
        elif direction == "older":
            self.last_scroll_note = "已到最早消息"
        else:
            self.page_index = 0 if direction == "latest" else max(0, self.page_index - 1)
            if self.page_index == 0:
                self.page_anchor = None
                self.pending_newer_count = 0
            self.last_scroll_note = "已回到最新页" if not self.page_index else "已翻到较新一页"
        page = await self.conversation_page(key)
        await self.record_activity(
            "navigation", self.last_scroll_note, key.recipient_id, publish=False
        )
        self.review_page(page)
        return page, self.render_page(page, self._page_title, self._page_tools)

    async def conversation_page(self, key: ConversationKey) -> ViewportPage:
        """沿用聊天原件投影，旧页的锚点固定在离开最新页时。"""
        count = self.host._config.viewport_page_size
        fields = {"channel": key.platform}
        if key.kind != "local":
            fields.update(
                account_id=key.account_id, message_type=key.kind, recipient_id=key.recipient_id
            )
            if key.temporary_group_id is not None:
                fields["temporary_group_id"] = key.temporary_group_id
        limit = (self.page_index + 1) * count
        query_fields: dict[str, str | int | float | bool | None] = {
            field: value for field, value in fields.items() if value is not None
        }
        before = self.page_anchor
        route = None if key.kind == "local" else key
        newest: list[TimelineRecord] = []
        while len(newest) <= limit:
            records = await self.host._timeline.async_query(
                TimelineQuery(
                    event_types=CHAT_EVENTS,
                    metadata=query_fields,
                    latest=True,
                    limit=limit + 1,
                    before_id=before,
                )
            )
            for row in reversed(records):
                if record_route(row) != route:
                    continue
                projected = await self.host._conversation.chat_history.project(row)
                if projected is not None and projected.event_type == EVENT_MESSAGE:
                    newest.append(projected)
                    if len(newest) > limit:
                        break
            if len(records) <= limit:
                break
            before = records[0].id
        rows = list(reversed(newest))
        end = max(0, len(rows) - count * self.page_index)
        start = max(0, end - count)
        scope = self.current.display_name if self.current else key.recipient_id
        return ViewportPage(
            scope,
            self.page_index,
            None,
            start > 0,
            self.page_index > 0,
            self.pending_newer_count,
            self.last_scroll_note,
            tuple(rows[start:end]),
        )

    def render_page(
        self, page: ViewportPage, title: str, tools: tuple[PlannerTool, ...]
    ) -> PseudoCliSnapshot:
        """使用本次真实工具目录发布模型窗口。"""
        self._page_title = title
        self._page_tools = tools
        snapshot = render_conversation_cli(
            title, page, self.group_tools(tools), self.host._clock.now(),
            user_name=self.host._identity.user.name, timezone=self.host._timezone,
        )
        previous = self.host.pseudo_cli_snapshot()
        if previous is not None:
            snapshot = replace(snapshot, model_context_text=previous.model_context_text)
        self.host.set_pseudo_cli_snapshot(snapshot)
        return snapshot

    def record_model_context(self, request: OrganRequest) -> None:
        """保存实际发出的请求，剔除身份和人设后供观察页展示。"""
        snapshot = self.host.pseudo_cli_snapshot()
        if snapshot is not None:
            text = model_context_text(request, self.host._prompts)
            self.host._pseudo_cli_snapshot = replace(snapshot, model_context_text=text)
            self.host._publish_pseudo_cli_change()

    @staticmethod
    def group_tools(tools: tuple[PlannerTool, ...]) -> dict[str, list[dict[str, str]]]:
        """复用工具定义上的名称、说明与分类。"""
        groups: dict[str, list[dict[str, str]]] = {}
        for tool in tools:
            groups.setdefault(tool.category, []).append(
                {"name": tool.name, "description": tool.brief or tool.description}
            )
        return groups

    def review_page(self, page: ViewportPage) -> None:
        """后台筛选不占用主思考槽。"""
        host = self.host
        available = host._available_organs
        if (
            not host._config.focus_working_memory_enabled
            or not page.messages
            or not self._can_act()
            or resolve_task_organ("focus", "working_memory_focus", available) not in available
        ):
            return

        records = tuple(
            record for record in page.messages if record.id not in self._focus_review_ids
        )
        record_ids = tuple(record.id for record in records)
        if not record_ids:
            return
        self._focus_review_ids.update(record_ids)

        async def review() -> None:
            try:
                await host._focus_memory.select_page(
                    records,
                    scope_label=page.scope_label,
                    user_name=host._identity.user.name,
                    timezone=host._timezone,
                    preference=host._current_strategy().model_preference,
                    now=host._clock.now(),
                    call=host._call_organ,
                )
            except Exception:
                logger.exception("focus 当前页审阅失败")
                return
            host._publish_pseudo_cli_change()

        task = asyncio.create_task(review(), name="aureus-focus-page")
        host._focus_tasks.add(task)

        def finished(completed: asyncio.Task[None]) -> None:
            host._focus_tasks.discard(completed)
            self._focus_review_ids.difference_update(record_ids)
            if completed.cancelled():
                return
            error = completed.exception()
            if error is not None:
                logger.error("focus 审阅后台任务失败", exc_info=error)

        task.add_done_callback(finished)

    async def record_activity(
        self, kind: Literal["tool", "navigation", "state"], summary: str,
        scope: str | None = None, *, publish: bool = True,
    ) -> None:
        """保存实际动作并触发观察页更新。"""
        host = self.host
        if host._config.focus_working_memory_enabled:
            await host._focus_memory.record_activity(
                kind,
                summary,
                scope_label=scope,
                now=host._clock.now(),
            )
            if publish:
                host._publish_pseudo_cli_change()

    async def apply(
        self, navigation: NavigationPlan, continuation: PlannerContinuation | None = None,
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
                host._sync_conversation_weariness(inbox)
            else:
                host._interrupt_inbox(
                    inbox,
                    "Planner 切换会话，结束当前停留。",
                    preserve_queued=True,
                )
        self.current = None
        self.page_index = self.page_hops = self.pending_newer_count = 0
        self.last_scroll_note = None
        self.page_anchor = None
        self.conversation_wait = None
        self.activity_at = host._clock.now()
        await self.render_lobby()
        self.continuation = continuation
        if isinstance(navigation, LeaveConversation):
            await self.record_activity("navigation", "离开会话返回大厅")
            if continuation and not continuation.can_resume(
                host._config.planner_max_rounds, host._config.planner_max_total_calls
            ):
                self.rest()
                if continuation.terminal_wait:
                    self.wait(continuation.terminal_wait)
                return
            if continuation or (
                navigation.open_lobby and self.hops < host._config.planner_max_lobby_hops
            ):
                self.hops += 1
                self.open_lobby("你退出了上一个会话。")
            else:
                self.rest()
        else:
            self.hops += 1
            self.pending_entry = navigation
            host._wake.set()
            await self.record_activity(
                "navigation",
                f"进入「{navigation.entry.display_name}」",
                navigation.entry.display_name,
            )

    def rest(self) -> None:
        """一次导航活动结束，下一次可重新使用完整换房额度。"""
        self.current = None
        self.page_index = 0
        self.page_hops = 0
        self.pending_newer_count = 0
        self.page_anchor = None
        self.last_scroll_note = None
        self.hops = 0
        self.pending_entry = None
        self.pending_lobby = None
        self.pending_lobby_action = None
        self.continuation = None
        self.boredom = False
        self.lobby_due = None
        self.conversation_wait = None
        self.activity_at = self.host._clock.now()
        self.host._open_loop_runtime.selected = None

    def leave_idle_conversation(self) -> None:
        """自然会话收尾时释放窗口，保留等待或导航队列。"""
        if (
            self.conversation_wait is not None
            or self.pending_entry is not None
            or self.pending_lobby is not None
        ):
            return
        self.current = None
        self.page_index = 0
        self.page_hops = 0
        self.pending_newer_count = 0
        self.page_anchor = None
        self.last_scroll_note = None

    async def render_lobby(
        self, *, background: bool = False
    ) -> PseudoCliSnapshot:
        """用本地收件箱聚合生成大厅画面，查看平台时再读取实时名单。"""
        host = self.host
        overview = {row.platform: row for row in await self.directory.unread_overview()}
        if (
            background and (self.current is not None or self._lobby_directory is not None)
        ):
            snapshot = host.pseudo_cli_snapshot()
            assert snapshot is not None
            return snapshot
        platforms = self.platforms()
        rows = ["【收件箱】"]
        for platform in platforms:
            row = overview.get(platform)
            count = row.unread_total if row is not None else 0
            priority = "、".join(row.priority) if row is not None else ""
            rows.append(
                f"{platform} 未读 {count} 条" + (f" · 优先提醒：{priority}" if priority else "")
            )
        tools = host._conversation.planning._lobby_tools(platforms)
        snapshot = render_lobby_cli(
            "【当前界面】大厅", "\n".join(rows), self.group_tools(tools), host._clock.now()
        )
        previous = host.pseudo_cli_snapshot()
        if previous is not None:
            snapshot = replace(snapshot, model_context_text=previous.model_context_text)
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
            self.page_index = self.page_hops = self.pending_newer_count = 0
            self.page_anchor = None
            self.last_scroll_note = None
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

    async def start(self) -> None:
        """前台来信优先。随后立即打开排队的会话或大厅。"""
        host = self.host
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
        self.current = None
        strategy = host._current_strategy()
        loops = host._open_loop_runtime
        hint = prompt_text(
            await loops.scoped(None, lobby=True, allows=self.allows),
            lobby=True,
            selected=loops.selected,
        )
        soft_hints = await lobby_state(host, now, strategy)
        snapshot = await self.render_lobby()
        system_context, memories = await lobby_context(host, now)
        task = asyncio.create_task(
            host._conversation.planning.plan_lobby(
                "\n\n".join(
                    part for part in (
                        memories,
                        hint,
                        f"【当前时间】{format_local_time(now, host._timezone)}",
                        *soft_hints,
                        snapshot.full_screen_text,
                        f"大厅触发原因：{reason}",
                    ) if part
                ),
                self.platforms(),
                strategy,
                self.tool,
                self._can_act,
                system_context=system_context,
                open_loop_operation=lambda operation: loops.operate(
                    operation,
                    None,
                    self._can_act,
                    completed=lambda item_id: loops.completed(host, item_id),
                ),
                open_loops_enabled=loops.enabled,
                record_context=self.record_model_context,
                continuation=self.take_continuation(),
                screen=snapshot.full_screen_text,
            ),
            name=LOBBY_TASK,
        )
        task.add_done_callback(host._on_thought_done)
        host._thought = _Thought(task, (), strategy)

    async def run_lobby_action(self, action: LobbyAction) -> None:
        """在大厅规划释放思考槽后，使用既有动作入口。"""
        continuation = self.continuation
        self.rest()
        host = self.host
        if not self._can_act() or host._pending or host._unanswered:
            return
        if action.kind == "qzone":
            platform = host._conversation.qzone
            if platform is not None and platform.config.browse_enabled:
                await host._maybe_visit_qzone()
        else:
            open_loop = None
            if action.open_loop_id is not None:
                rows = await host._open_loop_runtime.scoped(None, lobby=True, allows=self.allows)
                open_loop = next(
                    (row for row in rows
                     if row.id == action.open_loop_id and row.kind == "curiosity"),
                    None,
                )
                if open_loop is None or not self._can_act():
                    self.resume_lobby_action(continuation, "探索事项已不可用。")
                    return
            await host._maybe_start_exploration(open_loop=open_loop, topic=action.topic)
        if host._thought is not None:
            host._thought = replace(host._thought, lobby_action_continuation=continuation)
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
            and self._can_act() and not self.host._pending and not self.host._unanswered
        ):
            self.continuation = continuation
            self.open_lobby(result)

    def _destination(self, key: ConversationKey) -> Perception:
        host = self.host
        route = (
            None
            if key.kind == "local"
            else MessageRoute(
                key.account_id,
                key.kind,
                key.recipient_id,
                "",
                key.temporary_group_id,
            )
        )
        owner = key == WEB_KEY or (
            key.kind == "private"
            and key.temporary_group_id is None
            and host._people is not None
            and (person := host._people.find(key.platform, key.recipient_id)) is not None
            and person.is_user
        )
        return Perception(
            key.platform,
            key.recipient_id,
            "你主动打开了聊天窗口。",
            VisibilityScope.GROUP
            if key.kind == "group"
            else (VisibilityScope.USER_ONLY if owner else VisibilityScope.PRIVATE),
            TrustLevel.VERIFIED_USER if owner else TrustLevel.VERIFIED_CONTACT,
            route=route,
        )


async def planner_ui_snapshot(self: Heartbeat) -> PlannerUiSnapshot:
    """读取控制台顶栏的脱敏快照。"""
    return await self._navigation.snapshot()
