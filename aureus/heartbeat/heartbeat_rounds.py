"""回复任务的准备、等待与阶段门控（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Any

from aureus.agenda.thoughts import ThoughtStore
from aureus.attention import Priority
from aureus.common import HeartbeatConfig
from aureus.common.web_identity import TERMINAL_CHANNEL_NAME
from aureus.heartbeat import heartbeat_flow, subagent_callbacks, thought_slot
from aureus.heartbeat.conversation import (
    ConversationFlow,
    _Heard,
    _PlannerRun,
    _ReplyJob,
    _RoundTrace,
    with_mention_pull,
)
from aureus.heartbeat.conversation import (
    _reply_job as build_reply_job,
)
from aureus.heartbeat.conversation_context import ConversationRoundMaterial
from aureus.heartbeat.conversation_deps import ConversationDeps
from aureus.heartbeat.conversation_round import RoundViewport
from aureus.heartbeat.deferred_image import DeferredImages
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.events import (
    EVENT_CONTEXT_TRIMMED,
    EVENT_MESSAGE,
    EVENT_PLANNING_INTERRUPTED,
)
from aureus.heartbeat.flow import ConversationFlowState
from aureus.heartbeat.heartbeat_navigation import PlannerNavigation
from aureus.heartbeat.heartbeat_routing import (
    _conversation_of,
    _platform_key,
)
from aureus.heartbeat.impulse_arbiter import ImpulseArbiter, LastImpulseSnapshot
from aureus.heartbeat.impulse_runtime import IdleImpulseRuntime, start_idle_impulse
from aureus.heartbeat.inbox_attention import (
    InboxAttention,
)
from aureus.heartbeat.inbox_projection import effective_message_time, record_source_kind
from aureus.heartbeat.inbox_store import ConversationKey, InboxConversation
from aureus.heartbeat.maintainer_commands import local_maintainer
from aureus.heartbeat.media_wait import MediaWaitBudget
from aureus.heartbeat.memo_runtime import format_memos_prompt
from aureus.heartbeat.perception import (
    MessageKind,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.reply_strategy import ReplyStrategy, choose_strategy
from aureus.heartbeat.round_timing import RoundTiming
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.thought_runtime import ThoughtRuntime, format_thoughts_prompt
from aureus.identity import (
    IdentityLayer,
)
from aureus.safety import (
    ACTION_CALL_ORGAN,
)
from aureus.timeline import (
    ActorType,
    TimelineRecord,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.planner_continuation import PlannerContinuation

logger = logging.getLogger(__name__)


def build_conversation(self: Heartbeat, deps: ConversationDeps) -> ConversationFlow:
    """组装对话执行器和共享的后台任务管理器。"""
    self._subagent_callbacks = deque()
    self._subagent_manager = subagent_callbacks.build_subagent_manager(self)
    conversation = ConversationFlow(replace(deps, subagent_manager=self._subagent_manager))
    self._navigation = PlannerNavigation(self, deps, conversation)
    self._flow = ConversationFlowState(
        self._clock,
        self._body.config if self._body and not self._config.roleplay_mode else None,
    )
    return conversation


def build_idle_choices(
    config: HeartbeatConfig,
    store: ThoughtStore | None,
) -> tuple[ThoughtRuntime, IdleImpulseRuntime]:
    """Assemble idle impulse arbitration and short-term thought runtime."""
    return ThoughtRuntime(store), IdleImpulseRuntime(
        ImpulseArbiter(
            minimum=config.impulse_min_score,
            penalty=config.impulse_repeat_penalty,
            jitter=config.impulse_jitter,
        )
    )


async def idle_choices_snapshot(
    self: Heartbeat,
) -> tuple[list[dict[str, object]], LastImpulseSnapshot | None]:
    """Project authorized short-term thoughts and the latest impulse decision."""
    return (
        await self._thought_runtime.overview_thoughts(self._navigation.allows),
        self._impulses.last,
    )


async def memos_snapshot(
    self: Heartbeat,
) -> tuple[list[dict[str, object]], bool]:
    """Project persistent memos and their enabled state for the overview."""
    return await self._memo_runtime.overview_memos(), self._memo_runtime.enabled


async def start_round_tasks(
    self: Heartbeat, *, unread: tuple[InboxConversation, ...], patrol: bool
) -> None:
    """前台来信处理后，按优先级处理窗口导航、后台回调和空闲行为。"""
    await self._navigation.start(unread=unread)
    await subagent_callbacks.maybe_start_subagent_callback(self)
    await self._summarize_focus_memory()
    self._maybe_learn_language()
    if self._config.unified_lobby_wakeup_enabled:
        await self._navigation.natural_lobby_wakeup(unread=unread, patrol=patrol)
    else:
        await start_idle_impulse(self)
    await self._maybe_start_diary()


async def take_active_inbox(self: Heartbeat, inbox: InboxAttention | None) -> None:
    """仅在平台收件箱存在时接收当前停留的来信。"""
    if inbox is not None:
        active = inbox.active_conversation
        restarting = (
            active is not None
            and active in self._planner_restarts
            and bool(self._peek_reply_batch(active))
        )
        if (
            inbox.has_suspended
            and self._thought is None
            and not restarting
            and not self._residence_waiting_for_delivery()
            and not _handoff_review_pending(self, inbox)
        ):
            _resume_conversation(self, inbox)
        await self._take_active_inbox(inbox)


def _handoff_review_pending(self: Heartbeat, inbox: InboxAttention) -> bool:
    """临时窗口只在仍可原地复查时推迟恢复，不续期任何驻留。"""
    navigation = self._navigation
    pending, continuation = navigation.pending_entry, navigation.continuation
    if not pending or not continuation or not continuation.reviewing_reply:
        return False
    key = pending.entry.key
    if (
        navigation.current == pending.entry
        and navigation._can_act()
        and navigation.allows(key)
        and self.allows_emoji_delivery()
        and not navigation.has_pending_input(include_priority=True)
        and (key.kind == "local" or inbox.active_conversation == key)
        and (inbox.deadline is None or self._clock.now() < inbox.deadline)
    ):
        return True
    navigation.rest()
    return False


def _resume_conversation(self: Heartbeat, inbox: InboxAttention) -> None:
    """交接批次已收束，包括沉默、失败和送达复查结束。"""
    if not inbox.has_suspended:
        return
    if inbox.residence is not None:
        self._release_residence_batches(inbox.residence)
        inbox.interrupt()

    def can_resume(key: ConversationKey) -> bool:
        return (
            self._navigation._can_act()
            and self.allows_emoji_delivery()
            and key.platform in self._sinks
            and inbox.allows(key)
            and self._session_enabled(key)
        )

    inbox.resume_suspended(
        can_resume,
        lambda residence: self._discard_residence_batches(residence, "原会话已失效，不恢复驻留。"),
    )


def _handoff_candidate(
    self: Heartbeat, inbox: InboxAttention, active: ConversationKey
) -> _Heard | None:
    """只用现有未答队列选择获准且仍为高优先级的另一会话。"""
    return self._unanswered.peek_first(
        lambda heard: (
            (
                local_maintainer(heard.perception)
                and heard.perception.channel in self._sinks
                and self._session_enabled(social_scope(heard.perception))
            )
            or (
                (key := _platform_key(heard)) is not None
                and key != active
                and inbox.allows(key)
                and self._session_enabled(key)
                and inbox.is_priority(heard.perception)
            )
        )
    )


async def _resident_precedes(
    self: Heartbeat, inbox: InboxAttention, active: ConversationKey, external: _Heard
) -> bool:
    """D453 protects a current owner at handoff, not just during inbox admission."""
    if not inbox.allows(active) or not self._session_enabled(active):
        return False
    owners = [
        item
        for item in self._unanswered
        if item.priority is Priority.USER and _platform_key(item) == active
    ]
    if not owners:
        return False
    # Recheck withdrawals and account bindings in two bounded reads for the whole room.
    available = await self._conversation.context.available_candidates(owners)
    expiry = self._config.inbox_stale_message_seconds
    now = self._clock.now()
    eligible = {
        id(item)
        for item in available
        if not expiry or (now - effective_message_time(item.record)).total_seconds() <= expiry
    }
    first = self._unanswered.peek_first(lambda item: item is external or id(item) in eligible)
    return first is not None and first is not external


async def _maybe_start_thought(
    self: Heartbeat,
    *,
    navigation_opened: bool = False,
    continuation: PlannerContinuation | None = None,
) -> None:
    """定焦点、想一想：有没回复的消息、又没在想别的，就在后台调用器官。"""
    if self._thought is not None or not self._unanswered or self._stop_requested:
        return
    permission = self._permissions.check(ACTION_CALL_ORGAN)
    if not permission.allowed:
        _decline_unanswered(self, permission.reason)
        return
    inbox = self._platform_inbox
    active = inbox.active_conversation if inbox is not None else None
    if inbox is not None and inbox.has_suspended and self._residence_waiting_for_delivery():
        return
    waiting = None
    if (
        inbox is not None
        and self._config.priority_handoff_enabled
        and active is not None
        and not inbox.has_suspended
    ):
        waiting = _handoff_candidate(self, inbox, active)
        if waiting is not None:
            if self._residence_waiting_for_delivery():
                return
            if await _resident_precedes(self, inbox, active, waiting):
                waiting = None
    handed_off = waiting is not None
    queued = self._peek_reply_batch(active, candidate=waiting)
    if active is None and queued and self._reply_outbox.pending:
        key = _platform_key(queued[-1])
        if key is not None and not self._reply_outbox.has_pending_conversation(key):
            return
    unique: dict[tuple[str, int], _Heard] = {}
    for heard in queued:
        unique.setdefault((record_source_kind(heard.record), heard.record.id), heard)
    batch = list(unique.values())
    resuming = navigation_opened and continuation is not None and continuation.reply_delivered
    if (
        resuming
        and batch
        and (handed_off or self._priority_inbox_pending or _platform_key(batch[-1]) != active)
    ):
        return
    if batch and self._reading and self._reading.fatigue.high:
        route = batch[-1].perception.route
        if (
            route
            and route.kind == "group"
            and not resuming
            and not any(
                heard.is_user
                or heard.perception.mentioned
                or heard.priority is not Priority.CONTACT
                for heard in batch
            )
        ):
            self._unanswered.remove(queued)
            if inbox and active == _platform_key(batch[-1]):
                inbox.leave()
                self._navigation.leave_idle_conversation()
            return
        if not (handed_off or navigation_opened) and await self._batch_wait_remaining() > 0:
            return
    stale_after = self._config.inbox_stale_message_seconds
    if batch and stale_after:
        now = self._clock.now()
        stale = {
            item.handle
            for item in batch
            if (record_source_kind(item.record) == "inbox" or local_maintainer(item.perception))
            and (now - effective_message_time(item.record)).total_seconds() > stale_after
        }
        if stale:
            reason = "消息已过期，不再作为新消息回复"
            await self._timeline.async_append(
                EVENT_PLANNING_INTERRUPTED,
                reason,
                ActorType.SYSTEM,
                visibility=batch[-1].perception.visibility,
                metadata={
                    "reason": reason,
                    **reply_sources(item.record for item in batch if item.handle in stale),
                },
            )
            self._unanswered.remove([item for item in queued if item.handle in stale])
            batch = [item for item in batch if item.handle not in stale]
    if not batch or (not (handed_off or navigation_opened) and self._debounce_remaining(batch) > 0):
        return
    restarting = _is_planner_restart(batch)
    if len(batch) > 1 and inbox is not None and _platform_key(batch[-1]) is not None:
        # Rebuild before any page, caption, attachment or candidate is selected.
        batch = await self._conversation.context.available_candidates(batch)
        if not batch:
            self._unanswered.remove(queued)
            return
    if not self._session_enabled(social_scope(batch[-1].perception)):
        self._unanswered.remove(queued)
        return
    residence = batch[-1].residence
    key = _platform_key(batch[-1])
    trimmed: list[_Heard] = []
    if inbox is not None and key is not None and not inbox.allows(key):
        self._conversation.heuristic_prefetch.cancel_route(key)
        self._clear_planner_restarts(key)
        self._cancel_background_images(key)
        self._unanswered.remove(queued)
        return
    if residence is not None and (inbox is None or not inbox.permits(residence)):
        self._conversation.heuristic_prefetch.cancel_route(residence.conversation)
        self._clear_planner_restarts(residence.conversation)
        self._unanswered.remove(queued)
        return
    if handed_off and inbox is not None:
        if key is None:
            inbox.suspend()
        else:
            residence = inbox.handoff(key)
            batch = [replace(heard, residence=residence) for heard in batch]
    elif inbox is not None and inbox.residence is not None and residence is None:
        if self._residence_waiting_for_delivery():
            # 旧驻留还有分段在打字：先让它发完，下一拍再切换，别丢掉正在投递的回复。
            return
        self._interrupt_inbox(inbox, "会话已切换，原批次未投递。", navigation=True)
    if (
        key is not None
        or self._working_memory is not None
        or any(item.priority is Priority.USER for item in batch)
    ):
        capacity = self._config.working_memory_capacity
        if len(batch) > capacity:
            # Only owner overflow survives this batch. Newer contact rows fill free slots.
            owners = [item.handle for item in batch if item.priority is Priority.USER]
            delayed = set(owners[capacity:])
            selected = set(owners[:capacity])
            for item in reversed(batch):
                if len(selected) == capacity:
                    break
                selected.add(item.handle)
            retained = selected | delayed
            trimmed = [item for item in batch if item.handle not in retained]
            batch = [item for item in batch if item.handle in selected]
            queued = [item for item in queued if item.handle not in delayed]
    # 先组装材料再出队：组装出错时（比如读不了时间线），这些消息还留在队里。
    debouncer = self._debouncers.get(key) if key is not None else None
    timing = RoundTiming(
        min(heard.queued_at for heard in batch),
        debouncer.measured_deadline if debouncer is not None and not restarting else None,
        channel_wait_ms=round(max(heard.received_wait_seconds for heard in batch) * 1000),
    )
    sources = reply_sources(heard.record for heard in batch)
    trace = _RoundTrace(
        batch[0].record.id,
        residence_deadline=(
            inbox.deadline if inbox is not None and residence is not None else None
        ),
        timing=timing,
        started_at=self._clock.now(),
        record_ids=tuple(sources.get("in_reply_to", ())),
        inbox_record_ids=tuple(sources.get("in_reply_to_inbox_ids", ())),
    )
    with timing.phase("context_ms"):
        job = await self._reply_job(batch)
    if job.window_generation is not None and (
        job.window_generation != self._navigation.window_generation
        or self._navigation.current is None
    ):
        return
    if (
        self._stop_requested
        or self._maintenance_paused
        or not self._permissions.check(ACTION_CALL_ORGAN).allowed
        or (inbox is not None and key is not None and not inbox.allows(key))
        or (residence is not None and (inbox is None or not inbox.permits(residence)))
    ):
        if navigation_opened and job.window_generation is not None:
            self._navigation.rest()
        return
    if key is not None and trimmed:
        current = self._navigation.window_check()
        await self._timeline.async_append(
            EVENT_CONTEXT_TRIMMED,
            "超出工作记忆容量，未进入本轮",
            ActorType.SYSTEM,
            visibility=batch[-1].perception.visibility,
            metadata={
                "round_id": trace.id,
                "trimmed_record_ids": [heard.record.id for heard in trimmed],
            },
        )
        if not current():
            return
    wait = continuation.media_wait if continuation else None
    wait = wait or next((heard.media_wait for heard in batch if heard.media_wait), None)
    if wait is None:
        wait = MediaWaitBudget(
            self._conversation.vision.text_image_wait_seconds,
            serial=self._serial_organ_calls,
            vlm="vlm" in self._available_organs,
        )
    wait.restarted |= restarting
    batch = [replace(heard, media_wait=wait) for heard in batch]
    job = replace(
        job,
        media_wait=wait,
        round_trace=trace,
        navigation_opened=navigation_opened,
        planner_continuation=continuation,
    )
    self._unanswered.remove(queued)
    if debouncer is not None:
        # 批次已经取走：清掉这一批的起点和截止时间，保留上一条供下一批判断（D142）。
        debouncer.consume()
    run = None
    if self._config.planner_message_steering and key is not None:
        run = _PlannerRun()
        job = replace(job, planner_run=run)
    if job.media_sources and "vlm" in self._available_organs:
        limit = self._conversation.vision.background_description_limit
        job = replace(job, deferred_images=DeferredImages(limit))
    start_images = self._schedule_background_images(job, trace.id)
    if not self._serial_organ_calls:
        job = replace(job, images_ready=start_images)

    def after_thinking() -> None:
        assert start_images is not None
        start_images()

    thought_slot.start(
        self,
        self._conversation._think(job, self._register_judgment),
        name="aureus-thought",
        replying_to=batch,
        strategy=job.strategy,
        planner_run=run,
        round_trace=trace,
        navigation_opened=navigation_opened,
        start_background_images=after_thinking
        if self._serial_organ_calls and start_images
        else None,
    )


def _decline_unanswered(self: Heartbeat, reason: str) -> None:
    """不允许调用器官时（急停中）：没回复的消息已经在时间线里，这里只通知，之后也不补回复。

    每个对话对象只通知一次，不管他在这一拍里说了几句。
    """
    self._conversation.heuristic_prefetch.cancel_all()
    latest: dict[tuple[str, str], Perception] = {}
    for heard in self._unanswered.drain():
        latest[_conversation_of(heard.perception)] = heard.perception
    for target in latest.values():
        self._deliver(target, f"{reason}。这条消息已经记下，不会回复。", MessageKind.NOTICE)


async def _batch_wait_remaining(self: Heartbeat) -> float:
    """疲劳偏高时，最早没回复的那条消息还要再等多少秒才开始回；0 表示现在就回。

    只拖延开始，不丢消息：到点后同一个人的几条消息一起回，少调用几次，让负荷降下来。
    """
    reading = self._reading
    if reading is None or self._body is None or not reading.fatigue.high:
        return 0.0
    if self._body.config.fatigue_batch_user_override and any(
        # D352: bound QQ group speakers keep contact trust. Local input still needs a user profile.
        item.is_user or (item.perception.route is not None and item.priority is Priority.USER)
        for item in self._unanswered
    ):
        return 0.0
    if await self._surprised():
        # 惊讶时这件事的注意力优先级上升：不等疲劳攒消息，马上处理（D69 第 3 条）。
        return 0.0
    oldest = self._unanswered.peek_oldest()
    if oldest is None:
        return 0.0
    batch_seconds = self._body.config.fatigue_batch_seconds
    waited = (self._clock.now() - effective_message_time(oldest.record)).total_seconds()
    # 时钟往回调过时 waited 是负数：最多等 batch_seconds，不会无限等下去。
    return max(min(batch_seconds - waited, batch_seconds), 0.0)


async def seconds_until_next_beat(self: Heartbeat) -> float:
    """到下一个定时拍还有多少秒：夜里放慢；攒消息等到点的话，提前到点那一刻。"""
    interval = self._config.tick_interval_seconds
    reading = self._reading
    if reading is not None and reading.sleep.night and self._body is not None:
        interval = max(interval, self._body.config.night_tick_interval_seconds)
    if self._thought is None:
        interval = min(interval, self._navigation.remaining())
        inbox = self._platform_inbox
        active = inbox.active_conversation if inbox is not None else None
        awaiting_delivery = self._residence_waiting_for_delivery()
        if inbox is not None and (deadline := inbox.deadline) is not None and not awaiting_delivery:
            interval = min(interval, max(0.0, (deadline - self._clock.now()).total_seconds()))
        if (
            not self._unanswered
            and not self._pending
            and not self._halt_status.halted
            and not self._stop_requested
            and not self._maintenance_paused
            and not awaiting_delivery
            and (chat := self._conversation.chat_plugins)
            and self._permissions.check(ACTION_CALL_ORGAN).allowed
        ):
            interval = min(interval, chat.remaining())
        remaining = max(
            await self._batch_wait_remaining(),
            self._debounce_remaining(self._peek_reply_batch(active)),
        )
        if remaining > 0:
            interval = min(interval, remaining)
    return min(
        interval,
        self._reply_outbox.seconds_until_due(),
        self._sticker_followups.seconds_until_due(),
    )


def _is_planner_restart(batch: Sequence[_Heard]) -> bool:
    # D519: an interrupted turn owns the waiver. The counter can survive an emergency stop.
    return any(heard.planner_restart for heard in batch)


def _debounce_remaining(self: Heartbeat, batch: Sequence[_Heard]) -> float:
    """这一批还要等多久才开始规划；关闭防抖、没有状态或已到期时是 0（D142）。"""
    key = _platform_key(batch[-1]) if batch else None
    if self._config.message_debounce_mode == "off" or key is None or _is_planner_restart(batch):
        return 0.0
    debouncer = self._debouncers.get(key)
    if debouncer is None or debouncer.deadline is None:
        return 0.0
    return max(0.0, debouncer.deadline - self._clock.now().timestamp())


def _conversation_pace(self: Heartbeat, key: ConversationKey | None) -> float:
    """当前会话轻微放慢时的倍率，点名消息仍走固定上限。"""
    if self._config.roleplay_mode:
        return 1.0
    if key is not None and (key.kind != "local" or self._flow.coupling_enabled):
        return heartbeat_flow.expression(self, key).pace(1.0)
    return 1.0


def _current_strategy(self: Heartbeat) -> ReplyStrategy:
    """按此刻的精力档位选这次回复的做法；没有身体读数时按正常档（D59）。

    压力偏高时降一档（D70）。
    """
    tier = self._reading.energy.tier if self._reading is not None else None
    return choose_strategy(tier, self._config, stress_high=self._stress_lowering)


async def _reply_job(
    self: Heartbeat,
    batch: Sequence[_Heard],
    *,
    recheck: _RoundTrace | None = None,
    initiative_note: str = "",
) -> _ReplyJob:
    if self._serial_organ_calls:
        self._cancel_background_images()
    callback = batch[-1].record.metadata.get("is_subagent_callback")
    generation = self._navigation.window_generation
    admitted = self._navigation.window_check()
    changes = tuple(self._live_identity_changes)
    target = batch[-1].perception
    key = social_scope(target)

    async def build(*args: Any, **kwargs: Any) -> _ReplyJob:
        return await self._conversation_job(
            *args, **kwargs, live_changes=changes, recheck=recheck, initiative_note=initiative_note
        )

    # Capture before any page, image history or per-speaker context is read.
    store = self._conversation.inbox_store
    stamp = None
    if target.route is not None and store is not None:
        stamp = key, await asyncio.to_thread(store.history_revision, key)
    job = await build_reply_job(batch, build)
    if stamp is not None:
        job = replace(job, history_stamp=stamp)
    rule_records = []
    for heard in batch:
        if await is_focus_rule_record(self, heard):
            rule_records.append(heard.record)
    await self._focus_memory.record_rule_items(
        rule_records,
        reason="重点来信",
        scope_label=key.recipient_id if key else target.channel,
        now=self._clock.now(),
    )
    # A callback must not observe a new window and clear a wait after losing admission.
    if initiative_note and generation != self._navigation.window_generation:
        return job
    if callback and subagent_callbacks.foreground_busy(self, generation):
        return job
    navigable = target.channel in self._navigation.platforms()
    terminal = (
        target.channel == TERMINAL_CHANNEL_NAME
        and target.channel in self._sinks
        and local_maintainer(target)
    )
    if navigable or terminal:
        if not admitted():
            return replace(job, window_generation=generation)
        self._navigation.observe(target, batch[-1].record)
        job = replace(job, window_generation=self._navigation.window_generation)
    if navigable:
        pages = self._navigation.pages
        current = self._navigation.window_check()
        pages.begin_round()
        title = await self._navigation.title(target)
        viewport_key = social_scope(target)
        if not current():
            return job
        # 只限制真实收件批次。送达后的虚拟打开记录没有时间线编号，应读取最新正文。
        last = batch[-1].record
        page = (
            await pages.conversation_page(viewport_key, through_id=last.id)
            if viewport_key.kind == "local" and last.event_type == EVENT_MESSAGE
            else await pages.conversation_page(viewport_key)
        )
        if not current():
            return job
        job = replace(
            job,
            navigation_title=title,
            navigation_call=self._navigation.tool,
            qq_native=self._navigation.qq_native,
            qq_sender_name=self._identity.facts.name,
            qq_native_allowed=lambda: key is not None and self._navigation.native_allowed(key),
        )
        job = replace(
            job,
            viewport_page=page,
            viewport=RoundViewport(
                pages.render_page(
                    page,
                    job.navigation_title,
                    self._conversation.planning.current_tools(job, lobby=False),
                )
            ),
            viewport_render=partial(pages.render_page, current=current),
            viewport_navigate=partial(pages.navigate_page, current=current),
            viewport_record_context=self._navigation.dispatch.prepare,
            focus_target_records=tuple(heard.record for heard in job.target_candidates),
        )
        pages.review_page(page)
    else:
        job = replace(
            job, viewport_record_context=partial(self._navigation.dispatch.prepare, target_key=key)
        )
    if not callback and changes == tuple(self._live_identity_changes):
        self._live_identity_changes.clear()
    inbox = self._platform_inbox
    if job.residence is not None and inbox is not None:
        # D145 的已读水位与待答队列是两回事；已经上桌的提及也要纳入摘要。
        pending_ids = (
            message_id
            for heard in self._unanswered
            if type(message_id := heard.record.metadata.get("inbox_message_id")) is int
        )
        mentions = await inbox.mention_pull_summary(
            job.residence.conversation, limit=None, pending_ids=pending_ids
        )
        job = await asyncio.to_thread(
            with_mention_pull, job, mentions, self._clock.now(), inbox.store
        )
    thoughts = self._thought_runtime
    if thoughts.enabled:
        records = await thoughts.scoped_thoughts(job.session_scope, all_scopes=True)
        item = thoughts.selected
        eligible = tuple(
            record.id
            for record in records
            if job.navigation_call
            and record.target_scope in (None, job.session_scope)
            and (record.kind != "curiosity" or (item is not None and item.id == record.id))
        )
        job = replace(
            job,
            thoughts_prompt=format_thoughts_prompt(
                records,
                selected=item if item and item.id in eligible else None,
                has_eligible=bool(eligible),
            ),
            thought_ids=eligible,
        )
    memos = self._memo_runtime
    if memos.enabled:
        memo_items = await memos.list_memos()
        job = replace(
            job,
            memos_prompt=format_memos_prompt(memo_items, timezone=self._timezone),
            memo_operation=lambda operation, allowed: memos.operate(operation, allowed),
        )
    return job


def _is_poke_to_own_account(perception: Perception) -> bool:
    """只认平台解析后明确指向本账号的戳一戳。"""
    route = perception.route
    return bool(
        route
        and any(
            component.kind == "poke" and component.target_account_id == route.account_id
            for component in perception.components
        )
    )


async def is_focus_rule_record(self: Heartbeat, heard: _Heard) -> bool:
    """异步核验硬规则，群友之间的引用和戳一戳不入池。"""
    perception = heard.perception
    if heard.record.actor_type is ActorType.ME or perception.mentioned:
        return True
    inbox = self._platform_inbox
    if _is_poke_to_own_account(perception):
        return True
    if inbox is None or not perception.quoted_message_id:
        return False
    return await asyncio.to_thread(inbox.is_direct_contact, perception)


async def _conversation_job(
    self: Heartbeat,
    target: Perception,
    messages: Sequence[TimelineRecord],
    person_id: int | None,
    *,
    viewer_is_user: bool,
    initiative_note: str = "",
    mood_state: str | None = None,
    agenda_state: str | None = None,
    recheck: _RoundTrace | None = None,
    live_changes: Sequence[IdentityLayer] | None = None,
    frozen_history: _ReplyJob | None = None,
) -> _ReplyJob:
    strategy = self._current_strategy()
    viewport_page = None
    viewport_key = social_scope(target)
    if self._navigation.current is not None and self._navigation.current.key == viewport_key:
        current = self._navigation.window_check()
        viewport_page = await self._navigation.pages.conversation_page(viewport_key)
        if not current():
            viewport_page = None
    job = await self._conversation._conversation_job(
        target,
        messages,
        person_id,
        viewer_is_user=viewer_is_user,
        initiative_note=initiative_note,
        mood_state=mood_state,
        agenda_state=agenda_state,
        frozen_history=frozen_history,
        material=ConversationRoundMaterial(
            strategy=strategy,
            identity=self._identity,
            body=self._body,
            reading=self._reading,
            downtime=self._downtime_for_context(),
            identity_layers=self._identity_changes,
            live_identity_changes=self._live_identity_changes
            if live_changes is None
            else list(live_changes),
            interests=self._interests,
            findings=self._findings,
            affinity_for_context=lambda person_id: self._affinity_for_context(
                person_id, is_user=target.trust is TrustLevel.VERIFIED_USER
            ),
            read_mood=(
                await self._async_prepare_mood(
                    person_id, viewer_is_user=target.trust is TrustLevel.VERIFIED_USER
                )
                if mood_state is None
                else None
            ),
            agenda_for_context=partial(_agenda_for_context, self),
            viewport_page=viewport_page,
            recheck=recheck,
        ),
        can_quote=bool(messages) and self._can_quote_reply(target),
        inbox_attention=self._inbox_attention_enabled(),
    )
    return replace(job, expression=heartbeat_flow.expression(self, social_scope(target)))


async def _agenda_for_context(self: Heartbeat, person_id: int | None) -> str:
    if self._agenda is None or person_id is None:
        return ""
    return await self._timeline.async_read(self._agenda_hooks._agenda_for_context, person_id)


def _downtime_for_context(self: Heartbeat) -> Downtime | None:
    """放进系统上下文的停机情况。睡眠信号关掉后不告诉它睡了多久（04 号文档第 7 节）。"""
    if self._config.roleplay_mode:
        return None  # 扮演模式没有睡眠信号（D65）
    if self._body is not None and not self._body.config.sleep_enabled:
        return None
    return self._downtime
