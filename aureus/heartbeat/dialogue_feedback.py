"""以已送达的行动和真实后续互动结算对话反馈。"""

import asyncio
from datetime import timedelta

from aureus.common import Clock
from aureus.feedback import PRIOR_CONFIDENCE, FeedbackRecord, FeedbackStore, Outcome
from aureus.feedback.store import DIALOGUE_CATEGORIES
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.perception import TrustLevel
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope


class DialogueFeedback:
    """反馈持久化到既有账本；重启后按时间线继续观察。"""

    def __init__(
        self,
        store: FeedbackStore,
        timeline: TimelineDatabase,
        clock: Clock,
        feedback_hormones: FeedbackHormones | None = None,
    ) -> None:
        self._store, self._timeline, self._clock = store, timeline, clock
        self._feedback_hormones = feedback_hormones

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
    ) -> None:
        """登记实际对外送达的行动、对方和完整平台路由。"""
        if self._store.dialogue_window_seconds is None or category not in DIALOGUE_CATEGORIES:
            return
        reading = await asyncio.to_thread(self._store.confidence, category)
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
                },
                "recipient": person_account,
                "visibility": visibility.value,
            },
        )
        expected = reading.value if reading.value is not None else PRIOR_CONFIDENCE
        await asyncio.to_thread(self._store.record_expectation, category, expected, anchor.id)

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
            until = anchor.timestamp + timedelta(seconds=seconds)
            since = anchor.id
            found = False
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
                    break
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
                    break
                since = records[-1].id
            if found or now >= until:
                outcome = Outcome.SUCCESS if found else Outcome.FAILURE
                settled.append(self._store.record_outcome(item.id, outcome))
        return settled

    async def settle(self) -> None:
        """在后台观察线程结算，避免同步扫描阻塞心跳。"""
        if self._store.dialogue_window_seconds is not None:
            records = await asyncio.to_thread(self._settle)
            if self._feedback_hormones is not None:
                for feedback in records:
                    await self._feedback_hormones.record_async(feedback)
