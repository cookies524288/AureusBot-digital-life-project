"""Schedule corrections from confirmed QQ text and recall receipts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from aureus.heartbeat.delivery_options import ReplyDeliveryOptions
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.perception import Perception, QQChatAction
from aureus.heartbeat.reply_outbox import PartReceipt, PlatformPartReceipt, ReceiptTail
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD, DeliveryStamp
from aureus.heartbeat.typo_generator import TypoPlan
from aureus.safety import ACTION_REPLY_TO_USER
from aureus.timeline import ActorType

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

_TYPO_CORRECTION_DELAY_SECONDS = (1.0, 2.5)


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
        resend_delay = (
            delay * typos.config.recall_resend_delay_multiplier if plan.mode == "recall" else 0.0
        )
        self._typo_due.append(
            (
                self._clock.now() + timedelta(seconds=delay),
                lambda: self._deliver_typo_correction(
                    correction_target, plan, can_deliver, resend_delay=resend_delay
                ),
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
    self: Heartbeat,
    target: Perception,
    plan: TypoPlan,
    can_deliver: Callable[[], bool],
    *,
    resend_delay: float = 0.0,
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

        async def resend() -> None:
            if not self._permissions.check(ACTION_REPLY_TO_USER).allowed:
                return
            await send(plan.original)

        def recalled(_segment: int | None, accepted: bool) -> ReceiptTail | None:
            if not accepted:
                return None

            async def schedule_resend(_stamp: DeliveryStamp) -> None:
                if not can_deliver() or not self._permissions.check(ACTION_REPLY_TO_USER).allowed:
                    return
                if resend_delay <= 0:
                    await resend()
                    return
                self._typo_due.append(
                    (
                        self._clock.now() + timedelta(seconds=resend_delay),
                        resend,
                    )
                )
                self._wake.set()

            return schedule_resend

        await send(
            "", action=QQChatAction("recall", target_id=route.message_id), on_receipt=recalled
        )
    else:
        await send(plan.correction, quote=plan.mode == "quote")
