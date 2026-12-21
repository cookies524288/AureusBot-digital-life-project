"""把刚结算的反馈转成带来源的持久激素触发（D338）。"""

import asyncio
from collections.abc import Sequence

from aureus.common import Clock
from aureus.feedback import FeedbackRecord, Outcome
from aureus.heartbeat.events import EVENT_HORMONE_TRIGGERED
from aureus.hormones import Hormones, HormoneTrigger, kind_enabled, make_triggers_from_feedback
from aureus.mood import Mood
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope


class FeedbackHormones:
    """结算只在成功写入账本后提交到心跳线程。"""

    def __init__(
        self,
        hormones: Hormones | None,
        mood: Mood | None,
        timeline: TimelineDatabase,
        clock: Clock,
    ) -> None:
        self._hormones, self._mood, self._timeline, self._clock = hormones, mood, timeline, clock

    def _triggers(self, feedback: FeedbackRecord) -> list[HormoneTrigger]:
        hormones = self._hormones
        if hormones is None or feedback.outcome_at is None or feedback.outcome is Outcome.UNKNOWN:
            return []
        if feedback.source_id is None or feedback.duplicate_of is not None:
            return []
        return [
            trigger
            for trigger in make_triggers_from_feedback(
                expected=feedback.expected,
                feedback_id=feedback.id,
                succeeded=feedback.outcome is Outcome.SUCCESS,
                source_record_id=feedback.source_id,
                source_visibility=VisibilityScope.PRIVATE,
                now=feedback.outcome_at,
                config=hormones.config,
            )
            if kind_enabled(trigger.kind, hormones.config)
        ]

    def _append(self, feedback: FeedbackRecord, triggers: Sequence[HormoneTrigger]) -> None:
        for trigger in triggers:
            self._timeline.append(
                event_type=EVENT_HORMONE_TRIGGERED,
                content=f"{trigger.kind.value} 上涨 {trigger.rise:.2f}：{trigger.reason}",
                actor_type=ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata={
                    **trigger.to_metadata(),
                    "feedback_category": feedback.category,
                },
            )

    def _adopt(self, triggers: Sequence[HormoneTrigger]) -> None:
        if not triggers or self._hormones is None:
            return
        now = self._clock.now()
        self._hormones.add(triggers, now)
        if self._mood is not None:
            self._mood.add_triggers(triggers, now)

    def record(self, feedback: FeedbackRecord) -> None:
        """从启动恢复路径尚在心跳线程时登记触发。"""
        triggers = self._triggers(feedback)
        self._append(feedback, triggers)
        self._adopt(triggers)

    async def record_async(self, feedback: FeedbackRecord) -> None:
        """在线程内留痕，回到心跳线程才更新激素和心情。"""
        triggers = self._triggers(feedback)
        if triggers:
            await asyncio.to_thread(self._append, feedback, triggers)
            self._adopt(triggers)
