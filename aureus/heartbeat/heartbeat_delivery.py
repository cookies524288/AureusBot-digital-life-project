"""消息投递、引用和后续回执（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from aureus.feedback.store import (
    PROACTIVE_THREAD_FOLLOWUP,
    SELF_TALK_CONTINUATION,
    STICKER_FOLLOWUP,
)
from aureus.heartbeat import (
    interest_changes,
)
from aureus.heartbeat.conversation import (
    _Heard,
    _Thought,
    _ThoughtOutcome,
)
from aureus.heartbeat.conversation_round import _is_proactive_entry, _person_id_of
from aureus.heartbeat.delivery_options import MessageDeliveryOptions, ReplyDeliveryOptions
from aureus.heartbeat.emoji_followups import (
    FollowupContext,
    Selection,
    StickerRound,
)
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
    EVENT_PROACTIVE_SHARED,
    EVENT_REPLY_REFERENCE,
)
from aureus.heartbeat.heartbeat_flow import expression
from aureus.heartbeat.heartbeat_idle_tasks import _reflection_to_share, authorize_contact
from aureus.heartbeat.heartbeat_routing import (
    _conversation_of,
)
from aureus.heartbeat.heartbeat_social import NOTICE_SENDER
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import (
    MessageKind,
    OutgoingMessage,
    Perception,
    QQChatAction,
)
from aureus.heartbeat.planning import (
    Plan,
)
from aureus.heartbeat.quote_distance import (
    QuoteMode,
    inbox_quote_distance,
    should_quote,
)
from aureus.heartbeat.reply_outbox import (
    AtReplyPart,
    EmojiReplyPart,
    PartReceipt,
    PlatformPartReceipt,
    ReceiptTail,
    ReplyQuote,
)
from aureus.heartbeat.reply_records import (
    INTERNAL_REPLY_RECORD,
    DeliveryStamp,
    delivery_callbacks,
    record_planned_emoji_adoption,
)
from aureus.heartbeat.round_timing import RoundTiming
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.typo_generator import TypoPlan
from aureus.safety import (
    ACTION_REPLY_TO_USER,
)
from aureus.timeline import (
    ActorType,
    TimelineRecord,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _InitiativeJob
    from aureus.heartbeat.lobby_motives import LobbyMotive
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)
_EMPTY_REPLY_OPTIONS = ReplyDeliveryOptions()
_EMPTY_MESSAGE_OPTIONS = MessageDeliveryOptions()
_TYPO_CORRECTION_DELAY_SECONDS = (1.0, 2.5)


def _register_sticker_followup(
    self: Heartbeat,
    key: ConversationKey,
    target: _Heard,
    store: InboxStore,
    through: int,
    record: TimelineRecord,
    outcome: _ThoughtOutcome,
    text_count: int,
    route_permitted: Callable[[], bool],
    check_original: Callable[[], bool],
) -> PartReceipt:
    policy = replace(
        self._followup_policy,
        cooldown_seconds=outcome.expression.emoji_cooldown(self._followup_policy.cooldown_seconds),
    )
    optional_followup = outcome.emoji_task is None
    window = self._config.qq_emoji_followup_seconds
    if optional_followup:
        window = min(window, policy.round_window_seconds)
    quiet = timedelta(seconds=policy.quiet_seconds)
    recent = timedelta(seconds=policy.had_emoji_window_seconds)

    def permitted() -> bool:
        return route_permitted() and self._social_receipts.get(key).latest_incoming <= through

    def original_current() -> bool:
        return check_original() and not store.has_newer_incoming(key, through)

    async def check_source() -> bool:
        return await asyncio.to_thread(original_current)

    def quiet_remaining() -> float:
        last = self._social_receipts.get(key).outbound_at
        return 0.0 if last is None else (last + quiet - self._clock.now()).total_seconds()

    def eligible() -> bool:
        assert item.started_at is not None and item.deadline is not None
        state = self._social_receipts.get(key)
        return state.outbound_at is not None and policy.consider(
            FollowupContext(
                key,
                text_count,
                state.emoji_at is not None
                and (
                    state.emoji_at >= item.started_at or item.started_at - state.emoji_at < recent
                ),
                state.image_cooldown_at,
                state.outbound_at,
                item.deadline,
                self._clock.now(),
            )
        )

    def start() -> Selection | None:
        choose = outcome.after_text_selection
        if choose is None or key in self._random_images_in_flight or not eligible():
            return None

        async def select_if_current() -> EmojiReplyPart | None:
            if not await check_source() or not permitted():
                return None
            task = choose()
            return await task if task is not None else None

        return asyncio.create_task(select_if_current(), name="aureus-qq-followup-selection")

    def send(emoji: EmojiReplyPart) -> None:
        def current() -> bool:
            return (
                permitted()
                and item.deadline is not None
                and self._clock.now() < item.deadline
                and (not optional_followup or eligible())
            )

        def enqueue() -> None:
            delivered = self._deliver_reply(
                target.perception,
                record,
                (),
                options=ReplyDeliveryOptions(
                    emoji=replace(emoji, check_qq_source=check_source),
                    can_deliver=current,
                    on_receipt=lambda _, accepted: self._after_sticker_receipt(
                        key,
                        target.perception,
                        emoji,
                        accepted,
                        "followup" if optional_followup else "",
                    ),
                ),
            )
            if not delivered and optional_followup:
                self._random_images_in_flight.discard(key)

        async def adopt_and_enqueue() -> None:
            if not current() or not await check_source() or not current():
                return
            await record_planned_emoji_adoption(self._timeline, record)
            enqueue()

        if not current():
            return
        if not optional_followup:
            self._defer_record(adopt_and_enqueue)
        elif key not in self._random_images_in_flight:
            self._random_images_in_flight.add(key)
            enqueue()

    item = StickerRound(
        record.id,
        window,
        permitted,
        send,
        start if optional_followup else None,
        outcome.emoji_task,
        text_count,
        quiet_remaining if optional_followup else None,
    )
    return self._sticker_followups.add(key, item)


def _after_sticker_receipt(
    self: Heartbeat,
    key: ConversationKey,
    target: Perception,
    emoji: EmojiReplyPart,
    accepted: bool,
    action: str,
) -> None:
    if action:
        self._random_images_in_flight.discard(key)
    if not accepted:
        return
    if (emoji_selector := self._conversation.emoji_selector) is not None:
        emoji_selector.record_sent(emoji.digest)
    now = self._clock.now()
    if action:
        self._social_receipts.note(key, now, emoji=True, action=action)


def allows_emoji_delivery(self: Heartbeat) -> bool:
    """通道实际发送表情前再次核对暂停、停机和回复权限。"""
    return (
        not self._maintenance_paused
        and not self._stop_requested
        and self._permissions.check(ACTION_REPLY_TO_USER).allowed
    )


def _send_reply_part(
    self: Heartbeat,
    target: Perception,
    part: str | EmojiReplyPart | QQChatAction | AtReplyPart,
    record: TimelineRecord,
    quote_source: bool,
    segment: int | None,
    can_deliver: Callable[[], bool] | None,
    on_receipt: PartReceipt | None = None,
    timing: RoundTiming | None = None,
    on_platform_receipt: PlatformPartReceipt | None = None,
    quote_mode: QuoteMode = "auto",
    inbox_message_id: int | None = None,
) -> bool:
    action = (
        part.action
        if isinstance(part, AtReplyPart)
        else part
        if isinstance(part, QQChatAction)
        else None
    )
    text = part if isinstance(part, str) else part.text if isinstance(part, AtReplyPart) else ""
    descriptions = {
        "face": f"[QQ表情#{action.emoji_id}]" if action else "",
        "react": "已给指定消息贴表情。",
        "poke": "已戳了对方一下。",
        "recall": "已撤回指定的己方消息。",
        "resend_image": "[重发原图]",
        "send_asset": "[已发送受托素材]",
        "plus_one": "[+1复读]",
        "group_ban": "已执行群禁言操作。",
        "group_kick": "已将指定成员移出群聊。",
    }
    content = text or (descriptions.get(action.kind, "") if action else "发送了表情。")
    key = (
        ConversationKey.from_perception(target)
        if target.channel == "qq" and target.route is not None
        else None
    )

    stamp: DeliveryStamp | None = None

    def capture_confirmation() -> None:
        nonlocal stamp
        if stamp is None:
            inbox = self._platform_inbox if key is not None else None
            stamp = DeliveryStamp(
                self._clock.now(), inbox.store.committed_message_id() if inbox else None
            )

    def confirmation() -> DeliveryStamp:
        assert stamp is not None
        return stamp

    async def confirmed() -> None:
        assert stamp is not None
        if isinstance(part, EmojiReplyPart) and self._dialogue_feedback is not None:
            route = target.route
            await self._dialogue_feedback.delivered(
                STICKER_FOLLOWUP,
                stamp=stamp,
                channel=target.channel,
                account_id=route.account_id if route else None,
                recipient=route.recipient_id if route else None,
                conversation_kind=route.kind if route else None,
                temporary_group_id=route.temporary_group_id if route else None,
                person_account=target.sender_id,
                visibility=target.visibility,
            )
        if key is not None:
            self._social_receipts.note(
                key,
                self._clock.now(),
                emoji=isinstance(part, EmojiReplyPart)
                or (action is not None and action.kind in {"react", "face"}),
            )
        if on_receipt is not None:
            tail = on_receipt(segment, True)
            if tail is not None:
                await tail(stamp)

    def failed() -> None:
        if on_receipt is not None:
            on_receipt(segment, False)

    confirm, fail = delivery_callbacks(
        self._timeline,
        record,
        content,
        segment,
        on_confirm=confirmed,
        confirmation=confirmation,
        on_rule_memory=self._record_focus_rule_message,
        on_failure=failed if on_receipt else None,
        timing=timing,
        defer=self._defer_record,
    )
    permission = self._permissions.check(ACTION_REPLY_TO_USER)
    if not permission.allowed:
        logger.warning("待发回复被权限检查拦下：%s", permission.reason)
        fail("回复权限检查未通过，未投递。")
        return False
    if self._maintenance_paused:
        fail("维护暂停中，未投递。")
        return False
    if can_deliver is not None and not can_deliver():
        fail("会话已切换或不再允许发送，未投递。")
        return False
    quote_source = quote_source and self._can_quote_reply(target)
    is_emoji = isinstance(part, EmojiReplyPart)
    if (
        segment == 1
        and isinstance(part, (str, AtReplyPart))
        and not quote_source
        and quote_mode == "auto"
        and inbox_message_id is not None
        and key is not None
        and self._platform_inbox is not None
    ):
        store = self._platform_inbox.store
        original = store.get_message_by_id(inbox_message_id)
        if original is not None and original.perception.route == target.route:
            quote_source = should_quote(
                "auto",
                inbox_quote_distance(store, original, self._clock.now()),
                can_quote=self._can_quote_reply(target),
                enabled=self._config.quote_auto_enabled,
                threshold=self._config.quote_distance_threshold,
                max_age=self._config.quote_max_age_seconds,
            )
    if (is_emoji or action is not None) and (
        target.channel != "qq" or target.route is None or self._stop_requested
    ):
        fail("表情不满足发送条件，未投递。")
        return False
    reserved_quote = None
    if quote_source and key is not None and self._config.quote_once_per_message:
        assert target.route is not None
        quote_source = self._quote_receipts.reserve(target.route)
        if quote_source:
            reserved_quote = target.route

    def complete(platform_message_id: str = "") -> None:
        nonlocal reserved_quote
        if reserved_quote is not None:
            self._quote_receipts.settle(reserved_quote, delivered=True)
            reserved_quote = None
        capture_confirmation()
        confirm(platform_message_id)
        if on_platform_receipt is not None and segment is not None and platform_message_id:
            on_platform_receipt(segment, platform_message_id)

    def reject(reason: str) -> None:
        nonlocal reserved_quote
        if reserved_quote is not None:
            self._quote_receipts.settle(reserved_quote, delivered=False)
            reserved_quote = None
        fail(reason)

    if key is not None and segment is not None:
        self._sticker_followups.note_started(key, record.id)
    delivered = self._deliver(
        target,
        text,
        MessageKind.REPLY,
        record,
        options=MessageDeliveryOptions(
            emoji_digest=part.digest if isinstance(part, EmojiReplyPart) else None,
            qq_action=action,
            quote_source=quote_source,
            confirm_delivery=complete,
            confirm_platform_delivery=complete,
            confirm_after_archive=on_platform_receipt is not None,
            capture_confirmation=capture_confirmation if on_platform_receipt is not None else None,
            report_delivery_failure=reject,
            reply_segment=segment,
            can_deliver=can_deliver,
            check_qq_source=part.check_qq_source if isinstance(part, EmojiReplyPart) else None,
        ),
    )
    if not delivered:
        reject("通道没有接收这段回复，未投递。")
    return delivered


def _typo_receipt(
    self: Heartbeat,
    target: Perception,
    plans: tuple[TypoPlan, ...],
    can_deliver: Callable[[], bool],
) -> PlatformPartReceipt | None:
    route = target.route
    typos = self._typos
    if route is None or typos is None or not any(plan.mode != "none" for plan in plans):
        return None
    seen: dict[int, str] = {}

    def queue(plan: TypoPlan, message_id: str) -> None:
        correction_target = replace(target, route=replace(route, message_id=message_id))
        delay = typos.config.recall_delay_seconds if plan.mode == "recall" else None
        if delay is None:
            delay = typos.rng.uniform(*_TYPO_CORRECTION_DELAY_SECONDS)
        self._typo_due.append(
            (
                self._clock.now() + timedelta(seconds=delay),
                lambda: self._deliver_typo_correction(correction_target, plan, can_deliver),
            )
        )
        self._wake.set()

    def received(segment: int, message_id: str) -> None:
        if segment in seen:
            return
        seen[segment] = message_id
        plan = plans[segment - 1]
        if plan.mode != "none" and not plan.defer:
            queue(plan, message_id)
        if len(seen) == len(plans):
            for index, deferred in enumerate(plans, 1):
                if deferred.mode != "none" and deferred.defer:
                    queue(deferred, seen[index])

    return received


async def _deliver_due_typo_corrections(self: Heartbeat) -> None:
    now = self._clock.now()
    pending, self._typo_due = self._typo_due, []
    for due, callback in pending:
        if due <= now:
            await callback()
        else:
            self._typo_due.append((due, callback))


async def _deliver_typo_correction(
    self: Heartbeat, target: Perception, plan: TypoPlan, can_deliver: Callable[[], bool]
) -> None:
    route = target.route
    if (
        route is None
        or not can_deliver()
        or not self._permissions.check(ACTION_REPLY_TO_USER).allowed
    ):
        return
    if plan.mode == "quote" and not self._can_quote_reply(target):
        return

    async def send(
        text: str,
        *,
        action: QQChatAction | None = None,
        quote: bool = False,
        on_receipt: PartReceipt | None = None,
    ) -> None:
        if not can_deliver():
            return
        record = await self._timeline.async_append(
            EVENT_MESSAGE,
            text,
            ActorType.ME,
            visibility=target.visibility,
            metadata={
                INTERNAL_REPLY_RECORD: True,
                "channel": target.channel,
                "account_id": route.account_id,
                "message_type": route.kind,
                "recipient_id": route.recipient_id,
                "temporary_group_id": route.temporary_group_id,
                "nontext_reply": action is not None,
                "typo_correction": plan.mode,
            },
        )
        self._deliver_reply(
            target,
            record,
            (text,) if text else (),
            options=ReplyDeliveryOptions(
                qq_action=action,
                quote_source=quote,
                can_deliver=can_deliver,
                on_receipt=on_receipt,
            ),
        )

    if plan.mode == "recall":

        def recalled(_segment: int | None, accepted: bool) -> ReceiptTail | None:
            if accepted:
                return lambda _stamp: send(plan.original)
            return None

        await send(
            "", action=QQChatAction("recall", target_id=route.message_id), on_receipt=recalled
        )
    else:
        await send(plan.correction, quote=plan.mode == "quote")


def _proactive_settlement_authorized(self: Heartbeat, heard: _Heard, person_id: int) -> bool:
    """Revalidate live permissions and person binding before proactive settlement writes."""
    if not _is_proactive_entry(heard.record):
        return True
    if _person_id_of(heard.record) != person_id:
        return False
    target = heard.perception
    key = social_scope(target)
    if not self._session_enabled(key):
        return False
    if target.route is not None:
        if not self._platform_route_allowed(key):
            return False
        if self._platform_inbox is not None and not self._platform_inbox.allows(key):
            return False
    return self._conversation.source_available(heard)


def _after_reply_delivery(
    self: Heartbeat,
    heard: _Heard,
    plan: Plan | None,
    person_id: int | None,
    reply_record: TimelineRecord,
    *,
    is_timed_followup: bool,
) -> ReceiptTail | None:
    if heard.record.id > 0 and (self._flow.enabled or self._flow.coupling_enabled):
        key = social_scope(heard.perception)
        if key.kind != "group":
            self._flow.observe(key, expression(self, key).affect, incoming=False)
    feedback = self._dialogue_feedback if is_timed_followup else None
    if person_id is None and feedback is None:
        return None
    if (
        feedback is None
        and person_id is not None
        and not _proactive_settlement_authorized(self, heard, person_id)
    ):
        return None
    ledger = self._social_ledger
    if (self._stop_requested or plan is None) and ledger is None and feedback is None:
        return None

    async def finish(stamp: DeliveryStamp) -> None:
        if feedback is not None:
            target = heard.perception
            route = target.route
            await feedback.delivered(
                SELF_TALK_CONTINUATION,
                reply_id=reply_record.id if reply_record.metadata.get("timed_followup") else None,
                stamp=stamp,
                channel=target.channel,
                account_id=route.account_id if route else None,
                recipient=route.recipient_id if route else None,
                conversation_kind=route.kind if route else None,
                temporary_group_id=route.temporary_group_id if route else None,
                person_account=target.sender_id,
                visibility=target.visibility,
            )
        if person_id is None:
            return
        if not _proactive_settlement_authorized(self, heard, person_id):
            return
        if ledger is not None:
            await ledger.note_interaction(
                person_id, outbound=True, at=stamp.at, inbox_order=stamp.inbox_water
            )
        if self._stop_requested or plan is None:
            return
        if not _proactive_settlement_authorized(self, heard, person_id):
            return
        # 收尾开始后由原回执项等待；仅数据库操作离开事件循环。
        await self._agenda_hooks._apply_agenda(plan, person_id, reply_record)
        if plan.interest is not None and heard.is_user:
            if not _proactive_settlement_authorized(self, heard, person_id):
                return
            interest_source = heard.record if heard.record.id > 0 else reply_record
            await interest_changes.apply_interest(
                self._interests,
                self._timeline,
                self._exploration.calendar,
                plan.interest,
                interest_source,
                self._clock.now(),
            )

    return finish


def _record_discarded_reply(self: Heartbeat, record: TimelineRecord, segment: int | None) -> None:
    _, fail = delivery_callbacks(self._timeline, record, "", segment, defer=self._defer_record)
    fail("还在等待的回复分段已取消，未投递。")


def _deliver_reply(
    self: Heartbeat,
    target: Perception,
    record: TimelineRecord,
    parts: Sequence[str],
    after_delivery: Callable[[], None] | None = None,
    after_failure: Callable[[], None] | None = None,
    options: ReplyDeliveryOptions = _EMPTY_REPLY_OPTIONS,
) -> bool:
    """投递已记录的各段。返回本次调用中是否已交给通道。"""
    if (
        self._stop_requested
        and self._config.typing_delay_enabled
        and options.can_deliver is None
        and parts
        and options.qq_action is None
    ):
        delivered = self._send_reply_part(
            target,
            parts[0],
            record,
            options.quote_source,
            1,
            None,
            quote_mode=options.quote_mode,
            inbox_message_id=options.inbox_message_id,
            on_receipt=options.on_receipt,
            timing=options.timing,
        )
        finish = after_delivery if delivered else after_failure
        if finish is not None:
            finish()
        return delivered
    inbox = self._platform_inbox
    residence = inbox.residence if inbox is not None else None
    if residence is not None and (
        target.route is None or ConversationKey.from_perception(target) != residence.conversation
    ):
        residence = None

    def renew_residence() -> None:
        if inbox is not None and residence is not None and inbox.permits(residence):
            inbox.renew(self._clock.now())

    return self._reply_outbox.enqueue(
        target,
        record,
        parts,
        after_delivery,
        after_failure,
        emoji=options.emoji,
        qq_action=options.qq_action,
        quote=ReplyQuote(
            requested=options.quote_source,
            mode=options.quote_mode,
            inbox_message_id=options.inbox_message_id,
        ),
        can_deliver=options.can_deliver,
        on_receipt=options.on_receipt,
        on_platform_receipt=options.on_platform_receipt,
        track_receipts=target.channel in self._receipt_channels,
        await_platform_receipt=target.channel in ("qq", "web"),
        on_activity=renew_residence if residence is not None else None,
        timing=options.timing,
    )


async def _record_reply_reference(
    self: Heartbeat, thought: _Thought, plan: Plan | None, target: Perception
) -> None:
    metadata: dict[str, Any] = {
        "channel": target.channel,
        **self._round_metadata(thought),
    }
    if thought.round_trace is not None:
        metadata["actions"] = [action.to_metadata() for action in thought.round_trace.actions]
        metadata.update(thought.round_trace.attention_metadata())
    content = "这轮没有可用的规划建议。"
    if plan is not None:
        content = "建议回复" if plan.should_reply else "建议不回复"
        if plan.wait_seconds and not plan.should_reply:
            content = "建议等待后再判断"
        if plan.monologue_event_id is not None:
            metadata["reply_monologue_event_id"] = plan.monologue_event_id
        trace = thought.round_trace
        used_history = trace is not None and trace.used_platform_history
        if plan.should_reply and plan.intent and not used_history:
            content += f"：{plan.intent}"
        if plan.reason and not used_history:
            content += f"\n依据：{plan.reason}"
        if plan.length is not None and plan.should_reply:
            content += f"\n建议篇幅：{plan.length.value}"
    if target.route is not None:
        metadata.update(
            account_id=target.route.account_id,
            recipient_id=target.route.recipient_id,
            message_type=target.route.kind,
            temporary_group_id=target.route.temporary_group_id,
        )
    await self._timeline.async_append(
        event_type=EVENT_REPLY_REFERENCE,
        content=content,
        actor_type=ActorType.ME,
        visibility=target.visibility,
        metadata=metadata,
    )


def note_motive_delivery(
    self: Heartbeat,
    motive: _InitiativeJob | LobbyMotive,
    destination: Perception,
    record: TimelineRecord,
    stamp: DeliveryStamp,
) -> None:
    """Settle selected sources once, using the first confirmed text's delivery time."""
    if motive.finding_id is not None or motive.reflection_id is not None:

        async def mark_shared() -> None:
            if motive.finding_id is not None:
                await asyncio.to_thread(
                    self._exploration.mark_shared,
                    motive.finding_id,
                    record.id,
                    stamp.at,
                )
                await self._open_loop_runtime.shared_finding(self, motive.finding_id)
            await self._timeline.async_append(
                EVENT_PROACTIVE_SHARED,
                "已主动分享一条近况。",
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata={
                    "message_id": record.id,
                    "finding_id": motive.finding_id,
                    "reflection_id": motive.reflection_id,
                },
            )

        self._defer_record(mark_shared)
    feedback = self._dialogue_feedback
    if motive.followup_threads and feedback is not None:
        route = destination.route

        async def note_followup() -> None:
            await feedback.delivered(
                PROACTIVE_THREAD_FOLLOWUP,
                stamp=stamp,
                channel=destination.channel,
                account_id=route.account_id if route else None,
                recipient=route.recipient_id if route else None,
                conversation_kind=route.kind if route else None,
                temporary_group_id=route.temporary_group_id if route else None,
                person_account=destination.sender_id,
                visibility=destination.visibility,
            )

        self._defer_record(note_followup)


async def _collect_initiative(self: Heartbeat, thought: _Thought, outcome: _ThoughtOutcome) -> None:
    """核实当前权限和通道，再由 tracker 记录建议并调用发送。"""
    job = thought.initiative
    if job is None:
        return
    target = job.destination
    permission = self._permissions.check(ACTION_REPLY_TO_USER)
    permit = None
    failure = permission.reason if not permission.allowed else ""
    if job.reflection_id is not None:
        reflection = await _reflection_to_share(self, self._clock.now())
        if reflection is None or reflection.id != job.reflection_id:
            target = None
            failure = "反思来源或分享权限已变化"
    if target is not None and outcome.response is not None and permission.allowed:
        permit = await authorize_contact(self, target, job.conversation.person_id)
        if permit is None or permit.target_key != job.target_key or not outcome.reply_segments:
            failure = (
                "通道不在了"
                if target.channel not in self._sinks
                else "主动联系条件未满足，未投递。"
            )
            target = None
    was_stopping = self._stop_requested

    def send(
        destination: Perception,
        record: TimelineRecord,
        settle: PartReceipt,
    ) -> None:
        if self._stop_requested and not was_stopping:
            for index in range(1, len(outcome.reply_segments) + 1):
                settle(index, False)
            return

        def delivered(stamp: DeliveryStamp) -> None:
            note_motive_delivery(self, job, destination, record, stamp)
            ledger, directory = self._social_ledger, self._people
            recipient = job.conversation.person_id
            if (
                ledger is None
                or directory is None
                or job.target_kind == "group"
                or recipient is None
            ):
                return

            async def note() -> None:
                person = await asyncio.to_thread(directory.find, *_conversation_of(destination))
                if person is not None and person.id == recipient:
                    await ledger.note_interaction(
                        person.id, outbound=True, at=stamp.at, inbox_order=stamp.inbox_water
                    )

            self._defer_record(note)

        def receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
            first = settle(segment, accepted)
            if first is None:
                return None

            async def confirmed(stamp: DeliveryStamp) -> None:
                await first(stamp)
                delivered(stamp)

            return confirmed

        self._deliver_reply(
            destination,
            record,
            outcome.reply_segments,
            options=ReplyDeliveryOptions(
                on_receipt=receipt,
                can_deliver=lambda: permit is not None and permit.current(),
            ),
        )

    await self._proactive.finish(
        job,
        outcome,
        target,
        send,
        failure,
        self._defer_record,
    )


def _deliver(
    self: Heartbeat,
    target: Perception,
    content: str,
    kind: MessageKind,
    record: TimelineRecord | None = None,
    options: MessageDeliveryOptions = _EMPTY_MESSAGE_OPTIONS,
) -> bool:
    """把消息交给通道。通道出错只记日志：任何通道出问题都不影响核心（03 号文档）。"""
    sender = self._identity.facts.name if kind is MessageKind.REPLY else NOTICE_SENDER
    message = OutgoingMessage(
        channel=target.channel,
        recipient_id=target.sender_id,
        content=content,
        kind=kind,
        sender_name=sender,
        timeline_id=record.id if record is not None else None,
        timestamp=record.timestamp if record is not None else self._clock.now(),
        route=target.route,
        emoji_digest=options.emoji_digest,
        qq_action=options.qq_action,
        quote_source=options.quote_source,
        confirm_delivery=options.confirm_delivery,
        confirm_platform_delivery=options.confirm_platform_delivery,
        confirm_after_archive=options.confirm_after_archive,
        capture_confirmation=options.capture_confirmation,
        can_deliver=options.can_deliver,
        visibility=target.visibility,
        report_delivery_failure=options.report_delivery_failure,
        reply_segment=options.reply_segment,
        check_qq_source=options.check_qq_source,
    )
    sink = self._sinks.get(message.channel)
    if sink is None:
        logger.warning("通道 %s 没有接上，消息发不出去", message.channel)
        return False
    try:
        sink(message)
    except Exception:
        logger.exception("通道 %s 没能发出消息", message.channel)
        return False
    if options.confirm_delivery is not None and target.channel not in ("qq", "web"):
        options.confirm_delivery()
    return True
