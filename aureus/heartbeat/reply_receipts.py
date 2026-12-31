"""Settle confirmed parts of one adopted reply and release only its own window."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from aureus.heartbeat import heartbeat_flow
from aureus.heartbeat.heartbeat_routing import _platform_key
from aureus.heartbeat.person_fact_writeback import confirmed_reply
from aureus.heartbeat.reply_adoption import wait_in_conversation
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.social_observer import social_scope
from aureus.hormones import RetaliationMode

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.reply_adoption import AdoptedReply
    from aureus.heartbeat.reply_outbox import PartReceipt, ReceiptTail
    from aureus.timeline import TimelineRecord


@dataclass(slots=True, kw_only=True)
class ReplyProgress:
    """Share first-text acknowledgement with the live nudge guard on later parts."""

    text_count: int
    nontext_confirmed: bool
    acknowledged: bool = False
    confirmed_segments: set[int] = field(default_factory=set)

    def confirm(self, segment: int | None) -> bool:
        """Only a standalone action or sticker can count as a first reply without text."""
        if segment is None:
            first = not self.text_count and not self.nontext_confirmed
            self.nontext_confirmed = True
        else:
            first = not self.confirmed_segments
            self.confirmed_segments.add(segment)
        return first

    @property
    def text_complete(self) -> bool:
        """All required text parts are confirmed, including a reply with no text."""
        return len(self.confirmed_segments) == self.text_count


def reply_receipt(
    self: Heartbeat,
    adopted: AdoptedReply,
    reply_record: TimelineRecord,
    progress: ReplyProgress,
    *,
    bound_arrivals: int,
    release_recheck: Callable[[], Awaitable[None]] | None,
    can_deliver: Callable[[], bool],
    sticker_receipt: PartReceipt | None,
    followup_seconds: int,
    nudge_id: int | None,
) -> PartReceipt:
    """Use the host's live arrivals, navigation, deferred writes and delivery effects."""
    trace = adopted.thought.round_trace
    timed = trace.timed_chat if trace else None
    outcome = adopted.outcome
    selected = adopted.selected
    target = selected.perception
    target_scope = social_scope(target)
    target_key = _platform_key(selected)
    person_id = adopted.person_id
    callback, unsolicited = adopted.callback, adopted.unsolicited
    window_generation = self._navigation.window_generation
    # 正文送达后仍需复查，操作额度耗尽时由规划循环限制为一次结束判断。
    plan = outcome.plan
    continuation = plan.continuation if plan is not None else None
    reviewing_reply = bool(progress.text_count and plan and plan.reply_mode == "text")
    if (
        continuation is not None
        and not reviewing_reply
        and not continuation.can_resume(
            self._config.planner_max_rounds, self._config.planner_max_total_calls
        )
    ):
        continuation = None
    wait_seconds = outcome.plan.wait_seconds if outcome.plan is not None else 0
    recheck_planned = (
        not callback and bool(progress.text_count) and bool(wait_seconds or followup_seconds)
    )
    recheck_enqueued = False

    async def schedule_recheck() -> None:
        scheduled = False
        if can_deliver():
            if wait_seconds:
                scheduled = await wait_in_conversation(
                    self,
                    target,
                    wait_seconds,
                    trace,
                    answered=True,
                    window_generation=window_generation,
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

    def note_first_reply() -> None:
        if not callback and not unsolicited and (not timed or timed.kind == "wait"):
            heartbeat_flow.note_group_reply(self, target_scope, selected)
        if self._hormones is not None and outcome.effects is not None:
            retaliated = outcome.effects.retaliation is RetaliationMode.ALLOWED
            self._hormones.note_reply(person_id, self._clock.now(), retaliated=retaliated)

    def settle_text() -> ReceiptTail | None:
        nonlocal recheck_enqueued
        if progress.text_complete:
            if outcome.plan is not None and (thought_id := outcome.plan.thought_id) is not None:
                scope = target_scope.language_scope_key()
                self._defer_record(
                    lambda: self._thought_runtime.record_delivered(self, thought_id, scope)
                )
            if recheck_planned and not recheck_enqueued:
                recheck_enqueued = True
                self._defer_record(schedule_recheck)
        if callback:
            return None
        tail = None
        if not progress.acknowledged:
            progress.acknowledged = True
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
        if chat is not None and target_key is not None and nudge_id:
            self._defer_record(partial(chat.consume_nudge, target_key, nudge_id))
        return tail

    def after_receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
        nonlocal continuation, recheck_planned
        if sticker_receipt is not None:
            sticker_receipt(segment, accepted)
        if not accepted:
            continuation = None
            if segment is not None or not progress.text_count:
                recheck_planned = False
            release_idle_after_receipt()
            return None
        if self._navigation.window_generation == window_generation:
            self._navigation.hops = 0
        if progress.confirm(segment):
            note_first_reply()
            confirmed_reply(self, adopted, reply_record)
        if continuation is not None and progress.nontext_confirmed and progress.text_complete:
            if self._bound_arrivals == bound_arrivals and can_deliver():
                self._navigation.resume_after_reply(
                    target_scope, window_generation, continuation, reviewing_reply=reviewing_reply
                )
            continuation = None
        tail = None
        if segment is not None:
            tail = settle_text()
        elif (
            isinstance(outcome.emoji, EmojiReplyPart)
            and (emoji_selector := self._conversation.emoji_selector) is not None
        ):
            emoji_selector.record_sent(outcome.emoji.digest)
        if progress.text_complete:
            release_idle_after_receipt()
        return tail

    return after_receipt
