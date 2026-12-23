"""主动联系的计数、等待和记录；写入失败就少主动，不保存补记材料（D76、D78）。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from aureus.attention.action_memory import ActionReceipt, admit_action
from aureus.attention.focus_memory import FocusMemory
from aureus.common import BudgetCalendar, InitiativeConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.clock import Clock
from aureus.feedback import (
    PRIOR_CONFIDENCE,
    PROACTIVE_CONTACT,
    FeedbackRecord,
    FeedbackStore,
    Outcome,
)
from aureus.feedback.store import ResponseEvidence
from aureus.heartbeat.chat_history import record_route
from aureus.heartbeat.events import (
    EVENT_INITIATIVE_CONSIDERED,
    EVENT_INITIATIVE_RESULT,
    EVENT_MESSAGE,
)
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.inbox_contact import InitiativeContacts
from aureus.heartbeat.inbox_store import InboxMessage
from aureus.heartbeat.initiative import USER_TARGET, InitiativeDecision, InitiativeState
from aureus.heartbeat.initiative_history import InitiativeHistory, read_initiative_histories
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.planning import InitiativePlan
from aureus.heartbeat.reply_outbox import PartReceipt, ReceiptTail
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD, DeliveryStamp
from aureus.organs import OrganResponse
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

logger = logging.getLogger(__name__)

InitiativeSend = Callable[[Perception, TimelineRecord, PartReceipt], None]


class InitiativeTracker:
    """只在心跳线程里记录主动行为，器官任务不持有也不修改这些状态。"""

    def __init__(
        self,
        config: InitiativeConfig,
        timeline: TimelineDatabase,
        feedback: FeedbackStore | None,
        calendar: BudgetCalendar,
        *,
        feedback_hormones: FeedbackHormones | None = None,
        clock: Clock | None = None,
        focus_memory: FocusMemory | None = None,
    ) -> None:
        self.config = config
        self.state = InitiativeState()
        self.failed = False
        self._timeline = timeline
        self._feedback = feedback
        self._feedback_hormones = feedback_hormones
        self._clock = clock
        self._focus_memory = focus_memory
        self._settlement_lock = asyncio.Lock()
        self._calendar = calendar
        self._day: date | None = None
        self._messages: dict[str, dict[int, TimelineRecord]] = {}
        self._targets: dict[str, InitiativeState] = {}
        self.friend_revision = 0
        self._awaiting_receipt = False
        self._last_send: datetime | None = None
        self._restored = False
        self._contacts: InitiativeContacts | None = None
        self._blocked_by = ""

    @property
    def enabled(self) -> bool:
        """运行时实际采用的开关，扮演模式和缺规划器时由心跳关闭。"""
        return self.config.enabled

    @property
    def can_consider(self) -> bool:
        """这一拍已恢复历史且没有读写失败时才允许考虑。"""
        return self.enabled and self._restored and not self.failed and not self._awaiting_receipt

    def _read(self, now: datetime) -> dict[str, InitiativeHistory]:
        return read_initiative_histories(
            self._timeline, self._calendar, now, self.config, self._contacts
        )

    def _adopt(self, now: datetime, histories: dict[str, InitiativeHistory]) -> None:
        self._targets.clear()
        self.friend_revision += 1
        self._messages.clear()
        self.state = histories[USER_TARGET].state
        self._last_send = histories[USER_TARGET].last_send
        for key, history in histories.items():
            if key != USER_TARGET:
                self._targets[key] = history.state
            if history.pending:
                self._messages[key] = {item.message.id: item.message for item in history.pending}
        self._day = self._calendar.day_of(now)
        self._restored = True

    def restore(self, now: datetime, contacts: InitiativeContacts | None = None) -> None:
        """Restore state and settle original replies during synchronous wake-up."""
        self._contacts = contacts
        try:
            histories = self._read(now)
            self._adopt(now, histories)
            for key, history in histories.items():
                for item in history.pending:
                    if item.answer_at is not None:
                        self._finish(
                            item.message,
                            answered=self._within_answer_window(item.message, item.answer_at),
                            inbox_id=item.inbox_id,
                            key=key,
                        )
                        self._update_target(key, unanswered_streak=0)
        except Exception:
            self.failed = True
            logger.exception("主动联系的历史读不了，这一拍不主动")

    async def restore_async(self, now: datetime, contacts: InitiativeContacts | None) -> None:
        """Keep reads and settlement writes off the production heartbeat loop."""
        self._contacts = contacts
        try:
            histories = await self._timeline.async_read(self._read, now)
            self._adopt(now, histories)
            for key, history in histories.items():
                for item in history.pending:
                    if item.answer_at is not None:
                        await self._settle(key, item.message, item.answer_at, item.inbox_id)
        except Exception:
            self.failed = True
            logger.exception("主动联系的历史读不了，这一拍不主动")

    async def begin_beat(self, now: datetime) -> None:
        """每拍重置故障标记，跨预算日清次数；未读到历史时再尝试读取。"""
        self.failed = False
        if not self._restored:
            await self.restore_async(now, self._contacts)
        day = self._calendar.day_of(now)
        if self._day != day:
            self.state = replace(self.state, contacts_today=0)
            self._day = day

    def consider(self, decision: InitiativeDecision) -> bool:
        """记录把关结果；同一个拦截原因只记一行日志。"""
        if decision.blocked_by != self._blocked_by:
            self._blocked_by = decision.blocked_by
            if decision.blocked_by:
                logger.debug("这一拍不主动：%s", decision.blocked_by)
        return self.can_consider and decision.allowed

    def start(self, now: datetime) -> None:
        """材料齐全、即将创建后台任务时才开始计算考虑间隔。"""
        self.state = replace(self.state, last_considered_at=now)

    def global_ready(self, now: datetime) -> bool:
        """实际发送产生全局间隔；规划器跳过只冷却自己的候选。"""
        return self._last_send is None or now - self._last_send >= timedelta(
            hours=self.config.min_interval_hours
        )

    def target_state(self, key: str, now: datetime) -> InitiativeState:
        """All targets in the bounded history window were loaded together at wake-up."""
        if key == USER_TARGET:
            return self.state
        return self._targets.get(key, InitiativeState())

    def _update_target(self, key: str, **updates: Any) -> None:
        if key == USER_TARGET:
            self.state = replace(self.state, **updates)
        else:
            previous = self._targets.get(key, InitiativeState())
            self._targets[key] = replace(previous, **updates)
            if key.startswith("friend:") and self._targets[key] != previous:
                self.friend_revision += 1

    async def record_message(
        self, content: str, visibility: VisibilityScope, metadata: dict[str, Any]
    ) -> TimelineRecord:
        """先记齐考虑材料再交回心跳发送；读预期或写消息失败直接交给调用方处理。"""
        confidence = (
            (await asyncio.to_thread(self._feedback.confidence, PROACTIVE_CONTACT)).value
            if self._feedback
            else None
        )
        return await self._timeline.async_append(
            event_type=EVENT_MESSAGE,
            content=content,
            actor_type=ActorType.ME,
            visibility=visibility,
            metadata={
                **metadata,
                "initiative": True,
                "initiative_answer_window_hours": (
                    self.config.group_answer_window_hours
                    if target_key(metadata).startswith("group:")
                    else self.config.answer_window_hours
                ),
                "initiative_expected": confidence if confidence is not None else PRIOR_CONFIDENCE,
            },
        )

    def _note_recorded(self, message: TimelineRecord) -> None:
        """Charge a confirmed contact in its actual delivery budget day (D437)."""
        day = self._calendar.day_of(message.timestamp)
        current_day = self._calendar.day_of(self._clock.now()) if self._clock else day
        count = self.state.contacts_today if current_day == self._day else 0
        self._day = current_day
        self.state = replace(self.state, contacts_today=count + int(day == current_day))
        self._last_send = message.timestamp
        self._update_target(target_key(message.metadata), last_sent_at=message.timestamp)
        self._wait_for_answer(message)

    def _wait_for_answer(self, message: TimelineRecord) -> None:
        key = target_key(message.metadata)
        self._messages.setdefault(key, {})[message.id] = message
        self._update_target(key, pending_since=message.timestamp)

    async def _record_expectation(self, message: TimelineRecord) -> int | None:
        if self._feedback is not None:
            try:
                return await asyncio.to_thread(
                    self._feedback.record_expectation,
                    PROACTIVE_CONTACT,
                    message.metadata["initiative_expected"],
                    source_id=message.id,
                )
            except Exception:
                self.failed = True
                logger.exception("主动联系的反馈预期没记上，不补记")
        return None

    async def record_considered(self, metadata: dict[str, Any]) -> None:
        """每次考虑留一次记录；写失败只记日志，不缓存、不补写。"""
        self._note_retry_cooldown(metadata)
        if metadata.get("failure"):
            self.failed = True
        try:
            await self._timeline.async_append(
                event_type=EVENT_INITIATIVE_CONSIDERED,
                content="考虑主动联系：" + "；".join(metadata["reasons"]),
                actor_type=ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata=metadata,
            )
        except Exception:
            self.failed = True
            logger.exception("主动联系的考虑记录没写进去，不补记")

    def _note_retry_cooldown(self, metadata: dict[str, Any]) -> None:
        if metadata.get("decided") in ("skip", "failed") and self._clock is not None:
            self._update_target(target_key(metadata), last_skipped_at=self._clock.now())

    async def complete(
        self,
        metadata: dict[str, Any],
        plan: InitiativePlan | None,
        response: OrganResponse | None,
        target: Perception | None,
        parts: tuple[str, ...],
        send: InitiativeSend,
        failure: str,
        defer: Callable[[Callable[[], Awaitable[None]]], None],
    ) -> int | None:
        """收器官建议后先记消息、再发出；独立尝试反馈和考虑记录，不缓存失败材料。"""
        metadata = {**metadata, "plan": plan.to_metadata() if plan is not None else None}
        if plan is not None and plan.reach_out and target is None:
            failure = failure or "通道不在了"
        if (
            plan is not None
            and plan.reach_out
            and response is not None
            and target is not None
            and not failure
        ):
            try:
                route = target.route
                route_metadata = (
                    {
                        "account_id": route.account_id,
                        "recipient_id": route.recipient_id,
                        "message_type": route.kind,
                        "temporary_group_id": route.temporary_group_id,
                    }
                    if route is not None
                    else {}
                )
                message = await self.record_message(
                    "\n".join(parts),
                    target.visibility,
                    {
                        **metadata,
                        "to_user": target_key(metadata) == USER_TARGET,
                        "channel": target.channel,
                        "organ_id": response.organ_id,
                        "reply_segments": list(parts),
                        INTERNAL_REPLY_RECORD: True,
                        **route_metadata,
                    },
                )
                metadata["message_id"] = message.id
                receipt = self.delivery_receipts(message, metadata, len(parts), defer)
                send(target, message, receipt)
            except Exception:
                self._awaiting_receipt = False
                self.failed = True
                logger.exception("主动联系没能发出，这一拍不再主动")
                failure = "主动联系读写状态失败"
            else:
                return message.id
        decided = "skip" if plan is not None and not plan.reach_out and not failure else "failed"
        await self.record_considered(
            {
                **metadata,
                "decided": decided,
                "sent": False,
                "failure": failure,
                "feedback_id": None,
            }
        )
        return None

    def delivery_receipts(
        self,
        message: TimelineRecord,
        metadata: dict[str, Any],
        remaining: int,
        defer: Callable[[Callable[[], Awaitable[None]]], None],
    ) -> PartReceipt:
        """Hold one global slot until a first success or the final rejection."""
        self._awaiting_receipt = True
        metadata = {**metadata, "message_id": message.id}

        def receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
            nonlocal remaining
            if not remaining:
                return None
            if not accepted:
                remaining -= 1
                if not remaining:
                    self._awaiting_receipt = False
                    defer(
                        lambda: self.record_considered(
                            self._delivery_details(metadata, False, None)
                        )
                    )
                return None
            remaining = 0

            async def confirmed(stamp: DeliveryStamp) -> None:
                self._awaiting_receipt = False
                self._note_recorded(
                    message.model_copy(
                        update={
                            "timestamp": stamp.at,
                            "metadata": {**message.metadata, "inbox_water": stamp.inbox_water},
                        }
                    )
                )
                feedback_id = await self._record_expectation(message)
                await self.record_considered(self._delivery_details(metadata, True, feedback_id))

            return confirmed

        return receipt

    def _delivery_details(
        self, metadata: dict[str, Any], sent: bool, feedback_id: int | None
    ) -> dict[str, Any]:
        return {
            **metadata,
            "decided": "reach_out" if sent else "failed",
            "sent": sent,
            "failure": (("反馈预期没记上" if self.failed else "") if sent else "通道发送失败"),
            "feedback_id": feedback_id,
        }

    def note_user_message(self, now: datetime) -> None:
        """用户开口立即清退避；有等待时按消息时刻判定，边界算窗口外。"""
        if self.state.pending_since is not None and now < self.state.pending_since:
            return
        for message in tuple(self._messages.get(USER_TARGET, {}).values()):
            self._finish(
                message,
                answered=self._within_answer_window(message, now),
                key=USER_TARGET,
            )
        self.state = replace(self.state, unanswered_streak=0)

    async def settle_timeout(self, now: datetime) -> None:
        """Expire each contact once, including groups that nobody browsed this beat."""
        for key, messages in tuple(self._messages.items()):
            for message in tuple(messages.values()):
                if self._within_answer_window(message, now):
                    continue
                reply = None
                if self._contacts is not None and self._contacts.inbox is not None:
                    try:
                        # Refresh owner bindings; the startup snapshot may now be stale.
                        reply = await asyncio.to_thread(
                            replace(self._contacts).inbox_contact, now, key, message, latest=False
                        )
                    except Exception:
                        self.failed = True
                        logger.exception("主动联系的来信读不了，这一拍不结算")
                        continue
                await self._settle(
                    key, message, reply.timestamp if reply else None, reply.id if reply else None
                )

    async def note_user_message_async(
        self, now: datetime, key: str = USER_TARGET, *, original: InboxMessage | None = None
    ) -> None:
        """Check each outstanding window against this original's route and source time."""
        if key != USER_TARGET and key not in self._targets:
            return
        if original is not None:
            arrived = original.received_at or original.timestamp
            if self._clock is not None and max(arrived, now) > self._clock.now():
                return
        messages = self._messages.get(key)
        if not messages:
            if _answer_time(now, self.target_state(key, now).last_sent_at, original) is not None:
                self._update_target(key, unanswered_streak=0)
            return
        for message in tuple(messages.values()):
            if (
                original is not None
                and key != USER_TARGET
                and record_route(message) != original.conversation
            ):
                continue
            answer_at = _answer_time(
                now, message.timestamp, original, message.metadata.get("inbox_water")
            )
            if answer_at is not None:
                await self._settle(key, message, answer_at, original.id if original else None)

    async def _settle(
        self, key: str, message: TimelineRecord, answer_at: datetime | None, inbox_id: int | None
    ) -> None:
        async def finish() -> None:
            async with self._settlement_lock:
                if message.id not in self._messages.get(key, {}):
                    return
                answered = answer_at is not None and self._within_answer_window(message, answer_at)
                await self._finish_async(message, answered=answered, key=key, inbox_id=inbox_id)
                if answer_at is not None:
                    self._update_target(key, unanswered_streak=0)

        await wait_for_cleanup(asyncio.create_task(finish(), name="aureus-initiative-result"))

    def _settle_feedback(
        self, message: TimelineRecord, answered: bool, inbox_id: int | None
    ) -> FeedbackRecord | None:
        if self._feedback is None:
            return None
        expectation = self._feedback.find_by_source(PROACTIVE_CONTACT, message.id)
        if expectation is None or expectation.outcome is not Outcome.UNKNOWN:
            return None
        response = None
        if answered and inbox_id is not None and message.metadata.get("timed_followup"):
            response = ResponseEvidence(message.id, inbox_id)
        return self._feedback.record_outcome(
            expectation.id, Outcome.SUCCESS if answered else Outcome.FAILURE, response=response
        )

    def _record_outcome(
        self, message: TimelineRecord, *, answered: bool, inbox_id: int | None
    ) -> None:
        if self._feedback is None:
            return
        try:
            settled = self._settle_feedback(message, answered, inbox_id)
            if settled is not None and self._feedback_hormones is not None:
                self._feedback_hormones.record(settled)
        except Exception:
            self.failed = True
            logger.exception("主动联系的反馈结果没写进去，不补记")

    def _finish(
        self, message: TimelineRecord, *, answered: bool, key: str, inbox_id: int | None = None
    ) -> None:
        try:
            existing = self._timeline.query(
                TimelineQuery(
                    event_type=EVENT_INITIATIVE_RESULT,
                    metadata={"message_id": message.id},
                    limit=1,
                )
            )
            if not existing:
                self._record_outcome(message, answered=answered, inbox_id=inbox_id)
                self._timeline.append(
                    event_type=EVENT_INITIATIVE_RESULT,
                    content=result_text(answered),
                    actor_type=ActorType.ME,
                    visibility=VisibilityScope.PRIVATE,
                    metadata=_result_metadata(message.id, answered, key, self._focus_memory),
                    after_insert=admit_action(self._focus_memory, "主动联系"),
                )
        except Exception:
            self.failed = True
            logger.exception("主动联系的回应结果没写进去，不补记")
        self._clear_pending(key, message, answered)

    async def _record_outcome_async(
        self, message: TimelineRecord, *, answered: bool, inbox_id: int | None
    ) -> None:
        if self._feedback is None:
            return
        try:
            settled = await asyncio.to_thread(self._settle_feedback, message, answered, inbox_id)
            if settled is not None and self._feedback_hormones is not None:
                await self._feedback_hormones.record_async(settled)
        except Exception:
            self.failed = True
            logger.exception("主动联系的反馈结果没写进去，不补记")

    def _clear_pending(self, key: str, message: TimelineRecord, answered: bool) -> None:
        messages = self._messages[key]
        del messages[message.id]
        if not messages:
            del self._messages[key]
        state = self.target_state(key, message.timestamp)
        self._update_target(
            key,
            pending_since=next(reversed(messages.values())).timestamp if messages else None,
            unanswered_streak=0
            if answered or key.startswith("group:")
            else state.unanswered_streak + 1,
        )

    async def _finish_async(
        self, message: TimelineRecord, *, answered: bool, key: str, inbox_id: int | None
    ) -> None:
        try:
            existing = await self._timeline.async_query(
                TimelineQuery(
                    event_type=EVENT_INITIATIVE_RESULT,
                    metadata={"message_id": message.id},
                    limit=1,
                )
            )
            if not existing:
                await self._record_outcome_async(message, answered=answered, inbox_id=inbox_id)
                await self._timeline.async_append(
                    event_type=EVENT_INITIATIVE_RESULT,
                    content=result_text(answered),
                    actor_type=ActorType.ME,
                    visibility=VisibilityScope.PRIVATE,
                    metadata=_result_metadata(message.id, answered, key, self._focus_memory),
                    after_insert=admit_action(self._focus_memory, "主动联系"),
                )
        except Exception:
            self.failed = True
            logger.exception("主动联系的回应结果没写进去，不补记")
        self._clear_pending(key, message, answered)

    def _within_answer_window(self, message: TimelineRecord, at: datetime) -> bool:
        """D460 uses the first confirmed delivery time and the original response window."""
        hours = message.metadata.get("initiative_answer_window_hours")
        if hours is None:
            # Earlier releases used a fixed six hours for groups and the private setting elsewhere.
            hours = (
                6.0
                if target_key(message.metadata).startswith("group:")
                else self.config.answer_window_hours
            )
        return (at - message.timestamp) / timedelta(hours=1) < hours


def _answer_time(
    now: datetime,
    since: datetime | None,
    original: InboxMessage | None,
    after_id: int | None = None,
) -> datetime | None:
    if since is None:
        return now
    if original is not None:
        arrived = original.received_at or original.timestamp
        if arrived < since or (arrived == since if after_id is None else original.id <= after_id):
            return None
        if original.perception.source_timestamp == int(since.timestamp()):
            return max(now, since)
    return now if now >= since else None


def target_key(metadata: dict[str, Any]) -> str:
    """旧主动记录只有绑定用户目标。"""
    return str(metadata.get("initiative_target", USER_TARGET))


def result_text(answered: bool) -> str:
    """同一结算文案适用于所有主动联系目标。"""
    return "主动联系后有人回应了。" if answered else "主动联系后一直没有回应。"


def _result_metadata(
    message_id: int, answered: bool, key: str, memory: FocusMemory | None
) -> dict[str, Any]:
    metadata: dict[str, Any] = {"message_id": message_id, "answered": answered}
    if key != USER_TARGET:
        metadata["initiative_target"] = key
    receipt = ActionReceipt(
        "initiative",
        "answered" if answered else "expired",
        "主动联系后，在观察期内收到回应。" if answered else "主动联系后，观察期内未收到回应。",
        str(message_id),
    )
    return {**metadata, **receipt.metadata(memory)}
