"""Prepare and queue one adopted reply while retaining live per-part delivery guards."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aureus.heartbeat import heartbeat_flow
from aureus.heartbeat.delivery_options import ReplyDeliveryOptions
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.heartbeat_idle_tasks import authorize_contact
from aureus.heartbeat.heartbeat_lifecycle import _Phase
from aureus.heartbeat.heartbeat_routing import _platform_key
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.initiative_receipts import with_contact_receipt
from aureus.heartbeat.lobby_motives import adopt_motive
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.reply_adoption import wait_in_conversation
from aureus.heartbeat.reply_outbox import EmojiReplyPart, PartReceipt, ReceiptTail
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD, PLANNED_REPLY_EMOJI
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_callbacks import allows_subagent
from aureus.hormones import RetaliationMode
from aureus.timeline import ActorType

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_idle_tasks import ContactPermit
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.reply_adoption import AdoptedReply
    from aureus.heartbeat.typo_generator import TypoPlan
    from aureus.timeline import TimelineRecord


def _prepare_segments(
    self: Heartbeat, adopted: AdoptedReply
) -> tuple[tuple[str, ...], tuple[TypoPlan, ...]]:
    """Use the host's live typo generator and current QQ quote and recall capabilities."""
    target = adopted.selected.perception
    outcome = adopted.outcome
    segments = outcome.reply_segments
    typo_plans: tuple[TypoPlan, ...] = ()
    if (
        self._typos is not None
        and segments
        and target.channel == "qq"
        and target.route is not None
        and outcome.qq_action is None
        and (outcome.plan is None or outcome.plan.reply_mode == "text")
    ):
        typo_plans = tuple(
            self._typos.plan(
                part,
                quote=self._can_quote_reply(target),
                recall=self._conversation.qq_actions_enabled
                and target.route.temporary_group_id is None,
                private=target.route.kind == "private",
            )
            for part in segments
        )
        segments = tuple(part.text for part in typo_plans)
    return segments, typo_plans


def _draft_metadata(
    adopted: AdoptedReply,
    segments: tuple[str, ...],
    round_metadata: dict[str, Any],
    boredom: bool,
) -> dict[str, Any]:
    thought = adopted.thought
    trace = thought.round_trace
    selected = adopted.selected
    target = selected.perception
    callback = adopted.callback
    outcome = adopted.outcome
    round_metadata.pop("in_reply_to", None)
    round_metadata.pop("in_reply_to_inbox_ids", None)
    metadata: dict[str, Any] = {
        "channel": target.channel,
        **round_metadata,
        INTERNAL_REPLY_RECORD: True,
        "organ_id": outcome.response.organ_id if outcome.response is not None else "planner",
        "strategy": thought.strategy.to_metadata(),
    }
    if outcome.target_record_id is not None and not callback and selected.record.id > 0:
        metadata.update(reply_sources([selected.record]))
    if not segments:
        metadata["nontext_reply"] = True
    elif outcome.emoji is not None:
        metadata[PLANNED_REPLY_EMOJI] = True
    if outcome.qq_action is not None:
        metadata["qq_action"] = outcome.qq_action.kind
    if outcome.plan and outcome.plan.reply_mode in ("repeat", "sticker_duel"):
        metadata["chat_play"] = True
    if len(segments) > 1:
        metadata["reply_segments"] = list(segments)
    if trace and trace.owner_nudge:
        metadata["chat_nudge_id"] = trace.owner_nudge.id
    if (
        trace
        and not trace.is_timed_recheck
        and outcome.plan
        and outcome.plan.followup_seconds
        and not outcome.plan.wait_seconds
    ):
        metadata["followup_seconds"] = outcome.plan.followup_seconds
    if outcome.plan is not None and not adopted.used_platform_history and not callback:
        metadata["plan"] = outcome.plan.to_metadata()
    if outcome.recall_keywords:
        metadata["recall_keywords"] = list(outcome.recall_keywords)
        metadata["recall_record_ids"] = list(outcome.recall_record_ids)
    if outcome.recall_source_keys:
        metadata["recall_source_keys"] = list(outcome.recall_source_keys)
    if outcome.recall_feedback_refs:
        metadata["recall_feedback_refs"] = list(outcome.recall_feedback_refs)
    if outcome.effects is not None:
        metadata["hormones"] = outcome.effects.to_metadata()
    if target.trust is TrustLevel.VERIFIED_USER:
        metadata["to_user"] = True
    if boredom and thought.navigation_opened:
        metadata["boredom_navigation"] = True
    if target.route is not None:
        metadata.update(
            account_id=target.route.account_id,
            recipient_id=target.route.recipient_id,
            message_type=target.route.kind,
            temporary_group_id=target.route.temporary_group_id,
        )
    return metadata


async def _record_draft(
    self: Heartbeat,
    adopted: AdoptedReply,
    segments: tuple[str, ...],
    metadata: dict[str, Any],
    permit: ContactPermit | None,
) -> tuple[TimelineRecord, PartReceipt | None]:
    """Reserve a contact receipt only after the host records the authorized draft."""
    target = adopted.selected.perception
    text = "\n".join(segments)
    if permit is None:
        reply_record = await self._timeline.async_append(
            event_type=EVENT_MESSAGE,
            content=text,
            actor_type=ActorType.ME,
            visibility=target.visibility,
            metadata=metadata,
        )
        return reply_record, None
    trace = adopted.thought.round_trace
    if trace and trace.timed_chat and trace.timed_chat.kind == "followup":
        metadata["timed_followup"] = True
    outcome = adopted.outcome
    contact_details = {
        "initiative_target": permit.target_key,
        "person_id": permit.person_id,
        "reasons": ["自主决定发言"],
    }
    reply_record = await self._initiative.record_message(
        text,
        target.visibility,
        {
            **metadata,
            **contact_details,
        },
    )
    contact_receipt = self._initiative.delivery_receipts(
        reply_record,
        contact_details,
        len(segments)
        + int(outcome.emoji is not None or (outcome.qq_action is not None and not segments)),
        self._defer_record,
    )
    return reply_record, contact_receipt


def _handoff_sticker(
    self: Heartbeat,
    adopted: AdoptedReply,
    reply_record: TimelineRecord,
    text_count: int,
    route_permitted: Callable[[], bool],
    check_original: Callable[[], bool],
) -> PartReceipt | None:
    """Transfer selection to the host's follow-up queue only after registration succeeds."""
    thought = adopted.thought
    trace = thought.round_trace
    selected = adopted.selected
    target_key = _platform_key(selected)
    outcome = adopted.outcome
    inbox = adopted.inbox
    source_ids = [
        identifier
        for heard in thought.replying_to
        if type(identifier := heard.record.metadata.get("inbox_message_id")) is int
    ]
    if (
        text_count
        and target_key is not None
        and target_key.platform == "qq"
        and inbox is not None
        and outcome.emoji is None
        and (outcome.emoji_task is not None or outcome.after_text_selection is not None)
        and source_ids
        and len(source_ids) == len(thought.replying_to)
    ):
        receipt = self._register_sticker_followup(
            target_key,
            selected,
            inbox.store,
            max(source_ids),
            reply_record,
            outcome,
            text_count,
            route_permitted,
            check_original,
        )
        if trace is not None:
            trace.sticker_selection = None
        return receipt
    if outcome.emoji_task is not None:
        if trace is not None and trace.sticker_selection is outcome.emoji_task:
            trace.cancel_sticker()
        else:
            outcome.emoji_task.cancel()
    return None


async def deliver_adopted_reply(
    self: Heartbeat,
    adopted: AdoptedReply,
    bound_arrivals: int,
    rest_navigation: Callable[[], None],
    release_recheck: Callable[[], Awaitable[None]] | None,
) -> None:
    """Keep the host's clear generation, route grants and original live through channel handoff."""
    thought = adopted.thought
    trace = thought.round_trace
    timed = trace.timed_chat if trace else None
    selected = adopted.selected
    target, target_key = selected.perception, _platform_key(selected)
    person_id = adopted.person_id
    inbox, residence = adopted.inbox, adopted.residence
    unsolicited, callback = adopted.unsolicited, adopted.callback
    outcome = adopted.outcome
    permit = None
    uncleared = self._reply_outbox.until_clear(target)
    target_scope = social_scope(target)
    native_contact = trace.native_contact_current if trace else None
    if unsolicited and native_contact is None:
        permit = await authorize_contact(self, target, person_id)
        if permit is None:
            rest_navigation()
            await self._record_round_delivery_block(thought, "主动联系条件未满足，未投递。")
            return
    await self._focus_memory.record_rule_items(
        (selected.record,),
        reason="自己决定回应的原消息",
        scope_label=target_key.recipient_id if target_key else target.channel,
        now=self._clock.now(),
    )
    if trace and trace.pending_empathy and record_source_kind(selected.record) == "inbox":
        # Only the selected original can qualify now. Recheck retention and deduplicate.
        await self._empathy_focus.record(
            trigger
            for trigger in trace.pending_empathy
            if trigger.source_record_id == selected.record.id
        )
    segments, typo_plans = _prepare_segments(self, adopted)
    metadata = _draft_metadata(
        adopted,
        segments,
        {} if callback else self._round_metadata(thought),
        self._navigation.boredom,
    )
    chosen = outcome.plan.motive if outcome.plan else None
    if chosen and not (
        segments and await adopt_motive(self, trace, target, person_id, permit, chosen)
    ):
        rest_navigation()
        await self._record_round_delivery_block(thought, "主动联系素材或会话已变化，未投递。")
        return
    reply_record, contact_receipt = await _record_draft(self, adopted, segments, metadata, permit)
    acknowledged = False
    graceful_local_delivery = (
        not callback
        and permit is None
        and self._phase is _Phase.STOPPING
        and target_key is None
        and residence is None
    )

    def route_permitted() -> bool:
        return (
            uncleared()
            and (native_contact is None or native_contact())
            and (permit is None or permit.current())
            and (not callback or allows_subagent(self, target))
            and (residence is None or (inbox is not None and inbox.permits(residence)))
            and (target_key is None or inbox is None or inbox.allows(target_key))
            and self.allows_emoji_delivery()
        )

    def check_original() -> bool:
        return (
            self._conversation.source_available(selected)
            and self._conversation.history_current(thought.round_trace)
            and (trace is None or self._chat_round_current(trace, selected, acknowledged))
        )

    def can_deliver() -> bool:
        return route_permitted() and self._session_enabled(target_scope) and check_original()

    receipt = _handoff_sticker(
        self, adopted, reply_record, len(segments), route_permitted, check_original
    )
    window_generation = self._navigation.window_generation
    confirmed_segments: set[int] = set()
    continuation = outcome.plan.continuation if outcome.plan is not None else None
    if continuation is not None and not continuation.can_resume(
        self._config.planner_max_rounds, self._config.planner_max_total_calls
    ):
        continuation = None
    nontext_confirmed = outcome.emoji is None and (outcome.qq_action is None or bool(segments))
    # A successful typo recall changes history itself. Recheck the incoming
    # original, not the obsolete page revision, before correcting or resending.
    correction_receipt = self._typo_receipt(
        target,
        typo_plans,
        lambda: (
            route_permitted()
            and self._session_enabled(target_scope)
            and self._conversation.source_available(selected)
        ),
    )
    wait_seconds = outcome.plan.wait_seconds if outcome.plan is not None else 0
    followup_seconds = metadata.get("followup_seconds", 0)
    recheck_planned = not callback and bool(segments) and bool(wait_seconds or followup_seconds)
    recheck_enqueued = False

    async def schedule_recheck() -> None:
        scheduled = False
        if can_deliver():
            if wait_seconds:
                scheduled = await wait_in_conversation(
                    self, target, wait_seconds, trace, answered=True
                )
            elif (chat := self._conversation.chat_plugins) is not None:
                scheduled = await chat.recheck("followup", target, followup_seconds)
        if not scheduled:
            self._navigation.leave_idle_conversation(
                key=target_scope, window_generation=window_generation
            )

    def release_idle_after_receipt() -> None:
        if recheck_planned or recheck_enqueued or continuation:
            return
        if release_recheck:
            self._defer_record(release_recheck)
        else:
            self._navigation.leave_idle_conversation(
                key=target_scope, window_generation=window_generation
            )

    def after_receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
        nonlocal acknowledged, continuation, nontext_confirmed
        nonlocal recheck_enqueued, recheck_planned
        tail = None
        if receipt is not None:
            receipt(segment, accepted)
        if not accepted:
            continuation = None
            if segment is not None or not segments:
                recheck_planned = False
            release_idle_after_receipt()
            return None
        if self._navigation.window_generation == window_generation:
            self._navigation.hops = 0
        if segment is None:
            # An accompanying sticker cannot stand in for an undelivered text reply.
            first_reply = not segments and not nontext_confirmed
            nontext_confirmed = True
        else:
            first_reply = not confirmed_segments
            confirmed_segments.add(segment)
        if first_reply and not callback and not unsolicited and (not timed or timed.kind == "wait"):
            heartbeat_flow.note_group_reply(self, target_scope, selected)
        if first_reply and self._hormones is not None and outcome.effects is not None:
            retaliated = outcome.effects.retaliation is RetaliationMode.ALLOWED
            self._hormones.note_reply(person_id, self._clock.now(), retaliated=retaliated)
        all_delivered = nontext_confirmed and len(confirmed_segments) == len(segments)
        if continuation is not None and all_delivered:
            if self._bound_arrivals == bound_arrivals and can_deliver():
                self._navigation.resume_after_reply(target_scope, window_generation, continuation)
            continuation = None
        if segment is None:
            if (
                isinstance(outcome.emoji, EmojiReplyPart)
                and (emoji_selector := self._conversation.emoji_selector) is not None
            ):
                emoji_selector.record_sent(outcome.emoji.digest)
            if not segments or len(confirmed_segments) == len(segments):
                release_idle_after_receipt()
            return None
        if (
            len(confirmed_segments) == len(segments)
            and outcome.plan is not None
            and (thought_id := outcome.plan.thought_id) is not None
        ):
            scope = target_scope.language_scope_key()
            self._defer_record(
                lambda: self._thought_runtime.record_delivered(self, thought_id, scope)
            )
        if recheck_planned and not recheck_enqueued and len(confirmed_segments) == len(segments):
            recheck_enqueued = True
            self._defer_record(schedule_recheck)
        if callback:
            if len(confirmed_segments) == len(segments):
                release_idle_after_receipt()
            return None
        if not acknowledged:
            acknowledged = True
            tail = self._after_reply_delivery(
                selected,
                outcome.plan,
                person_id,
                reply_record,
                is_timed_followup=bool(
                    trace and trace.timed_chat and trace.timed_chat.kind == "followup"
                ),
            )
        chat = self._conversation.chat_plugins
        nudge_id = metadata.get("chat_nudge_id")
        if chat is not None and target_key is not None and nudge_id:
            nudge_target = target_key
            self._defer_record(lambda: chat.consume_nudge(nudge_target, nudge_id))
        if len(confirmed_segments) == len(segments):
            release_idle_after_receipt()
        return tail

    if metadata.get("boredom_navigation"):
        self._navigation.boredom_reply_id = reply_record.id
    self._deliver_reply(
        target,
        reply_record,
        segments,
        options=ReplyDeliveryOptions(
            emoji=outcome.emoji,
            qq_action=outcome.qq_action,
            quote_source=outcome.quote_source,
            quote_mode=outcome.quote_mode,
            inbox_message_id=outcome.inbox_message_id,
            can_deliver=None if graceful_local_delivery else can_deliver,
            on_receipt=with_contact_receipt(
                self, target, reply_record, trace, contact_receipt, after_receipt
            ),
            on_platform_receipt=correction_receipt,
            timing=trace.timing if trace is not None else None,
        ),
    )
