"""Confirm unsolicited contact and an optional private share on their respective receipts."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from aureus.feedback.store import PROACTIVE_THREAD_FOLLOWUP
from aureus.heartbeat.events import EVENT_PROACTIVE_SHARED
from aureus.heartbeat.social_observer import social_scope
from aureus.timeline import ActorType, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _InitiativeJob, _RoundTrace
    from aureus.heartbeat.lobby_motives import LobbyMotive
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.perception import Perception
    from aureus.heartbeat.reply_outbox import PartReceipt, ReceiptTail
    from aureus.heartbeat.reply_records import DeliveryStamp
    from aureus.timeline import TimelineRecord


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
                await self._thought_runtime.record_shared_finding(self, motive.finding_id)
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


def with_contact_receipt(
    self: Heartbeat,
    target: Perception,
    reply_record: TimelineRecord,
    trace: _RoundTrace | None,
    contact_receipt: PartReceipt | None,
    after_receipt: PartReceipt,
) -> PartReceipt:
    """A native or sticker receipt alone does not confirm sharing text."""
    if contact_receipt is None:
        return after_receipt
    target_scope = social_scope(target)
    acknowledged = False
    motive = trace.lobby_motive if trace else None

    def settle(segment: int | None, accepted: bool) -> ReceiptTail | None:
        nonlocal acknowledged
        contact = contact_receipt(segment, accepted)
        # A sticker can consume the D437 contact but cannot share a text motive.
        first_text = accepted and segment is not None and not acknowledged
        shared = motive if first_text and motive and motive.target == target_scope else None
        if first_text:
            acknowledged = True
        reply = after_receipt(segment, accepted)
        if contact is None and shared is None:
            return reply

        async def confirmed(stamp: DeliveryStamp) -> None:
            if contact is not None:
                await contact(stamp)
            if shared is not None:
                note_motive_delivery(self, shared, target, reply_record, stamp)
            if reply is not None:
                await reply(stamp)

        return confirmed

    return settle
