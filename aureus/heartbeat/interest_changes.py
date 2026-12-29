"""用户私聊中的兴趣建议和上下文；身份由心跳确认（D79）。"""

import asyncio
import logging
from datetime import datetime, tzinfo

from aureus.agenda import FindingStore, InterestStore
from aureus.common import BudgetCalendar
from aureus.heartbeat import events
from aureus.heartbeat.context import describe_interests
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.planning import InterestAction, InterestChange
from aureus.memory.index_store import interest_event_text
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

logger = logging.getLogger(__name__)
_CONTEXT_FINDINGS = 2


def interests_enabled(interests: InterestStore | None) -> bool:
    """兴趣建议是否已装配并开启，不读取任何实际兴趣。"""
    return interests is not None and interests.config.enabled


def interest_context(
    interests: InterestStore | None,
    findings: FindingStore | None,
    *,
    is_user: bool,
    visibility: VisibilityScope,
    timezone: tzinfo | None,
) -> str:
    """兴趣关着、群聊或非用户对话时完全不注入兴趣信息。"""
    if not is_user or visibility is not VisibilityScope.USER_ONLY:
        return ""
    if not interests_enabled(interests):
        return ""
    assert interests is not None
    try:
        recent = findings.recent(_CONTEXT_FINDINGS) if findings is not None else []
        return describe_interests(interests.active(), recent, timezone)
    except Exception:
        logger.exception("兴趣上下文读不了")
        return ""


async def apply_interest(
    store: InterestStore | None,
    timeline: TimelineDatabase,
    calendar: BudgetCalendar,
    change: InterestChange,
    source: TimelineRecord,
    now: datetime,
) -> None:
    """回执收尾逐笔异步写，失败仍沿用 D79 的记录并继续语义。"""
    if store is None or not store.config.enabled:
        return
    limit = store.config.max_changes_per_day
    if source.visibility is not VisibilityScope.USER_ONLY or not limit:
        return
    try:
        query = TimelineQuery(
            event_type=events.EVENT_INTEREST_CHANGED,
            actor_type=ActorType.ME,
            latest=True,
            limit=limit,
        )
        records = await timeline.async_query(query)
        changes = sum(
            calendar.day_of(record.timestamp) == calendar.day_of(now) for record in records
        )
        if changes >= limit:
            return
        if change.action is InterestAction.ADD:
            item = await asyncio.to_thread(store.add, change.text or "", "self", source.id)
        elif change.action is InterestAction.REMOVE:
            item = await asyncio.to_thread(store.remove, change.interest_id or 0, "self_removed")
        else:
            item = await asyncio.to_thread(
                store.replace, change.interest_id or 0, change.text or "", source.id
            )
        if item is not None:
            metadata = {
                "action": change.action.value,
                "interest_id": change.interest_id or item.id,
                "new_interest_id": None if change.action is InterestAction.REMOVE else item.id,
                "text": item.text,
                "reason": change.reason,
                "source_record_id": source.id,
                "source_record_kind": record_source_kind(source),
            }
            await timeline.async_append(
                events.EVENT_INTEREST_CHANGED,
                interest_event_text(item.text, metadata),
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata=metadata,
            )
    except Exception:
        logger.exception("兴趣改动或留痕失败，不补记")
