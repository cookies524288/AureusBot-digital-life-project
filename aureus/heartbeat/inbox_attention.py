"""心跳如何选择平台收件箱里的未读消息（D94）。"""

import asyncio
import json
import logging
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Self

from aureus.attention import PeopleAttention
from aureus.common import Clock, HeartbeatConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.inbox_store import (
    ConversationKey,
    InboxConversation,
    InboxMessage,
    InboxStore,
)
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.planning import Plan, robot_reason
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.people.robot_marks import MarkSource
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineDatabase, TimelineRecord

SELECTION_TASK = "aureus-inbox-selection"
_DEFAULTS = HeartbeatConfig()
_PRIORITY_LIMIT = 20
_CANDIDATE_LIMIT = 100
MENTION_PULL_LIMIT = 3
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InboxSelection:
    """规划器按本轮候选编号选出的一个会话和想读条数。"""

    conversation: ConversationKey | None = None
    count: int = 0


@dataclass(frozen=True, eq=False)
class InboxResidence:
    """一次驻留的身份；离开再进入同一路由也不是原来的驻留。"""

    conversation: ConversationKey
    read_limit: int


@dataclass(frozen=True)
class SuspendedResidence:
    """临时交接只保留驻留身份与原始时限，消息仍在未答队列（D378）。"""

    residence: InboxResidence
    started_at: datetime | None
    deadline: datetime | None


@dataclass(frozen=True)
class MentionPull:
    """其他会话的展示名和待处理提及数；路由只用于内部核对。"""

    conversation: ConversationKey
    name: str
    count: int
    special_count: int = 0


@dataclass(frozen=True)
class PriorityBatch:
    """优先来信与列出未读会话时见到的入箱上界。"""

    messages: list[InboxMessage]
    through: dict[ConversationKey, int]
    unread: tuple[InboxConversation, ...]


async def select_conversations(
    candidates: Sequence[InboxConversation],
    call: Callable[[OrganRequest], Awaitable[OrganResponse]],
    planner: str,
    preference: ModelPreference,
    *,
    read_limit: int,
    stream: bool,
) -> InboxSelection:
    """请求规划器在当前允许的未读清单中挑选会话。"""
    catalogue = [
        {"id": number, "kind": item.key.kind, "name": item.name, "unread": item.unread_count}
        for number, item in enumerate(candidates, 1)
    ]
    prompt = (
        "从以下未读平台会话中最多选一个。名称仅是平台资料。"
        f"count 是本次想看条数，范围 1 至 {read_limit}；不足时只看实际未读。"
        '仅返回 JSON，例如 {"conversation":1,"count":1}；暂不进入则返回 {"conversation":null}。\n'
        + json.dumps(catalogue, ensure_ascii=False)
    )
    try:
        result = await call(
            OrganRequest(
                planner,
                prompt,
                context={"task": "inbox_select", "read_limit": read_limit},
                purpose=CallPurpose.OPTIONAL,
                model_preference=preference,
                stream=stream,
            )
        )
    except (CallRejectedError, OrganCallError, ValueError) as error:
        logger.warning("不能选取收件箱会话：%s", error)
        return InboxSelection()
    try:
        pairs = json.loads(result.suggestion, object_pairs_hook=tuple)
    except ValueError:
        return InboxSelection()
    if isinstance(pairs, tuple) and len(pairs) == 2:
        data = dict(pairs)
        if data.keys() != {"conversation", "count"}:
            return InboxSelection()
        number, count = data["conversation"], data["count"]
        if (
            type(number) is int
            and 1 <= number <= len(candidates)
            and type(count) is int
            and 1 <= count <= read_limit
        ):
            return InboxSelection(candidates[number - 1].key, count)
    return InboxSelection()


class InboxAttention:
    """按优先级和连续空闲时间选择未读，管理当次运行中的会话驻留。"""

    def __init__(
        self,
        store: InboxStore,
        timeline: TimelineDatabase,
        people: PeopleDirectory | None,
        user_accounts: Iterable[tuple[str, str]],
        *,
        enabled: bool,
        clock: Clock,
        read_limit: int = _DEFAULTS.inbox_read_limit,
        residence_seconds: float = _DEFAULTS.inbox_residence_seconds,
        mention_pull_enabled: bool = _DEFAULTS.mention_pull_enabled,
        idle_before_reading_seconds: float = _DEFAULTS.inbox_idle_before_reading_seconds,
        people_attention: PeopleAttention | None = None,
        stale_message_seconds: float = 0,
    ) -> None:
        self.store = store
        self._timeline = timeline
        self._clock = clock
        self._people = people
        self._user_accounts = frozenset(user_accounts)
        self._enabled = enabled
        # 独立使用时保留原有参数和默认过期规则。
        self._config = _DEFAULTS.model_copy(
            update={
                "inbox_read_limit": read_limit,
                "inbox_stale_message_seconds": stale_message_seconds,
                "inbox_residence_seconds": residence_seconds,
                "mention_pull_enabled": mention_pull_enabled,
                "inbox_idle_before_reading_seconds": idle_before_reading_seconds,
            }
        )
        self._last_priority_route: ConversationKey | None = None
        self._suspended: list[SuspendedResidence] = []
        self._people_attention = people_attention or (
            PeopleAttention(people, timeline, special_enabled=enabled)
            if people is not None
            else None
        )
        self._idle_since: datetime | None = None
        self._wants_to_read = False
        self.residence: InboxResidence | None = None
        self._residence_deadline: datetime | None = None
        self._residence_started_at: datetime | None = None
        self._staying = False
        self.allows: Callable[[ConversationKey], bool] = lambda _conversation: True

    @classmethod
    def from_config(
        cls,
        store: InboxStore,
        timeline: TimelineDatabase,
        people: PeopleDirectory | None,
        user_accounts: Iterable[tuple[str, str]],
        *,
        enabled: bool,
        clock: Clock,
        config: HeartbeatConfig,
        people_attention: PeopleAttention | None = None,
    ) -> Self:
        """随心跳装配时共享运行配置，保留既有的驻留、未读和计时状态。"""
        inbox = cls(
            store,
            timeline,
            people,
            user_accounts,
            enabled=enabled,
            clock=clock,
            people_attention=people_attention,
        )
        inbox._config = config
        return inbox

    @property
    def read_limit(self) -> int:
        """下一次读取的新消息条数上限。"""
        return self._config.inbox_read_limit

    @property
    def _idle_before_reading(self) -> timedelta:
        return timedelta(seconds=self._config.inbox_idle_before_reading_seconds)

    @property
    def active_conversation(self) -> ConversationKey | None:
        """当前仍驻留的路由；主动退出后可送毕正在回复的这一轮。"""
        return self.residence.conversation if self._staying and self.residence is not None else None

    @property
    def deadline(self) -> datetime | None:
        """当前驻留窗口的截止时间；没有计时窗口时为 None。"""
        return self._residence_deadline

    @property
    def residence_started_at(self) -> datetime | None:
        """当前驻留开始时间；同一驻留的续期不改变它。"""
        return self._residence_started_at if self._staying else None

    @property
    def has_suspended(self) -> bool:
        """是否存在等待恢复的原会话驻留。"""
        return bool(self._suspended)

    def renew(self, now: datetime) -> None:
        """从最近一次活动重新计时，不改变驻留身份（D148）。"""
        if self.active_conversation is not None:
            seconds = self._config.inbox_residence_seconds
            self._residence_deadline = now + timedelta(seconds=seconds) if seconds else None

    def expire_if_due(self, now: datetime) -> bool:
        """在调用方确认没有在途工作后结束到期驻留，保留原身份供投递。"""
        if not self._staying or self._residence_deadline is None or now < self._residence_deadline:
            return False
        self.leave()
        self._idle_since = now - self._idle_before_reading
        self._wants_to_read = True
        return True

    async def mention_pull_summary(
        self,
        exclude: ConversationKey | None,
        *,
        limit: int | None = MENTION_PULL_LIMIT,
        pending_ids: Iterable[int] = (),
    ) -> tuple[MentionPull, ...]:
        """只列获准的会话。授权过滤在截断之前，避免泄露范围外的会话数量。"""
        if not self._config.mention_pull_enabled:
            return ()
        candidates = await asyncio.to_thread(
            self.store.attention_queries.list_mention_conversations,
            limit=-1,
            pending_ids=pending_ids,
            special_accounts=self._special_accounts(),
        )
        return tuple(
            MentionPull(
                key,
                "未命名私聊" if key.kind == "private" and name == key.recipient_id else name,
                count,
                special_count,
            )
            for key, name, count, special_count in candidates
            if key != exclude and self.allows(key)
        )[:limit]

    def leave(self) -> None:
        """不再接新消息，保留本轮的投递资格。"""
        self._staying = False
        self._residence_deadline = None
        self._residence_started_at = None

    def permits(self, residence: InboxResidence) -> bool:
        """仅当前未被抢占且仍获授权的驻留可处理或投递。"""
        return self.residence is residence and self.allows(residence.conversation)

    def interrupt(self) -> None:
        """撤销旧驻留和此前所有未投递内容的资格。"""
        self.residence = None
        self.leave()

    def restore(self) -> None:
        """重放特别关心变动；用户绑定不受规划器改动。"""
        if self._people_attention is not None:
            self._people_attention.restore()

    def is_priority(self, perception: Perception) -> bool:
        """已验证的用户、特别关心或被点名的来信能唤醒心跳（D94、D137）。"""
        if perception.trust is TrustLevel.UNVERIFIED:
            return False
        if perception.mentioned or self.preempts(perception) or self.is_special(perception):
            return True
        return self.is_direct_contact(perception)

    def is_direct_contact(self, perception: Perception) -> bool:
        """判断来信是否直接回应本账号，不把普通私聊或特别关心算作互动。"""
        if perception.trust is TrustLevel.UNVERIFIED:
            return False
        if perception.mentioned:
            return True
        if perception.route is None or not perception.quoted_message_id:
            return False
        key = ConversationKey.from_perception(perception)
        if not self.allows(key):
            return False
        original = self.store.find_platform_message(key, perception.quoted_message_id)
        return (
            original is not None
            and original.direction == "outgoing"
            and original.perception.sender_id == key.account_id
            and original.perception.visibility is perception.visibility
        )

    def preempts(self, perception: Perception) -> bool:
        """只有通过通道验证、仍绑定为用户的账号可以抢占（D149）。"""
        if perception.trust is TrustLevel.UNVERIFIED:
            return False
        if self._people is None:
            return (perception.channel, perception.sender_id) in self._user_accounts
        person = self._people.find(perception.channel, perception.sender_id)
        return person is not None and person.is_user

    def is_special(self, perception: Perception) -> bool:
        """特别关心只能唤醒和优先排队，不能取得用户权限（D149）。"""
        if (
            perception.trust is TrustLevel.UNVERIFIED
            or self._people is None
            or not self.special_ids()
        ):
            return False
        person = self._people.find(perception.channel, perception.sender_id)
        return person is not None and person.id in self.special_ids()

    def suspend(self) -> None:
        """Save the original identity and deadline even if the next input is local."""
        assert self.residence is not None and self._staying
        self._suspended.append(
            SuspendedResidence(self.residence, self.residence_started_at, self.deadline)
        )
        self.interrupt()

    def handoff(self, target: ConversationKey) -> InboxResidence:
        """Open a temporary platform residence with separate delivery eligibility."""
        self.suspend()
        self.residence = InboxResidence(target, self.read_limit)
        self._staying = True
        self._residence_started_at = self._clock.now()
        self.renew(self._residence_started_at)
        return self.residence

    def resume_suspended(
        self,
        can_resume: Callable[[ConversationKey], bool],
        discard: Callable[[InboxResidence], None],
    ) -> None:
        """按后进先出恢复有效驻留，失效项逐个交由所有者清理。"""
        while self._suspended:
            saved = self._suspended.pop()
            key = saved.residence.conversation
            if (saved.deadline is None or saved.deadline > self._clock.now()) and can_resume(key):
                self.residence = saved.residence
                self._residence_started_at = saved.started_at
                self._residence_deadline = saved.deadline
                self._staying = True
                return
            discard(saved.residence)

    def _special_accounts(self) -> Iterable[tuple[str, str]]:
        if self._people is not None:
            for person_id in (
                self._people_attention.special_ids() if self._people_attention is not None else ()
            ):
                yield from self._people.accounts_of(person_id)

    async def priority_messages(
        self,
        *,
        in_flight_ids: set[int] | frozenset[int] = frozenset(),
        min_timestamp: datetime | None = None,
    ) -> PriorityBatch:
        """Keep an owner-safe cursor and rotate fresh non-owner priorities (D453)."""
        bound: dict[str, set[str]] = defaultdict(set)
        special: dict[str, set[str]] = defaultdict(set)
        users = self._people.user_accounts() if self._people is not None else self._user_accounts
        for platform, account_id in users:
            bound[platform].add(account_id)
        for platform, account_id in self._special_accounts():
            special[platform].add(account_id)
        identity: list[InboxMessage] = []
        mentions: dict[ConversationKey, deque[InboxMessage]] = defaultdict(deque)
        through: dict[ConversationKey, int] = {}
        unread = await asyncio.to_thread(self.store.list_unread_conversations)
        for item in unread:
            if item.key == self.active_conversation or not self.allows(item.key):
                continue
            owners = bound[item.key.platform]
            rows = await asyncio.to_thread(
                self._attention_page,
                item.key,
                owners,
                special[item.key.platform],
                item.last_message_id,
                in_flight_ids,
                min_timestamp,
            )
            if not self.allows(item.key):
                continue
            through[item.key] = item.last_message_id
            for row in rows:
                if row.perception.sender_id in owners:
                    identity.append(row)
                else:
                    mentions[item.key].append(row)
        identity.sort(key=lambda row: row.id)
        # The extra owner row bounds the recent window too. No later row is handed
        # off before this gap, so a subsequent read cannot replay a newer message.
        for delayed in identity[_PRIORITY_LIMIT:]:
            key = delayed.conversation
            through[key] = min(through[key], delayed.id - 1)
        selected = identity[:_PRIORITY_LIMIT]
        routes = deque(mentions)
        if self._last_priority_route in routes:
            routes.rotate(-routes.index(self._last_priority_route) - 1)
        fresh: list[InboxMessage] = []
        while routes and len(selected) + len(fresh) < _PRIORITY_LIMIT:
            key = routes.popleft()
            fresh.append(mentions[key].popleft())
            self._last_priority_route = key
            if mentions[key]:
                routes.append(key)
        selected.extend(sorted(fresh, key=lambda row: row.id))
        return PriorityBatch(selected, through, tuple(unread))

    def _attention_page(
        self,
        key: ConversationKey,
        owners: set[str],
        special: set[str],
        through: int,
        in_flight_ids: set[int] | frozenset[int],
        min_timestamp: datetime | None,
    ) -> list[InboxMessage]:
        """按页过滤已在途的未读；身份匹配的行排在最前。"""
        messages: list[InboxMessage] = []
        after: tuple[int, int] | None = None
        while len(messages) < _PRIORITY_LIMIT + 1:
            remaining = _PRIORITY_LIMIT + 1 - len(messages)
            rows = self.store.attention_queries.list_attention_unread(
                key,
                owners,
                special_senders=special,
                after=after,
                newest_contacts=True,
                limit=remaining,
                through=through,
                min_timestamp=min_timestamp,
            )
            if not rows:
                break
            messages.extend(row for row in rows if row.id not in in_flight_ids)
            if len(rows) < remaining:
                break
            last = rows[-1]
            after = (0 if last.perception.sender_id in owners else 1, last.id)
        return messages

    def patrol_due(
        self, now: datetime | None = None, *, can_browse: bool, from_boredom: bool = False
    ) -> bool:
        """Advance the existing idle patrol clock without a second inbox scan."""
        if not self._enabled or not can_browse or self.active_conversation is not None:
            self._idle_since = None
            return False
        if now is None:
            now = self._clock.now()
        if self._idle_since is None or self._idle_since > now:
            self._idle_since = now
        if (
            not from_boredom
            and not self._wants_to_read
            and now - self._idle_since < self._idle_before_reading
        ):
            return False
        self._wants_to_read = False
        self._idle_since = now
        return True

    async def browse(
        self, now: datetime | None = None, *, can_browse: bool, from_boredom: bool = False
    ) -> list[InboxConversation]:
        """安全闲暇时取得可选的未读会话，私聊和群聊分别列出。"""
        if not self.patrol_due(now, can_browse=can_browse, from_boredom=from_boredom):
            return []
        unread = await asyncio.to_thread(self.store.list_unread_conversations)
        conversations = [item for item in unread if self.allows(item.key)]
        private = [item for item in conversations if item.key.kind == "private"]
        groups = [item for item in conversations if item.key.kind == "group"]
        return private[:_CANDIDATE_LIMIT] + groups[:_CANDIDATE_LIMIT]

    async def _window(self, key: ConversationKey, limit: int) -> tuple[list[InboxMessage], int]:
        """Read an immutable boundary before entry, residence or debounce takes ownership."""
        recent = await asyncio.to_thread(self.store.latest_unread, key, limit)
        if not recent:
            return [], 0
        through = recent[-1].id
        if len(recent) < limit:
            return recent, through
        accounts = self._people.user_accounts() if self._people is not None else self._user_accounts
        owners = {account for platform, account in accounts if platform == key.platform}
        special = {
            account for platform, account in self._special_accounts() if platform == key.platform
        }
        seconds = self._config.inbox_stale_message_seconds
        cutoff = self._clock.now() - timedelta(seconds=seconds) if seconds else None
        priority = await asyncio.to_thread(
            self.store.attention_queries.list_attention_unread,
            key,
            owners,
            special_senders=special,
            through=through,
            limit=limit + 1,
            min_timestamp=cutoff,
            newest_contacts=True,
        )
        chosen = {row.id: row for row in priority[:limit]}
        if len(priority) > limit and priority[limit].perception.sender_id in owners:
            through = priority[limit - 1].id
        for row in reversed(recent):
            if len(chosen) == limit:
                break
            chosen.setdefault(row.id, row)
        return sorted(chosen.values(), key=lambda row: row.id), through

    async def read_selection(
        self,
        selection: InboxSelection,
        *,
        now: datetime,
        can_enter: Callable[[], bool] | None = None,
        allow_empty: bool = False,
        on_enter: Callable[[list[InboxMessage]], None] | None = None,
    ) -> list[InboxMessage]:
        """Confirm only the admitted snapshot and retain owner overflow (D453)."""
        key = selection.conversation
        if (
            not self._enabled
            or self.active_conversation is not None
            or key is None
            or type(selection.count) is not int
            or not 1 <= selection.count <= self.read_limit
            or not self.allows(key)
        ):
            return []
        previous = self.residence
        messages, through = await self._window(key, selection.count)
        if (
            (not messages and not allow_empty)
            or self.residence is not previous
            or self.active_conversation is not None
            or not self.allows(key)
            or (can_enter is not None and not can_enter())
        ):
            return []
        self.residence = InboxResidence(key, selection.count)
        self._staying = True
        self._residence_started_at = now
        self.renew(now)
        if messages:
            if on_enter is not None:
                on_enter(messages)
            await wait_for_cleanup(
                asyncio.create_task(
                    asyncio.to_thread(self.store.confirm_read_through, key, through)
                )
            )
        return messages

    async def enter_navigation(
        self,
        key: ConversationKey,
        read_count: int,
        *,
        now: datetime,
        allowed: Callable[[], bool],
        on_enter: Callable[[list[InboxMessage]], None],
        allow_empty: bool = True,
    ) -> list[InboxMessage]:
        """按核准地址入房。原窗口送达复查不为无新收件的会话建立驻留。"""
        return await self.read_selection(
            InboxSelection(key, min(read_count, self.read_limit)),
            now=now,
            can_enter=allowed,
            allow_empty=allow_empty,
            on_enter=on_enter,
        )

    async def active_messages(self, *, now: datetime) -> list[InboxMessage]:
        """Use the normal read limit after entry. Never clear past delayed owner input."""
        residence = self.residence
        if not self._staying or residence is None or not self.permits(residence):
            return []
        messages, through = await self._window(residence.conversation, self.read_limit)
        if not messages or not self.permits(residence):
            return []
        await asyncio.to_thread(self.store.confirm_read_through, residence.conversation, through)
        if not self.permits(residence):
            return []
        self.renew(now)
        return messages

    async def debounce_messages(self, key: ConversationKey) -> list[InboxMessage]:
        """Apply the same snapshot policy while a conversation is waiting for debounce."""
        if not self.allows(key):
            return []
        messages, through = await self._window(key, self.read_limit)
        if not messages or not self.allows(key):
            return []
        await asyncio.to_thread(self.store.confirm_read_through, key, through)
        return messages if self.allows(key) else []

    async def apply_plan(
        self, plan: Plan, target: Perception, source: TimelineRecord, *, now: datetime
    ) -> None:
        """采用规划器的翻阅意愿和对本轮已认出联系人的特别关心建议。"""
        if target.trust is TrustLevel.UNVERIFIED:
            return
        if plan.robot is not None:
            if plan.robot_target is not None:
                key = ConversationKey.from_perception(target) if target.route is not None else None
                await self.set_robot(
                    plan.robot_target,
                    plan.robot,
                    by="planner",
                    verified=False,
                    reason=plan.reason,
                    source_record_id=source.id,
                    active=lambda: key is None or self.allows(key),
                )
            elif (
                target.route is not None
                and target.route.kind in ("private", "group")
                and target.route.temporary_group_id is None
                and self._people is not None
            ):
                person = self._people.find(target.channel, target.sender_id)
                if person is not None and not person.is_user:
                    await self.set_robot(
                        person.id,
                        plan.robot,
                        by="planner",
                        verified=False,
                        reason=plan.reason,
                        source_record_id=source.id,
                        active=lambda: self.allows(ConversationKey.from_perception(target)),
                    )
        if not self._enabled:
            return
        self._wants_to_read |= plan.read_inbox
        if target.route is not None and plan.stay_in_conversation is not None:
            key = ConversationKey.from_perception(target)
            if plan.stay_in_conversation and self.allows(key):
                new_residence = self.residence is None or self.residence.conversation != key
                if new_residence:
                    self.residence = InboxResidence(key, self.read_limit)
                if new_residence or not self._staying:
                    self._residence_started_at = now
                self._staying = True
                self.renew(now)
            elif key == self.active_conversation:
                self.leave()
        if (
            target.route is None
            or target.route.kind not in ("private", "group")
            or target.route.temporary_group_id is not None
            or not self.allows(ConversationKey.from_perception(target))
            or self._people is None
        ):
            return
        person = self._people.find(target.channel, target.sender_id)
        if person is None:
            return
        if plan.special_contact is None:
            return
        await self.set_special(
            person.id,
            plan.special_contact,
            by="planner",
            reason=plan.reason,
            source_record_id=source.id,
        )

    def special_ids(self) -> frozenset[int]:
        """返回可调整的特别关心；维护员单走绑定身份路径。"""
        return (
            self._people_attention.special_ids()
            if self._people_attention is not None
            else frozenset()
        )

    async def set_robot(
        self,
        target: int | tuple[str, str],
        robot: bool,
        *,
        by: MarkSource,
        verified: bool,
        reason: str,
        source_record_id: int | None = None,
        active: Callable[[], bool] = lambda: True,
    ) -> bool:
        """机器人身份、自动移出特别关心及对应审计在同一事务提交。"""
        service = self._people_attention
        if service is None:
            return False
        return await service.set_robot(
            target,
            robot,
            by=by,
            verified=verified,
            reason=robot_reason(reason) if by == "planner" else reason,
            source_record_id=source_record_id,
            active=active,
        )

    async def set_special(
        self,
        person_id: int,
        special: bool,
        *,
        by: MarkSource,
        reason: str,
        source_record_id: int | None = None,
        active: Callable[[], bool] = lambda: True,
    ) -> bool:
        """先追加来源事件再更新排队名单，不授予权限或抢占正在进行的思考。"""
        if not self._enabled or self._people_attention is None:
            return False
        return await self._people_attention.set_special(
            person_id,
            special,
            by=by,
            reason=reason,
            source_record_id=source_record_id,
            active=active,
        )
