"""将通道逐段投递的事实追加到时间线（3.15），不改写已存在的回复记录。"""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
    EVENT_RECALL_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.round_timing import RoundTiming
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, TimelineRecord

INTERNAL_REPLY_RECORD = "outbox_internal"
PLANNED_REPLY_EMOJI = "planned_emoji"
RECONCILED_REPLY = "reconciled_after_restart"
REPLY_DELIVERY_EVENTS = (EVENT_REPLY_DELIVERED, EVENT_REPLY_DELIVERY_FAILED)
_EVENT_PLANNED_EMOJI_ADOPTED = "reply_planned_emoji_adopted"
REPLY_SETTLEMENT_EVENTS = (*REPLY_DELIVERY_EVENTS, _EVENT_PLANNED_EMOJI_ADOPTED)


async def record_planned_emoji_adoption(timeline: TimelineDatabase, reply: TimelineRecord) -> None:
    """晚到原定图真正进入出站时追加凭据，不改写原草稿。"""
    await timeline.async_append(
        _EVENT_PLANNED_EMOJI_ADOPTED,
        "",
        ActorType.SYSTEM,
        visibility=reply.visibility,
        metadata={INTERNAL_REPLY_RECORD: True, "reply_id": reply.id},
    )


def _delivery_metadata(reply: TimelineRecord) -> dict[str, Any]:
    fields: dict[str, Any] = {"channel": reply.metadata.get("channel", ""), "reply_id": reply.id}
    for key in (
        "round_id",
        "image_submission_sequence",
        "organ_calls",
        "planner_tools",
        "total_first_token_ms",
        "account_id",
        "recipient_id",
        "message_type",
        "temporary_group_id",
        "to_user",
        "initiative",
        PLANNED_REPLY_EMOJI,
        "boredom_navigation",
        "chat_play",
        "social_action",
        "source_inbox_message_id",
    ):
        if key in reply.metadata:
            fields[key] = reply.metadata[key]
    return fields


def unsettled_reply_parts(
    reply: TimelineRecord, receipts: Iterable[TimelineRecord]
) -> set[int | None]:
    """找出原定但没有终态的段；None 指一份独立表情或动作。"""
    meta = reply.metadata
    if meta.get("optional_action") is True:
        return set()
    if meta.get("nontext_reply"):
        missing: set[int | None] = {None}
    else:
        missing = set(range(1, len(meta.get("reply_segments") or [None]) + 1))
        if meta.get(PLANNED_REPLY_EMOJI):
            missing.add(None)
    settled: set[int | None] = set()
    for receipt in receipts:
        if receipt.event_type == _EVENT_PLANNED_EMOJI_ADOPTED:
            missing.add(None)
            continue
        if receipt.metadata.get(RECONCILED_REPLY):
            return set()
        segment = receipt.metadata.get("segment")
        if segment is None or type(segment) is int:
            settled.add(segment)
    return missing - settled


def reconcile_incomplete_replies(timeline: TimelineDatabase, cutoff: datetime) -> None:
    """启动时为超过宽限期的草稿追加一条终态，不接触发件队列（D154、D162）。"""
    drafts = [
        draft
        for draft in timeline.query(
            TimelineQuery(
                event_type=EVENT_MESSAGE, metadata={INTERNAL_REPLY_RECORD: True}, limit=-1
            )
        )
        if draft.timestamp < cutoff
    ]
    if not drafts:
        return
    receipts: dict[int, list[TimelineRecord]] = {draft.id: [] for draft in drafts}
    for receipt in timeline.query(
        TimelineQuery(event_types=REPLY_SETTLEMENT_EVENTS, since_id=drafts[0].id, limit=-1)
    ):
        reply_id = receipt.metadata.get("reply_id")
        if type(reply_id) is int and reply_id in receipts:
            receipts[reply_id].append(receipt)
    for draft in drafts:
        missing = unsettled_reply_parts(draft, receipts[draft.id])
        if missing:
            timeline.append(
                EVENT_REPLY_DELIVERY_FAILED,
                "进程中断，未确认全部段。",
                ActorType.SYSTEM,
                visibility=draft.visibility,
                metadata={
                    **_delivery_metadata(draft),
                    RECONCILED_REPLY: True,
                    "missing_segments": sorted(part for part in missing if part is not None),
                    "missing_nontext": None in missing,
                },
            )


@dataclass(frozen=True, slots=True)
class DeliveryStamp:
    """Evidence captured at confirmation, before deferred receipt writes."""

    at: datetime
    inbox_water: int | None


class DeliveryConfirm(Protocol):
    """平台确认某段送达；能返回原件号的通道一并传入。"""

    def __call__(self, platform_message_id: str = "") -> None:
        """仅在收到肯定回执后调用。"""
        ...


def delivery_callbacks(
    timeline: TimelineDatabase,
    reply: TimelineRecord,
    content: str,
    segment: int | None,
    *,
    on_confirm: Callable[[], Awaitable[None]] | None = None,
    confirmation: Callable[[], DeliveryStamp] | None = None,
    on_failure: Callable[[], None] | None = None,
    on_rule_memory: Callable[[TimelineRecord], Awaitable[None]] | None = None,
    timing: RoundTiming | None = None,
    defer: Callable[[Callable[[], Awaitable[None]]], None] | None = None,
) -> tuple[DeliveryConfirm, Callable[[str], None]]:
    """最多保留一个投递结果；网页同一条发给多个连接时不重复记录。"""
    if on_confirm is not None and defer is None:
        raise ValueError("异步回执收尾必须通过心跳回执队列提交。")
    fields = _delivery_metadata(reply)
    if segment is not None:
        fields["segment"] = segment
        fields["segment_total"] = len(reply.metadata.get("reply_segments") or [content])
    settled = False

    async def record_confirmed(details: dict[str, Any]) -> None:
        async def finish() -> None:
            delivered = await timeline.async_append(
                EVENT_REPLY_DELIVERED,
                content,
                ActorType.ME,
                visibility=reply.visibility,
                metadata=details,
            )
            if on_rule_memory is not None:
                await on_rule_memory(delivered)
            if on_confirm is not None:
                await on_confirm()
            if segment is not None and reply.metadata.get("recall_feedback_refs"):
                await timeline.async_append(
                    EVENT_RECALL_REPLY_DELIVERED,
                    "一段带召回参考的回复已投递。",
                    ActorType.SYSTEM,
                    visibility=reply.visibility,
                    metadata={"reply_id": reply.id, "segment": segment},
                )

        await wait_for_cleanup(asyncio.create_task(finish(), name="aureus-reply-receipt"))

    async def record_failed(reason: str) -> None:
        await timeline.async_append(
            EVENT_REPLY_DELIVERY_FAILED,
            reason,
            ActorType.SYSTEM,
            visibility=reply.visibility,
            metadata=fields,
        )
        if on_failure is not None:
            on_failure()

    def confirm(platform_message_id: str = "") -> None:
        nonlocal settled
        if settled:
            return
        details = fields.copy()
        if confirmation is not None and reply.metadata.get("initiative"):
            stamp = confirmation()
            details.update(confirmed_at=stamp.at.isoformat(), inbox_water=stamp.inbox_water)
        if platform_message_id:
            details["message_id"] = platform_message_id
        if timing is not None:
            total = (
                0
                if reply.metadata.get("nontext_reply")
                else len(reply.metadata.get("reply_segments") or [reply.content])
            )
            details["stage_timings"] = timing.observe_delivery(segment, total)
            if (first_token_ms := timing.total_first_token_ms()) is not None:
                details["total_first_token_ms"] = first_token_ms
            if (end_to_end_ms := timing.total_end_to_end_ms()) is not None:
                details["total_end_to_end_ms"] = end_to_end_ms
        if defer is not None:
            settled = True
            defer(lambda: record_confirmed(details))
            return
        timeline.append(
            EVENT_REPLY_DELIVERED,
            content,
            ActorType.ME,
            visibility=reply.visibility,
            metadata=details,
        )
        settled = True
        if segment is not None and reply.metadata.get("recall_feedback_refs"):
            timeline.append(
                EVENT_RECALL_REPLY_DELIVERED,
                "一段带召回参考的回复已投递。",
                ActorType.SYSTEM,
                visibility=reply.visibility,
                metadata={"reply_id": reply.id, "segment": segment},
            )

    def fail(reason: str) -> None:
        nonlocal settled
        if settled:
            return
        if segment is not None:
            reason = f"第 {segment}/{fields['segment_total']} 段：{reason}"
        if defer is not None:
            settled = True
            defer(lambda: record_failed(reason))
            return
        timeline.append(
            EVENT_REPLY_DELIVERY_FAILED,
            reason,
            ActorType.SYSTEM,
            visibility=reply.visibility,
            metadata=fields,
        )
        settled = True
        if on_failure is not None:
            on_failure()

    return confirm, fail
