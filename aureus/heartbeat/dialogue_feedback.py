"""以已送达的行动和真实后续互动结算对话反馈。"""

import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta

from aureus.common import Clock
from aureus.common.sqlite import WriteGateTimeoutError
from aureus.feedback import PRIOR_CONFIDENCE, FeedbackError, FeedbackRecord, FeedbackStore, Outcome
from aureus.feedback.store import DIALOGUE_CATEGORIES, ResponseEvidence
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.reply_records import DeliveryStamp
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

logger = logging.getLogger(__name__)


class DialogueFeedback:
    """反馈持久化到既有账本；重启后按送达锚点继续观察。"""

    def __init__(
        self,
        store: FeedbackStore,
        timeline: TimelineDatabase,
        clock: Clock,
        feedback_hormones: FeedbackHormones | None = None,
        inbox: InboxStore | None = None,
    ) -> None:
        self._store, self._timeline, self._clock = store, timeline, clock
        self._feedback_hormones = feedback_hormones
        self._inbox = inbox

    async def delivered(
        self,
        category: str,
        *,
        channel: str,
        account_id: str | None,
        recipient: str | None,
        conversation_kind: str | None,
        person_account: str,
        visibility: VisibilityScope,
        temporary_group_id: str | None = None,
        stamp: DeliveryStamp | None = None,
        reply_id: int | None = None,
    ) -> None:
        """登记实际对外送达的行动、对方和完整平台路由。"""
        if self._store.dialogue_window_seconds is None or category not in DIALOGUE_CATEGORIES:
            return
        if channel == "qq" and self._inbox is not None:
            if stamp is None:
                stamp = DeliveryStamp(self._clock.now(), self._inbox.committed_message_id())
        else:
            stamp = None
        anchor = await self._timeline.async_append(
            "dialogue_feedback_delivered",
            "对话反馈观察开始",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={
                "route": {
                    "channel": channel,
                    "account_id": account_id,
                    "recipient_id": recipient,
                    "message_type": conversation_kind,
                    "temporary_group_id": temporary_group_id,
                },
                "inbox_water": stamp.inbox_water if stamp else None,
                **({"reply_id": reply_id} if reply_id is not None else {}),
                **({"confirmed_at": stamp.at.isoformat()} if stamp else {}),
                "recipient": person_account,
                "visibility": visibility.value,
            },
        )
        reading = await asyncio.to_thread(self._store.confidence, category)
        expected = reading.value if reading.value is not None else PRIOR_CONFIDENCE
        try:
            await asyncio.to_thread(self._store.record_expectation, category, expected, anchor.id)
        except (FeedbackError, sqlite3.Error, WriteGateTimeoutError):
            logger.exception("对话反馈预期写入失败 category=%s anchor_id=%s", category, anchor.id)

    def _settle(self) -> list[FeedbackRecord]:
        seconds = self._store.dialogue_window_seconds
        if seconds is None:
            return []
        now = self._clock.now()
        settled: list[FeedbackRecord] = []
        for item in self._store.pending_dialogue():
            anchor = self._timeline.get(item.source_id) if item.source_id is not None else None
            if anchor is None:
                continue
            confirmed_at = anchor.metadata.get("confirmed_at")
            delivered = datetime.fromisoformat(confirmed_at) if confirmed_at else anchor.timestamp
            until = delivered + timedelta(seconds=seconds)
            route = anchor.metadata["route"]
            response = None
            if route["channel"] == "qq" and self._inbox is not None:
                inbox_id = self._inbox.dialogue_response_id(
                    ConversationKey(
                        route["channel"],
                        route["account_id"],
                        route["message_type"],
                        route["recipient_id"],
                        route.get("temporary_group_id"),
                    ),
                    anchor.metadata["recipient"],
                    VisibilityScope(anchor.metadata["visibility"]),
                    after_id=anchor.metadata.get("inbox_water"),
                    delivered=delivered,
                    until=min(until, now),
                )
                found = inbox_id is not None
                reply_id = anchor.metadata.get("reply_id")
                if inbox_id is not None and reply_id is not None:
                    response = ResponseEvidence(reply_id, inbox_id)
            else:
                found = self._has_local_response(anchor, until, now)
            if found or now >= until:
                outcome = Outcome.SUCCESS if found else Outcome.FAILURE
                try:
                    settled.append(self._store.record_outcome(item.id, outcome, response=response))
                except (FeedbackError, sqlite3.Error, WriteGateTimeoutError):
                    # D67: only committed outcomes reach the hormone consumer.
                    logger.exception(
                        "对话反馈结果写入失败 category=%s feedback_id=%s", item.category, item.id
                    )
        return settled

    def _has_local_response(self, anchor: TimelineRecord, until: datetime, now: datetime) -> bool:
        since = anchor.id
        while True:
            records = self._timeline.query(
                TimelineQuery(
                    event_type=EVENT_MESSAGE,
                    since_id=since,
                    visibility=VisibilityScope(anchor.metadata["visibility"]),
                    metadata={
                        key: value
                        for key, value in anchor.metadata["route"].items()
                        if value is not None
                    },
                )
            )
            if not records:
                return False
            found = any(
                record.actor_type in (ActorType.USER, ActorType.PERSON)
                and record.actor_id == anchor.metadata["recipient"]
                and record.metadata.get("trust")
                in (
                    TrustLevel.VERIFIED_USER.value,
                    TrustLevel.VERIFIED_CONTACT.value,
                )
                and anchor.timestamp <= record.timestamp <= min(until, now)
                for record in records
            )
            if found or records[-1].timestamp > until:
                return found
            since = records[-1].id

    async def settle(self) -> None:
        """在后台观察线程结算，避免同步扫描阻塞心跳。"""
        if self._store.dialogue_window_seconds is not None:
            records = await asyncio.to_thread(self._settle)
            if self._feedback_hormones is not None:
                for feedback in records:
                    await self._feedback_hormones.record_async(feedback)
