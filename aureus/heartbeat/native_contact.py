"""Apply D437 to QQ tools that send directly during an unsolicited planning round."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from aureus.heartbeat.heartbeat_idle_tasks import authorize_contact
from aureus.heartbeat.qq_native_actions import QQNativeRefusedError
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD, DeliveryStamp, delivery_callbacks

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _ReplyJob
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.perception import OutgoingMessage, Perception


def guard_native_contact(host: Heartbeat, job: _ReplyJob, target: Perception) -> _ReplyJob:
    """One confirmed contact covers native actions and the text of this turn."""
    platform = job.qq_native
    trace = job.round_trace
    route = target.route
    if platform is None or trace is None or route is None:
        return job

    async def send(message: OutgoingMessage) -> str:
        action = message.qq_action
        if action is None or action.kind in {"group_ban", "group_kick", "recall"}:
            return await platform.send(message)
        authorized = message.can_deliver
        current = trace.native_contact_current

        def allowed() -> bool:
            return current is not None and current() and authorized is not None and authorized()

        if current is not None:
            if not allowed():
                raise QQNativeRefusedError("主动联系条件已变化。")
            return await platform.send(replace(message, can_deliver=allowed))

        permit = await authorize_contact(host, target, job.person_id)
        if permit is None:
            raise QQNativeRefusedError("主动联系条件未满足。")
        current = permit.current
        if not allowed():
            raise QQNativeRefusedError("当前会话已失去 QQ 动作权限。")
        details = {
            "initiative_target": permit.target_key,
            "person_id": permit.person_id,
            "reasons": ["自主使用 QQ 会话动作"],
        }
        content = message.content or f"[QQ {action.kind}]"
        record = await host._initiative.record_message(
            content,
            message.visibility,
            {
                **details,
                INTERNAL_REPLY_RECORD: True,
                "nontext_reply": True,
                "qq_action": action.kind,
                "channel": target.channel,
                "account_id": route.account_id,
                "message_type": route.kind,
                "recipient_id": route.recipient_id,
                "temporary_group_id": route.temporary_group_id,
                "to_user": permit.target_key == "user",
            },
        )
        settle = host._initiative.delivery_receipts(record, details, 1, host._defer_record)
        stamp: DeliveryStamp | None = None

        def capture() -> None:
            nonlocal stamp
            if stamp is None:
                inbox = host._platform_inbox
                stamp = DeliveryStamp(
                    host._clock.now(), inbox.store.committed_message_id() if inbox else None
                )

        def confirmation() -> DeliveryStamp:
            assert stamp is not None
            return stamp

        async def confirmed() -> None:
            tail = settle(None, True)
            if tail is not None:
                await tail(confirmation())

        def failed() -> None:
            settle(None, False)

        confirm, fail = delivery_callbacks(
            host._timeline,
            record,
            content,
            None,
            confirmation=confirmation,
            on_confirm=confirmed,
            on_failure=failed,
            defer=host._defer_record,
        )
        try:
            if not allowed():
                raise QQNativeRefusedError("主动联系条件已变化。")
            result = await platform.send(
                replace(message, can_deliver=allowed, capture_confirmation=capture)
            )
        except (Exception, asyncio.CancelledError):
            if stamp is not None:
                confirm()
            else:
                fail("QQ 主动动作未确认送达。")
            raise
        capture()
        confirm(result)
        trace.native_contact_current = current
        return result

    return replace(job, qq_native=replace(platform, send=send))
