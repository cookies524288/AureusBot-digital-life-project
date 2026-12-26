"""收件箱选取、抢占与消息分批（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from aureus.attention import (
    Priority,
)
from aureus.heartbeat import heartbeat_flow, thought_slot
from aureus.heartbeat.conversation import (
    _Heard,
    _RoundTrace,
    _Thought,
)
from aureus.heartbeat.debounce import MessageDebouncer
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
    EVENT_PLANNING_INTERRUPTED,
)
from aureus.heartbeat.heartbeat_lifecycle import is_background_thought
from aureus.heartbeat.heartbeat_navigation import LOBBY_TASK
from aureus.heartbeat.heartbeat_routing import (
    _actor_type_of,
    _debounce_shape,
    _platform_key,
    _priority_of,
    _reply_address,
    _reply_route,
)
from aureus.heartbeat.inbox_attention import (
    SELECTION_TASK,
    InboxAttention,
    InboxResidence,
)
from aureus.heartbeat.inbox_projection import (
    effective_message_time,
    inbox_message_to_record,
    record_source_kind,
    sender_fields,
)
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import ConversationKey, InboxConversation, InboxMessage
from aureus.heartbeat.maintainer_commands import execute_command, match_command
from aureus.heartbeat.native_contact import guard_native_contact
from aureus.heartbeat.perception import (
    Perception,
    TrustLevel,
)
from aureus.heartbeat.proactive_candidates import group_target
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.round_timing import RoundTiming, timing_now
from aureus.heartbeat.social_observer import social_scope, verified_social_speaker
from aureus.people import (
    Person,
)
from aureus.safety import (
    ACTION_CALL_ORGAN,
)
from aureus.timeline import (
    ActorType,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


def _in_flight_ids(self: Heartbeat) -> set[int]:
    identifiers = {message.id for _, message in self._pending if message is not None}
    heard = [*self._unanswered, *(self._thought.replying_to if self._thought else ())]
    identifiers.update(
        item.record.id for item in heard if record_source_kind(item.record) == "inbox"
    )
    return identifiers


def _submit_inbox(self: Heartbeat, messages: Sequence[InboxMessage]) -> None:
    existing_ids = _in_flight_ids(self)
    self._pending.extend(
        (message.perception, message)
        for message in messages
        if message.perception.channel in self._sinks and message.id not in existing_ids
    )


def _thought_conversation(
    self: Heartbeat, thought: _Thought | None = None
) -> ConversationKey | None:
    thought = self._thought if thought is None else thought
    return _platform_key(thought.replying_to[-1]) if thought and thought.replying_to else None


def _accepts_inbox_followup(self: Heartbeat, key: ConversationKey) -> bool:
    """同会话来信继续排队；防抖和重开设置不决定是否收进下一批（D175）。"""
    inbox = self._platform_inbox
    return (
        key == self._thought_conversation()
        or (inbox is not None and key == inbox.active_conversation)
        or any(_platform_key(heard) == key for heard in self._unanswered)
    )


def _debouncer_for(self: Heartbeat, key: ConversationKey) -> MessageDebouncer:
    """按会话取防抖状态；每个会话单独计时（D142）。"""
    debouncer = self._debouncers.get(key)
    if debouncer is None:
        debouncer = MessageDebouncer()
        self._debouncers[key] = debouncer
    return debouncer


def _observe_debounce(self: Heartbeat, message: InboxMessage) -> None:
    """把一条新来信交给该会话的防抖计时；关闭档位时不等（D142）。"""
    mode = self._config.message_debounce_mode
    if mode == "off":
        return
    perception = message.perception
    is_bare_image, is_pure_emoji = _debounce_shape(perception)
    now = self._clock.now().timestamp()
    received_at = message.received_at if message.received_at is not None else message.timestamp
    _debouncer_for(self, message.conversation).observe(
        author=perception.sender_id,
        is_bare_image=is_bare_image,
        is_pure_emoji=is_pure_emoji,
        at_bot=perception.mentioned,
        received_at=received_at.timestamp(),
        wall_time=now,
        now=now,
        mode=mode,
        monotonic_now=timing_now(),
        pace_multiplier=self._conversation_pace(message.conversation),
    )


async def _take_inbox_priority(
    self: Heartbeat, inbox: InboxAttention
) -> tuple[InboxConversation, ...]:
    if inbox.residence is not None and not (
        inbox.permits(inbox.residence)
        and self._permissions.check(ACTION_CALL_ORGAN).allowed
        and self.allows_emoji_delivery()
    ):
        self._clear_planner_restarts(inbox.residence.conversation)
        self._interrupt_inbox(inbox, "会话已失去处理权限，未投递。")
    seconds = self._config.inbox_stale_message_seconds
    cutoff = self._clock.now() - timedelta(seconds=seconds) if seconds else None
    batch = await inbox.priority_messages(in_flight_ids=_in_flight_ids(self), min_timestamp=cutoff)
    for message in batch.messages:
        if inbox.preempts(message.perception):
            self._preempt_inbox()
    messages = {message.id: message for message in batch.messages}
    for conversation in dict.fromkeys(message.conversation for message in batch.messages):
        recent = await asyncio.to_thread(
            inbox.store.read_latest_and_clear,
            conversation,
            limit=inbox.read_limit,
            through=batch.through[conversation],
        )
        for message in recent:
            message_time = effective_message_time(inbox_message_to_record(message))
            if cutoff is None or message_time >= cutoff:
                messages.setdefault(message.id, message)
    self._submit_inbox(
        [
            message
            for message in sorted(messages.values(), key=lambda message: message.id)
            if inbox.allows(message.conversation)
        ]
    )
    return batch.unread


def _preempt_background_thought(self: Heartbeat, reason: str) -> bool:
    thought = self._thought
    if (
        thought is None
        or thought.task.done()
        or thought.replying_to
        or thought.initiative is not None
        or not is_background_thought(thought)
    ):
        return False
    return thought_slot.cancel(self, thought, reason)


def _preempt_inbox(self: Heartbeat) -> None:
    """绑定用户只打断非聊天任务；前台与其他优先消息统一交接。"""
    thought = self._thought
    if thought is not None and thought.replying_to:
        return
    self._bound_arrivals += 1
    if thought is not None:
        if thought.initiative is not None or thought.task.get_name() in (
            SELECTION_TASK,
            LOBBY_TASK,
        ):
            self._discard_inbox_thought(thought, "绑定用户的来信抢占了后台任务，未投递。")
        elif not thought.task.done():
            thought_slot.cancel(self, thought)


def _interrupt_inbox(
    self: Heartbeat, inbox: InboxAttention, reason: str, *, preserve_queued: bool = False
) -> None:
    # 这里不清 _planner_restarts：抢占、切换、急停打断都不该重置重开上限，
    # 只有正常完成一轮才清零（D138）。失去阅读权限时由调用方单独清。
    residence = inbox.residence
    if residence is None:
        return
    self._conversation.heuristic_prefetch.cancel_route(residence.conversation)
    if self._background_image_scope and self._background_image_scope[0] == residence.conversation:
        self._cancel_background_images()
    inbox.interrupt()
    self._invalidate_judgments(residence=residence)
    if preserve_queued:
        self._release_residence_batches(residence)
    else:
        self._discard_residence_batches(residence, reason)
    thought = self._thought
    if (
        thought is not None
        and thought.replying_to
        and thought.replying_to[-1].residence is residence
    ):
        self._discard_inbox_thought(thought, reason, preserve_batch=preserve_queued)


def _release_residence_batches(self: Heartbeat, residence: InboxResidence) -> None:
    self._unanswered.replace_items(
        {
            id(heard): replace(heard, residence=None)
            for heard in self._unanswered
            if heard.residence is residence
        }
    )


def _discard_residence_batches(self: Heartbeat, residence: InboxResidence, reason: str) -> None:
    inbox = self._platform_inbox
    key = residence.conversation
    if (
        inbox is not None
        and inbox.allows(key)
        and self._session_enabled(key)
        and key.platform in self._sinks
        and not self._halt_status.halted
        and not self._stop_requested
        and not self._maintenance_paused
    ):
        # Residence expiry alone must not discard a still-authorized owner message.
        self._unanswered.replace_items(
            {
                id(heard): replace(heard, residence=None)
                for heard in self._unanswered
                if heard.residence is residence and heard.priority is Priority.USER
            }
        )
    queued = [heard for heard in self._unanswered if heard.residence is residence]
    if queued:
        target = queued[-1].perception
        self._defer_timeline(
            EVENT_PLANNING_INTERRUPTED,
            reason,
            visibility=target.visibility,
            metadata={
                "round_id": queued[0].record.id,
                **reply_sources(heard.record for heard in queued),
                "channel": target.channel,
                "actions": [],
            },
        )
        self._unanswered.remove(queued)


def _discard_inbox_thought(
    self: Heartbeat, thought: _Thought, reason: str, *, preserve_batch: bool = False
) -> None:
    if thought_slot.mark_inbox_discarded(self, thought, reason, preserve_batch=preserve_batch):
        self._invalidate_judgments(round_trace=thought.round_trace)
        thought_slot.cancel(self, thought)


async def _take_inbox_followups(self: Heartbeat, inbox: InboxAttention) -> None:
    if self._halt_status.halted or self._stop_requested:
        return
    arrivals, self._inbox_followups = self._inbox_followups, {}
    for conversation in arrivals:
        if conversation == inbox.active_conversation:
            self._submit_inbox(await inbox.active_messages(now=self._clock.now()))
            await self._take_in_perceptions(browsing=True, residence=inbox.residence)
        else:
            self._submit_inbox(await inbox.debounce_messages(conversation))
            await self._take_in_perceptions(browsing=True)
    conversation = self._thought_conversation()
    if (
        not self._config.planner_message_steering
        or conversation is None
        or not arrivals.get(conversation)
    ):
        return
    thought = self._thought
    assert thought is not None
    visibility = thought.replying_to[-1].perception.visibility
    count = self._planner_restarts.get(conversation, 0)
    if (
        count < self._config.planner_steering_max_interrupts
        and any(
            _platform_key(heard) == conversation and heard.perception.visibility is visibility
            for heard in self._unanswered
        )
        and _restart_planner(self)
    ):
        self._planner_restarts[conversation] = count + 1


async def _take_active_inbox(self: Heartbeat, inbox: InboxAttention) -> None:
    conversation = inbox.active_conversation
    if (
        conversation is not None
        and conversation.platform in self._sinks
        and not self._stop_requested
        and self._permissions.check(ACTION_CALL_ORGAN).allowed
    ):
        # D116：思考或待回复批次进行中同样补读新到未读，交给 _maybe_start_thought 合入下一批。
        self._submit_inbox(await inbox.active_messages(now=self._clock.now()))
        await self._take_in_perceptions(browsing=True, residence=inbox.residence)


def _restart_planner(self: Heartbeat) -> bool:
    thought = self._thought
    if thought is None or thought.planner_run is None or thought.task.done():
        return False
    run = thought.planner_run
    if not run.is_planning or run.restart_requested:
        return False
    run.restart_requested = True
    self._invalidate_judgments(round_trace=thought.round_trace)
    thought_slot.cancel(self, thought)
    return True


def _requeue_reply(self: Heartbeat, thought: _Thought, *, planner_restart: bool = False) -> None:
    for heard in thought.replying_to:
        heard = replace(
            heard,
            residence=None if thought.preserve_inbox_batch else heard.residence,
            planner_restart=planner_restart,
        )
        person = (
            self._people.find(heard.perception.channel, heard.perception.sender_id)
            if self._people is not None
            else None
        )
        priority = self._reply_priority(heard.perception, person)
        if priority is not None:
            self._enqueue_reply(heard, priority)


def _is_bound_user(self: Heartbeat, perception: Perception) -> bool:
    if perception.route is None:
        return perception.trust is TrustLevel.VERIFIED_USER
    return self._platform_inbox is not None and self._platform_inbox.preempts(perception)


def _session_enabled(self: Heartbeat, key: ConversationKey) -> bool:
    return self.session_settings is None or self.session_settings.enabled(key.language_scope_key())


def _reply_priority(
    self: Heartbeat, perception: Perception, person: Person | None
) -> Priority | None:
    """首次入队和规划重开共用同一份绑定与优先判断。"""
    if not self._session_enabled(social_scope(perception)):
        return None
    inbox = self._platform_inbox
    if perception.route is None or inbox is None:
        return _priority_of(perception, person)
    if perception.trust is TrustLevel.UNVERIFIED:
        return None
    if inbox.preempts(perception):
        return Priority.USER
    if perception.trust is TrustLevel.VERIFIED_USER:
        return None
    return Priority.MENTION if inbox.is_priority(perception) else Priority.CONTACT


def _clear_planner_restarts(self: Heartbeat, conversation: ConversationKey | None) -> None:
    """会话失去阅读权限后忘掉它的重开计数，重新获准后从头计算（D138）。"""
    if conversation is not None:
        self._planner_restarts.pop(conversation, None)


async def _maybe_select_inbox(
    self: Heartbeat, inbox: InboxAttention, *, had_thought: bool, from_boredom: bool = False
) -> bool:
    def can_browse() -> bool:
        reading = self._reading
        return (
            not had_thought
            and self._thought is None
            and not self._unanswered
            and not self._pending
            and self.allows_emoji_delivery()
            and not self._residence_waiting_for_delivery()
            and (reading is None or not (reading.sleep.night or reading.fatigue.high))
            and self._permissions.check(ACTION_CALL_ORGAN).allowed
        )

    if self._config.unified_lobby_wakeup_enabled:
        return inbox.patrol_due(can_browse=can_browse(), from_boredom=from_boredom)
    bound_arrivals = self._bound_arrivals
    candidates = await inbox.browse(can_browse=can_browse(), from_boredom=from_boredom)
    if not candidates or not can_browse() or self._bound_arrivals != bound_arrivals:
        return False
    self._navigation.open_lobby("空闲巡检收件箱。")
    await self._navigation.start()
    return False


async def _take_in_perceptions(
    self: Heartbeat, *, browsing: bool = False, residence: InboxResidence | None = None
) -> None:
    """收感知：把新消息记进时间线。先记再出队，记不进去时消息还留在队里。"""
    await self._flush_deferred_records()
    inbox = self._platform_inbox
    received_for_residence = False
    heard_ids: list[int] = []
    remember_heard = (
        self._reflection.enabled
        or (self._diary is not None and self._diary.config.enabled)
        or (self._persona_growth is not None and self._persona_growth.config.enabled)
    )
    cleared_inbox: set[int] = set()
    confirmed: list[int] = []
    for _ in range(len(self._pending)):
        perception, inbox_message = self._pending[0]
        if inbox_message is not None and inbox_message.id in cleared_inbox:
            self._pending.popleft()
            continue
        if command := match_command(perception):
            self._pending.popleft()
            cleared_inbox.update(await execute_command(self, command, perception, inbox_message))
            continue
        message_residence = (
            residence
            if residence is not None
            and inbox_message is not None
            and inbox_message.conversation == residence.conversation
            else None
        )
        primary = (
            inbox_message.bot_sender_name
            if inbox_message is not None
            else perception.sender_nickname or perception.sender_group_card or ""
        )
        person = await _identify(self, perception, primary)
        metadata: dict[str, Any] = {
            "channel": perception.channel,
            "trust": perception.trust.value,
        }
        if person is not None:
            metadata["person_id"] = person.id
        if inbox_message is None and perception.channel == "qq":
            metadata.update(sender_fields(perception, primary or perception.sender_id))
        if route := perception.route:
            metadata.update(
                account_id=route.account_id,
                recipient_id=route.recipient_id,
                message_id=route.message_id,
                message_type=route.kind,
                mentioned=perception.mentioned,
                quoted_message_id=perception.quoted_message_id,
                source_timestamp=perception.source_timestamp,
                temporary_group_id=route.temporary_group_id,
            )
            if route.kind == "group":
                metadata["initiative_target"] = group_target(social_scope(perception))
            elif route.kind == "private" and person is not None and not person.is_user:
                metadata["initiative_target"] = f"friend:{person.id}"
        if perception.source_message_id:
            metadata["source_message_id"] = perception.source_message_id
        if any(component.kind == "reaction" for component in perception.components):
            metadata["qq_social_notice"] = "reaction"
        elif inbox_message is None and any(part.kind == "poke" for part in perception.components):
            metadata["qq_social_notice"] = "poke"
        if inbox_message is not None:
            record = inbox_message_to_record(
                inbox_message, person=person, browsing=browsing, boredom=self._navigation.boredom
            )
            record.metadata.update(metadata)
        else:
            record = await self._timeline.async_append(
                event_type=EVENT_MESSAGE,
                content=perception.content,
                actor_type=_actor_type_of(perception),
                actor_id=perception.sender_id,
                visibility=perception.visibility,
                metadata=metadata,
            )
        if text := authored_text(perception):
            self._collect_trimmed_learning([record.model_copy(update={"content": text})])
        received_for_residence |= message_residence is not None
        if inbox_message is not None and inbox is not None and message_residence is None:
            confirmed.append(inbox_message.id)
        self._pending.popleft()
        if (
            remember_heard
            and inbox_message is not None
            and inbox is not None
            and perception.channel == "qq"
            and inbox_message.direction == "incoming"
            and perception.trust is not TrustLevel.UNVERIFIED
            and inbox.allows(inbox_message.conversation)
        ):
            heard_ids.append(inbox_message.id)
        key = social_scope(perception)
        verified = person is not None and verified_social_speaker(record, key, person)
        if (
            self._initiative.enabled
            and (target_key := metadata.get("initiative_target"))
            and verified
            and self._social_observation_allowed(key)
        ):
            await self._initiative.note_user_message_async(
                record.timestamp, target_key, original=inbox_message
            )
        observer = self._social_observer
        observing = (
            observer is not None
            and person is not None
            and verified
            and self._social_observation_allowed(key)
        )
        directed = key.kind != "group" or perception.mentioned
        if (
            not directed
            and perception.quoted_message_id
            and inbox is not None
            and (observing or self._flow.enabled)
        ):
            directed = await asyncio.to_thread(inbox.is_direct_contact, perception)
        if observing and observer is not None and person is not None:
            if directed:
                await observer.ledger.note_interaction(
                    person.id,
                    outbound=False,
                    at=(inbox_message.received_at or inbox_message.timestamp)
                    if inbox_message
                    else record.timestamp,
                    inbox_order=inbox_message.id if inbox_message else None,
                )
            if text:
                observer.note(key, person.id, record.model_copy(update={"content": text}))
        priority = self._reply_priority(perception, person)
        if priority is None:
            if not self._session_enabled(social_scope(perception)):
                logger.info(
                    "收到来自 %s 上已关闭自动回复会话的消息：只记录，不回复",
                    perception.channel,
                )
            else:
                # 确认不了身份（或通道和档案对不上）就不回，朝安全方向倒。
                logger.info(
                    "收到来自 %s 上未确认身份的账号的消息：只记录，不回复",
                    perception.channel,
                )
            continue
        received_at = None
        if inbox_message is not None:
            received_at = inbox_message.received_at or inbox_message.timestamp
        heard = _Heard(
            perception,
            record,
            person is not None and person.is_user and perception.trust is TrustLevel.VERIFIED_USER,
            message_residence,
            priority=priority,
            received_wait_seconds=_received_wait_seconds(
                received_at,
                self._clock.now(),
                self._downtime.woke_at if self._downtime else None,
            ),
        )
        if inbox_message is None:
            heartbeat_flow.note_incoming(self, perception)
        else:
            heartbeat_flow.note_group_read(self, inbox_message, heard, directed=directed)
        self._enqueue_reply(heard, priority, admitted=True)
        if (
            priority is Priority.USER
            and (verified or self._people is None)
            and perception.trust is TrustLevel.VERIFIED_USER
            and (perception.route is None or perception.route.kind == "private")
            and (inbox_message is None or self._social_observation_allowed(key))
        ):
            if record.timestamp <= self._clock.now() and (
                self._last_user_contact_at is None or record.timestamp >= self._last_user_contact_at
            ):
                self._last_user_contact = perception
                self._last_user_contact_at = record.timestamp
            await self._initiative.note_user_message_async(record.timestamp, original=inbox_message)
    if confirmed and inbox is not None:
        await inbox.store.async_mark_read(confirmed)
    if heard_ids and inbox is not None:
        await inbox.store.async_note_heard(
            [item for item in heard_ids if item not in cleared_inbox]
        )
    if received_for_residence and inbox is not None and inbox.residence is residence:
        inbox.renew(self._clock.now())


def _received_wait_seconds(
    received_at: datetime | None, now: datetime, woke_at: datetime | None
) -> float:
    """只计本次醒来后的通道等待；没有收件时间的来源按零处理。"""
    if received_at is None:
        return 0.0
    start_at = received_at if woke_at is None else max(received_at, woke_at)
    return max(0.0, (now - start_at).total_seconds())


def _enqueue_reply(
    self: Heartbeat, heard: _Heard, priority: Priority, *, admitted: bool = False
) -> None:
    thought = self._thought
    if thought is not None and any(
        source.record.id == heard.record.id
        and record_source_kind(source.record) == record_source_kind(heard.record)
        for source in thought.replying_to
    ):
        return
    # A restarted Planner may requeue this message under a different priority.
    if heard.priority is not priority:
        heard = replace(heard, priority=priority)
    key = _reply_route(heard.perception)
    inbox = self._platform_inbox
    group_by_route = key is not None and (
        heard.record.metadata.get("inbox_browsed") is True
        or self._config.message_debounce_mode != "off"
        or self._config.planner_message_steering
        or (inbox is not None and key == inbox.active_conversation)
        or (
            thought is not None
            and any(_reply_route(source.perception) == key for source in thought.replying_to)
        )
        or any(_reply_route(source.perception) == key for source in self._unanswered)
    )
    self._unanswered.add(
        heard,
        priority,
        _reply_address(heard.perception, browsed=group_by_route),
        arrival=heard.arrival,
    )
    if (
        not self._stop_requested
        and not self._maintenance_paused
        and self._permissions.check(ACTION_CALL_ORGAN).allowed
    ):
        prefetch_key = heard.recall_key()
        if admitted:
            self._conversation.recall.topics.observe_message(heard)
        self._conversation.prefetch_recall(
            [item for item in self._unanswered if item.recall_key() == prefetch_key]
        )


def _peek_reply_batch(
    self: Heartbeat, conversation: ConversationKey | None = None, *, candidate: _Heard | None = None
) -> list[_Heard]:
    """优先级选会话和可见范围；同一平台批次按到达顺序聚合，不受入队地址影响（D175）。"""
    first = candidate or self._unanswered.peek_first(
        None
        if conversation is None
        else lambda heard: _reply_route(heard.perception) == conversation
    )
    if first is None:
        return []
    route = _reply_route(first.perception)
    if route is None:
        local = self._unanswered.peek_batch(_reply_address(first.perception))
        return [
            item
            for item in local
            if item.perception.trust is first.perception.trust
            and item.perception.visibility is first.perception.visibility
        ]
    return [
        heard
        for heard in self._unanswered
        if (
            _reply_route(heard.perception) == route
            and heard.perception.visibility is first.perception.visibility
        )
    ]


async def _identify(
    self: Heartbeat, perception: Perception, sender_name: str = ""
) -> Person | None:
    """按（通道, 账号）认人；没有人物档案时返回 None。

    sender_name 是来信显示的名字，只用来称呼，不参与认人（D130）。
    用户的账号只查不建：没登记的话，宁可认不出，也不把用户建成一个陌生的联系人。
    """
    if self._people is None:
        return None
    if perception.trust is TrustLevel.VERIFIED_USER:
        return self._people.find(perception.channel, perception.sender_id)
    # An account fallback must remain eligible for D130 name completion.
    if perception.channel == "qq" and sender_name == perception.sender_id:
        sender_name = ""
    return await asyncio.to_thread(
        self._people.meet, perception.channel, perception.sender_id, sender_name
    )


def _chat_round_current(
    self: Heartbeat, trace: _RoundTrace, selected: _Heard, confirmed: bool = False
) -> bool:
    chat = self._conversation.chat_plugins
    if chat is None:
        return not (trace.timed_chat or trace.owner_nudge)
    item = trace.timed_chat
    if item and (
        not chat.current(item, selected.perception)
        or (item.kind == "reminder" and not _reminder_allowed(self, item.target, item.source))
    ):
        return False
    nudge = trace.owner_nudge
    if not nudge or chat.nudge(nudge.target) == nudge:
        return True
    return confirmed and chat.nudge_authorized(nudge)


def _reminder_allowed(self: Heartbeat, target: ConversationKey, source: ConversationKey) -> bool:
    """D477 preserves one optional judgment only while the original grant remains valid."""
    return (
        target.platform in self._sinks
        and self._session_enabled(target)
        and (source == target or self._session_enabled(source))
        and self.allows_emoji_delivery()
    )


async def release_after_recheck(host: Heartbeat, key: ConversationKey, generation: int) -> None:
    """Keep the same window for a pending wait or followup, including after a reminder."""
    chat = host._conversation.chat_plugins
    if chat and chat.has_timed_items() and await asyncio.to_thread(chat.has_pending_recheck, key):
        return
    host._navigation.leave_idle_conversation(key=key, window_generation=generation)


async def _maybe_recheck_chat(self: Heartbeat) -> None:
    chat = self._conversation.chat_plugins
    if (
        not chat
        or chat.remaining() > 0
        or self._thought
        or self._pending
        or self._unanswered
        or self._stop_requested
        or self._halt_status.halted
        or self._residence_waiting_for_delivery()
        or not self._permissions.check(ACTION_CALL_ORGAN).allowed
    ):
        return

    initial_generation = self._navigation.window_generation

    due = await chat.take_due()
    if due is None:
        if (dropped := chat.consume_dropped_target()) is not None:
            await release_after_recheck(self, dropped, initial_generation)
        return
    item, anchor = due
    if item.kind == "reminder":
        allowed = _reminder_allowed(self, item.target, item.source)
    else:
        allowed = item.target.platform in self._sinks and not (
            self._reading and self._reading.fatigue.high
        )
    if not allowed:
        await release_after_recheck(self, item.target, initial_generation)
        return
    person = await _identify(self, anchor.perception, anchor.bot_sender_name)
    record = inbox_message_to_record(anchor, person=person)
    heard = _Heard(anchor.perception, record, anchor.perception.trust is TrustLevel.VERIFIED_USER)
    attempt = await self._timeline.async_append(
        "chat_recheck",
        "到期，仅重新判断原会话。",
        ActorType.SYSTEM,
        visibility=VisibilityScope.PRIVATE,
        metadata={"kind": item.kind, "anchor_inbox_id": record.id},
    )
    timing = RoundTiming(heard.queued_at)
    trace = _RoundTrace(
        attempt.id,
        timed_chat=item,
        used_platform_history=True,
        timing=timing,
        started_at=self._clock.now(),
        inbox_record_ids=(heard.record.id,),
    )
    with timing.phase("context_ms"):
        job = replace(await self._reply_job((heard,), recheck=trace), media_sources=())
    trace.recheck_window_generation = (
        job.window_generation if job.window_generation is not None else initial_generation
    )
    if (
        self._stop_requested
        or self._maintenance_paused
        or not self._permissions.check(ACTION_CALL_ORGAN).allowed
        or not self._chat_round_current(trace, heard)
    ):
        await release_after_recheck(self, item.target, trace.recheck_window_generation)
        return
    if item.unsolicited:
        job = guard_native_contact(self, job, heard.perception)
    thought_slot.start(
        self,
        self._conversation._think(job),
        name="aureus-chat-recheck",
        strategy=job.strategy,
        replying_to=(heard,),
        round_trace=trace,
    )


def _residence_waiting_for_delivery(self: Heartbeat) -> bool:
    inbox = self._platform_inbox
    return inbox is not None and (
        self._reply_outbox.has_pending_conversation(inbox.residence.conversation)
        if inbox.residence is not None
        else inbox.has_suspended and self._reply_outbox.pending
    )


def _expire_inbox_residence(self: Heartbeat, inbox: InboxAttention) -> bool:
    residence = inbox.residence
    if (
        residence is None
        or self._thought is not None
        or self._residence_waiting_for_delivery()
        or not inbox.expire_if_due(self._clock.now())
    ):
        return False
    self._discard_residence_batches(residence, "会话驻留到期，未开始这批规划。")
    return True
