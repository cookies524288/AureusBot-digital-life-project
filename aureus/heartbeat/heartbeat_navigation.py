"""心跳中的 Planner 大厅、会话切换与未读角标（D340）。"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat.conversation_round import _Heard, _RoundTrace, _Thought
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.open_loop_runtime import prompt_text
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import (
    EnterPlatformConversation,
    LeaveConversation,
    ListPlatformConversations,
    NavigationPlan,
    NavigationRequest,
    PlannerUiSnapshot,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import (
    DirectoryReader,
    PlatformConversationEntry,
    PlatformDirectory,
)
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.round_timing import RoundTiming
from aureus.heartbeat.social_observer import social_scope
from aureus.safety import ACTION_CALL_ORGAN, ACTION_REPLY_TO_USER
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

LOBBY_TASK = "aureus-lobby"
ENTERED_TASK = "aureus-navigation-conversation"
WEB_KEY = ConversationKey(WEB_CHANNEL_NAME, "", "local", WEB_USER_ID)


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
        self.hops = 0
        self.boredom = False
        self.boredom_reply_id: int | None = None
        self.lobby_due: datetime | None = None
        self.conversation_wait: tuple[datetime, EnterPlatformConversation] | None = None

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
        if self.current is None or self.current.key != key:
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
        return Plan(False, "", None, "打开成员私聊", navigation=EnterPlatformConversation(
            PlatformConversationEntry(key, name), count,
        ))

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
        if isinstance(request, LeaveConversation):
            if request.open_lobby and self.hops >= self.host._config.planner_max_lobby_hops:
                request = request.model_copy(update={"open_lobby": False})
            return Plan(False, "", None, "离开会话", navigation=request)
        if request.platform not in self.platforms() or not self._can_act():
            return "该平台当前不可用。"
        directory = await self.directory.list_platform_conversations(request.platform)
        if isinstance(request, ListPlatformConversations):
            search = request.search
            entries = [entry.to_tool_entry() for entry in directory.entries]
            rows = [
                row
                for row in entries
                if (search.kind == "all" or row["kind"] == search.kind)
                and (not search.only_unread or row["unread_count"] != 0)
            ]
            return json.dumps(
                {"conversations": rows[: search.limit], "notices": directory.notices},
                ensure_ascii=False,
            )
        if self.hops >= self.host._config.planner_max_lobby_hops:
            return Plan(False, "", None, "已达到连续换房上限")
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

    def open_lobby(self, reason: str, *, boredom: bool = False) -> None:
        """安排一个大厅回合，复用主思考槽。"""
        self.pending_lobby = reason
        self.boredom = boredom or self.boredom
        self.host._wake.set()

    async def apply(self, navigation: NavigationPlan) -> None:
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
                    inbox, "Planner 切换会话，结束当前停留。", preserve_queued=True,
                )
        self.current = None
        self.conversation_wait = None
        if isinstance(navigation, LeaveConversation):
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
        self.hops = 0
        self.pending_entry = None
        self.pending_lobby = None
        self.boredom = False
        self.lobby_due = None
        self.conversation_wait = None
        self.host._open_loop_runtime.selected = None

    def wait(self, seconds: int) -> None:
        """定时重新打开大厅，同时释放主思考槽。"""
        self.lobby_due = self.host._clock.now() + timedelta(seconds=seconds)

    def wait_conversation(self, key: ConversationKey, seconds: int) -> bool:
        """定时重看仍获准、仍在前台的会话。"""
        if self.current is None or self.current.key != key:
            return False
        self.conversation_wait = (
            self.host._clock.now() + timedelta(seconds=seconds),
            EnterPlatformConversation(self.current, 12),
        )
        self.host._wake.set()
        return True

    def remaining(self) -> float:
        """报告距离下一个规划界面回看的秒数。"""
        due = [item for item in (self.lobby_due, self.conversation_wait[0]
                                 if self.conversation_wait else None) if item is not None]
        if not due:
            return float("inf")
        return max(0.0, (min(due) - self.host._clock.now()).total_seconds())

    async def start(self) -> None:
        """前台来信优先。随后立即打开排队的会话或大厅。"""
        host = self.host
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
            return
        if not self._can_act() or host._unanswered or host._pending:
            self.rest()
            return
        if (entry := self.pending_entry) is not None:
            self.pending_entry = None
            await self._enter(entry, timed=timed)
            return
        reason, self.pending_lobby = self.pending_lobby, None
        assert reason is not None
        title = await self.title(None)
        if not self._can_act() or host._pending:
            self.rest()
            return
        self.current = None
        strategy = host._current_strategy()
        loops = host._open_loop_runtime
        hint = prompt_text(
            await loops.scoped(None, lobby=True, allows=self.allows),
            lobby=True, selected=loops.selected,
        )
        task = asyncio.create_task(
            host._conversation.planning.plan_lobby(
                title,
                "\n".join(part for part in (reason, hint) if part),
                self.platforms(),
                strategy,
                self.tool,
                self._can_act,
                host._identity.model_dump(exclude={"user"}, mode="json"),
                open_loop_operation=lambda operation: loops.operate(
                    operation, None, self._can_act,
                    completed=lambda item_id: loops.completed(host, item_id),
                ),
                open_loops_enabled=loops.enabled,
            ),
            name=LOBBY_TASK,
        )
        task.add_done_callback(host._on_thought_done)
        host._thought = _Thought(task, (), strategy)

    async def _enter(self, entry: EnterPlatformConversation, *, timed: bool = False) -> None:
        host = self.host
        key = entry.entry.key
        arrivals = host._bound_arrivals

        def allowed() -> bool:
            return self.allows(key) and self._can_act() and arrivals == host._bound_arrivals

        if not allowed():
            self.rest()
            return
        inbox = host._platform_inbox
        if key != WEB_KEY:
            if inbox is None:
                self.rest()
                return
            messages = await inbox.enter_navigation(
                key, entry.read_count, now=host._clock.now(), allowed=allowed
            )
            if messages:
                host._submit_inbox(messages)
                await host._take_in_perceptions(browsing=True, residence=inbox.residence)
                if not host._unanswered:
                    self.rest()
                    return
                self.current = entry.entry
                await host._maybe_start_thought(navigation_opened=True)
                if host._thought is None:
                    self.rest()
                return
            if inbox.active_conversation != key:
                self.rest()
                return
        if not allowed():
            self.rest()
            return
        self.current = entry.entry
        target = self._destination(key)
        if timed:
            target = replace(target, content="之前决定等待，现在到点回看。")
        record = TimelineRecord(
            id=0,
            timestamp=host._clock.now(),
            actor_type=ActorType.SYSTEM,
            event_type="conversation_recheck" if timed else "conversation_opened",
            content=target.content,
            visibility=target.visibility,
        )
        heard = _Heard(target, record, target.trust is TrustLevel.VERIFIED_USER)
        trace = _RoundTrace(
            0, timing=RoundTiming(heard.queued_at), started_at=record.timestamp,
            navigation_recheck=timed,
        )
        job = replace(
            await host._reply_job((heard,)),
            round_trace=trace,
            target_candidates=(),
            effects=None,
            can_quote=False,
            navigation_opened=True,
        )
        if inbox is not None and key != WEB_KEY:
            rows = await asyncio.to_thread(
                inbox.store.list_read_history,
                key,
                target.visibility,
                before_id=None,
                keyword=None,
                limit=entry.read_count,
            )
            job = replace(
                job,
                history=tuple(
                    TimelineRecord(
                        id=-message.id,
                        timestamp=message.timestamp,
                        actor_type=ActorType.PERSON
                        if message.direction == "incoming"
                        else ActorType.ME,
                        actor_id=message.sender_name,
                        visibility=target.visibility,
                        event_type=EVENT_MESSAGE,
                        content=message.perception.content,
                        metadata={
                            "channel": key.platform,
                            "message_id": (
                                message.perception.route.message_id
                                if message.perception.route else ""
                            ),
                            "account_id": key.account_id,
                            "recipient_id": key.recipient_id,
                            "message_type": key.kind,
                            "temporary_group_id": key.temporary_group_id,
                        },
                    )
                    for message in rows
                ),
            )
        if not allowed():
            self.current = None
            self.rest()
            return
        task = asyncio.create_task(host._conversation._think(job), name=ENTERED_TASK)
        task.add_done_callback(host._on_thought_done)
        host._thought = _Thought(
            task, (heard,), job.strategy, round_trace=trace, navigation_opened=True,
        )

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
