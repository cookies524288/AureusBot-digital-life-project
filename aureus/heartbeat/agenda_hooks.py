"""从主循环搬来的日程接线；显式接收日程、反馈和时间线（D80）。"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import tzinfo
from typing import Any

from aureus.agenda import AgendaItem, AgendaStore, ItemStatus, describe_agenda, parse_due
from aureus.attention.action_memory import ActionReceipt, admit_action
from aureus.attention.focus_memory import FocusMemory
from aureus.common import (
    Clock,
)
from aureus.feedback import (
    COMMITMENT_KEPT,
    PRIOR_CONFIDENCE,
    FeedbackError,
    FeedbackRecord,
    FeedbackStore,
    Outcome,
)
from aureus.heartbeat.events import (
    EVENT_AGENDA_ADDED,
    EVENT_AGENDA_CLOSED,
    EVENT_AGENDA_DUE,
)
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.planning import (
    Plan,
    ResolutionResult,
)
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineRecord,
    VisibilityScope,
)

logger = logging.getLogger(__name__)

_STATUS_WORDS = {
    ItemStatus.DONE: "做完了",
    ItemStatus.DROPPED: "做不了",
    ItemStatus.EXPIRED: "过期了",
    ItemStatus.CANCELLED: "被用户取消了",
}


def _item_metadata(item: AgendaItem, memory: FocusMemory | None = None) -> dict[str, Any]:
    """日程事件写进时间线的 metadata。"""
    projection = {}
    if memory is not None:
        state = "added" if item.status == ItemStatus.OPEN else item.status.value
        receipt = ActionReceipt(
            f"agenda_{state}",
            "confirmed",
            f"约定「{item.content}」{_STATUS_WORDS.get(item.status, '已记下')}",
            str(item.id),
        )
        projection = receipt.metadata(memory)
    return {
        **projection,
        "item_id": item.id,
        "person_id": item.person_id,
        "content": item.content,
        "due_at": item.due_at.isoformat() if item.due_at is not None else None,
        "status": item.status.value,
        "reason": item.reason,
    }


class AgendaHooks:
    """在拍里处理约定和反馈；不拥有主循环。"""

    def __init__(
        self,
        agenda: AgendaStore | None,
        timeline: TimelineDatabase,
        clock: Clock,
        feedback: FeedbackStore | None,
        timezone: tzinfo | None,
        feedback_hormones: FeedbackHormones | None = None,
        focus_memory: FocusMemory | None = None,
    ) -> None:
        self._agenda, self._timeline, self._clock = agenda, timeline, clock
        self._feedback, self._timezone = feedback, timezone
        self._feedback_hormones = feedback_hormones
        self._focus_memory = focus_memory

    async def _apply_agenda(self, plan: Plan, person_id: int, source: TimelineRecord) -> None:
        """回执收尾逐笔异步写；保留 D74 的日程失败处理合同。"""
        agenda = self._agenda
        if agenda is None:
            return
        try:
            for resolution in plan.resolutions:
                item = await asyncio.to_thread(agenda.get, resolution.item_id)
                if item is None or item.person_id != person_id:
                    continue
                status = (
                    ItemStatus.DONE
                    if resolution.result is ResolutionResult.DONE
                    else ItemStatus.DROPPED
                )
                await self._finish_item_after_receipt(item, status, resolution.reason)
            if plan.commit is not None:
                await self._add_item(person_id, plan.commit.what, plan.commit.due_text, source)
        except sqlite3.Error:
            logger.exception("日程写不进去，这次的约定没有记下")

    async def _add_item(
        self, person_id: int, what: str, due_text: str | None, source: TimelineRecord
    ) -> None:
        agenda = self._agenda
        assert agenda is not None
        due = parse_due(due_text, self._clock.now(), self._timezone, agenda.config.max_due_days)
        expectation = await self._commitment_writer(source.id)
        item = await asyncio.to_thread(
            agenda.add,
            person_id,
            what,
            due_at=due,
            source_record_id=source.id,
            feedback_id=expectation,
        )
        if item is None:
            logger.warning("这个人名下未完成的约定已满，新的没有记下")
            return
        await self._timeline.async_append(
            event_type=EVENT_AGENDA_ADDED,
            content=f"记下了答应的事 #{item.id}：{item.content}",
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata=_item_metadata(item, self._focus_memory),
            after_insert=admit_action(self._focus_memory, "日程"),
        )

    async def _commitment_writer(
        self, source_id: int
    ) -> Callable[[sqlite3.Connection], int | None] | None:
        """Read confidence before taking the write lock. Insert only for an admitted item."""
        feedback = self._feedback
        if feedback is None:
            return None
        try:
            confidence = await asyncio.to_thread(feedback.confidence, COMMITMENT_KEPT)
            expected = PRIOR_CONFIDENCE if confidence.value is None else confidence.value
        except (FeedbackError, sqlite3.Error):
            logger.exception("承诺的反馈预期没记上")
            return None

        def write(connection: sqlite3.Connection) -> int | None:
            try:
                return feedback.record_expectation(
                    COMMITMENT_KEPT, expected, source_id, connection=connection
                )
            except (FeedbackError, sqlite3.Error):
                if not connection.in_transaction:
                    raise
                logger.exception("承诺的反馈预期没记上")
                return None

        return write

    async def _finish_item_after_receipt(
        self, item: AgendaItem, status: ItemStatus, reason: str
    ) -> None:
        agenda = self._agenda
        assert agenda is not None
        finished = await asyncio.to_thread(agenda.finish, item.id, status, reason)
        if finished is None:
            return
        closed = await self._timeline.async_append(
            event_type=EVENT_AGENDA_CLOSED,
            content=f"约定 #{item.id}「{item.content}」{_STATUS_WORDS[status]}"
            + (f"：{finished.reason}" if finished.reason else ""),
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata=_item_metadata(finished, self._focus_memory),
            after_insert=admit_action(self._focus_memory, "日程"),
        )
        settled = await asyncio.to_thread(self._settle_commitment, item, status, closed.id)
        if settled is not None and self._feedback_hormones is not None:
            await self._feedback_hormones.record_async(settled)

    def _finish_item(
        self, item: AgendaItem, status: ItemStatus, reason: str
    ) -> FeedbackRecord | None:
        """结束一条约定，记时间线；有反馈预期的补写结果（取消的不算成败）。"""
        agenda = self._agenda
        assert agenda is not None
        finished = agenda.finish(item.id, status, reason)
        if finished is None:
            return None
        closed = self._timeline.append(
            event_type=EVENT_AGENDA_CLOSED,
            content=f"约定 #{item.id}「{item.content}」{_STATUS_WORDS[status]}"
            + (f"：{finished.reason}" if finished.reason else ""),
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata=_item_metadata(finished, self._focus_memory),
            after_insert=admit_action(self._focus_memory, "日程"),
        )
        return self._settle_commitment(item, status, closed.id)

    def _settle_commitment(
        self, item: AgendaItem, status: ItemStatus, source_id: int
    ) -> FeedbackRecord | None:
        if self._feedback is None or item.feedback_id is None or status is ItemStatus.CANCELLED:
            return None
        outcome = Outcome.SUCCESS if status is ItemStatus.DONE else Outcome.FAILURE
        try:
            record = self._feedback.record_outcome(item.feedback_id, outcome)
            return record if record.source_id is not None else replace(record, source_id=source_id)
        except (FeedbackError, sqlite3.Error):
            logger.exception("承诺 #%s 的反馈结果没补上", item.id)
            return None

    async def check_agenda(self) -> None:
        """在线程里结算日程，再在心跳线程采用结果。"""
        records = await asyncio.to_thread(self._check_agenda)
        if self._feedback_hormones is not None:
            for record in records:
                await self._feedback_hormones.record_async(record)

    def _check_agenda(self) -> list[FeedbackRecord]:
        """每拍：到期的约定记一次提醒，过了宽限还没交代的算过期（D74 第 5、6 条）。

        日程读写失败只记日志，不让心跳停下：约定晚一拍处理不要紧。
        """
        agenda = self._agenda
        if agenda is None:
            return []
        now = self._clock.now()
        settled: list[FeedbackRecord] = []
        try:
            for item in agenda.overdue(now):
                record = self._finish_item(item, ItemStatus.EXPIRED, "到期后一直没交代")
                if record is not None:
                    settled.append(record)
            for item in agenda.due_unnoticed(now):
                agenda.mark_due_noticed(item.id)
                self._timeline.append(
                    event_type=EVENT_AGENDA_DUE,
                    content=f"答应的事 #{item.id} 到期了：{item.content}",
                    actor_type=ActorType.ME,
                    visibility=VisibilityScope.PRIVATE,
                    metadata=_item_metadata(item),
                )
        except sqlite3.Error:
            logger.exception("日程读不了，这一拍不检查到期")
        return settled

    def _agenda_for_context(self, person_id: int | None) -> str:
        """这个人名下未完成的约定；没有日程或认不出是谁时不放。"""
        agenda = self._agenda
        if agenda is None or person_id is None:
            return ""
        try:
            items = agenda.open_items(person_id)
        except sqlite3.Error:
            logger.exception("日程读不了，这次上下文里不放日程")
            return ""
        return describe_agenda(
            items, self._clock.now(), self._timezone, limit=agenda.config.context_items
        )
