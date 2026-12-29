"""判断结果采用、关系反馈和情绪线索（D312）。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from aureus.common import (
    PeopleConfig,
)
from aureus.feedback import Outcome
from aureus.heartbeat.conversation import (
    _PendingJudgment,
    _RoundTrace,
)
from aureus.heartbeat.events import (
    EVENT_HORMONE_TRIGGERED,
    EVENT_JUDGMENT,
    EVENT_MOOD_CAUTION_CHANGED,
)
from aureus.heartbeat.inbox_attention import (
    InboxResidence,
)
from aureus.heartbeat.judging import Judgment, TowardMeKind
from aureus.heartbeat.reply_sources import reply_sources
from aureus.hormones import (
    HormoneTrigger,
)
from aureus.mood import FeedbackOutcome, MoodReading
from aureus.people import (
    AffinityEvent,
    AffinityReason,
    describe_affinity,
)
from aureus.timeline import (
    ActorType,
    TimelineRecord,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)

_DEFAULT_STRANGER_AFFINITY = PeopleConfig().stranger_affinity


_AFFINITY_REASONS = {
    TowardMeKind.PRAISE: AffinityReason.PRAISE,
    TowardMeKind.OFFENSE: AffinityReason.OFFENSE,
    TowardMeKind.REJECTION: AffinityReason.REJECTION,
}


def _register_judgment(self: Heartbeat, pending: _PendingJudgment) -> None:
    """Queue the Planner suggestion for Heartbeat, including on a silent decision."""
    self._pending_judgments.append(pending)
    self._wake.set()


async def _collect_finished_judgments(self: Heartbeat) -> None:
    """Keep each report invalidatable until adoption, and never replay a partial write."""
    while self._pending_judgments:
        pending = self._pending_judgments[0]
        try:
            if not pending.invalidated and _judgment_source_allowed(self, pending):
                await self._adopt_judgment(pending)
        finally:
            self._pending_judgments.pop(0)


async def _adopt_judgment(self: Heartbeat, pending: _PendingJudgment) -> None:
    """Use the adoption clock and current source permissions for all effects."""
    trace = pending.round_trace
    pending_empathy: list[HormoneTrigger] | None = None
    if trace is not None and self._thought is not None and self._thought.round_trace is trace:
        pending_empathy = []
    triggers = (
        await self._conversation.judgment_triggers(
            pending.judgment, pending.messages, pending.person_id, pending_empathy=pending_empathy
        )
        if pending.judgment is not None
        else ()
    )
    if pending.invalidated or not _judgment_source_allowed(self, pending):
        return
    record = await _record_adopted_judgment(self, pending)
    if pending.invalidated or not _judgment_source_allowed(self, pending):
        return
    await self._record_triggers(triggers)
    if trace is not None and pending_empathy:
        trace.pending_empathy = tuple(pending_empathy)
    await self._record_affinity(pending.person_id, pending.judgment, record)
    if (
        self._social_ledger is not None
        and pending.person_id is not None
        and pending.judgment is not None
    ):
        minimum = self._hormones.config.min_confidence if self._hormones else 0.3
        observations = tuple(
            item.kind for item in pending.judgment.toward_me if item.confidence >= minimum
        )
        await self._social_ledger.note_judge(
            pending.person_id,
            positive=bool(observations)
            and all(kind is TowardMeKind.PRAISE for kind in observations),
        )


async def _record_adopted_judgment(self: Heartbeat, pending: _PendingJudgment) -> TimelineRecord:
    """判断记录沿用原轮次的 round_id 和来源，允许晚于回复出现（D68、D110）。"""
    metadata: dict[str, Any] = dict(reply_sources(pending.messages))
    if pending.round_trace is not None:
        metadata["round_id"] = pending.round_trace.id
    if pending.judgment is not None:
        content = "判断了刚收到的消息里的情绪。"
        metadata["judgment"] = pending.judgment.to_metadata()
    else:
        metadata["failure"] = "规划建议缺少有效的情绪判断"
        content = f"没判断出刚收到的消息里的情绪：{metadata['failure']}"
    return await self._timeline.async_append(
        event_type=EVENT_JUDGMENT,
        content=content,
        actor_type=ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata=metadata,
    )


def _judgment_source_allowed(self: Heartbeat, pending: _PendingJudgment) -> bool:
    """原消息所在的收件会话是否仍有阅读权限；没有就不采纳迟到的判断。"""
    inbox = self._platform_inbox
    if not self._conversation.history_current(pending.round_trace):
        return False
    if pending.residence is not None:
        return inbox is not None and inbox.permits(pending.residence)
    if pending.source_key is not None and inbox is not None:
        return inbox.allows(pending.source_key)
    return True


def _invalidate_judgments(
    self: Heartbeat,
    *,
    round_trace: _RoundTrace | None = None,
    residence: InboxResidence | None = None,
) -> None:
    """Discard the pending report if the source or round becomes invalid."""
    if round_trace is None and residence is None:
        return
    for pending in self._pending_judgments:
        if pending.invalidated:
            continue
        if round_trace is not None and pending.round_trace is not round_trace:
            continue
        if residence is not None and pending.residence is not residence:
            continue
        pending.invalidated = True


def _invalidate_all_judgments(self: Heartbeat) -> None:
    """急停等全局原因：所有还挂着的判断都不再采纳。"""
    for pending in self._pending_judgments:
        pending.invalidated = True


async def _record_affinity(
    self: Heartbeat, person_id: int | None, judgment: Judgment | None, source: TimelineRecord
) -> None:
    """按读懂了的判断记好感变化（D71 第 1、2 条）。判断失败、认不出是谁时不变。"""
    if self._affinity is None or judgment is None or person_id is None:
        return
    events = [
        AffinityEvent(_AFFINITY_REASONS[item.kind], item.intensity, item.confidence)
        for item in judgment.toward_me
    ]
    changes = await asyncio.to_thread(self._affinity.record_judgment, person_id, events, source.id)
    if changes and self._social_ledger is not None:
        before, after = changes[0].value - changes[0].delta, changes[-1].value
        thresholds = (
            self._initiative.config.friend_min_affinity,
            self._social_ledger.config.reconciliation_affinity_below,
        )
        if any(before < threshold <= after for threshold in thresholds):
            self._navigation.motives.invalidate()


def _affinity_for_context(self: Heartbeat, person_id: int | None, *, is_user: bool) -> str:
    """对眼前这个人的好感，放进系统上下文；没有好感账或认不出是谁时不放。"""
    if self._affinity is None or person_id is None:
        return ""
    return describe_affinity(self._affinity.current(person_id), is_user=is_user)


async def _record_triggers(self: Heartbeat, triggers: Sequence[HormoneTrigger]) -> None:
    """普通触发写入基线；共情只留痕，由工作记忆焦点决定是否叠加。"""
    if self._hormones is None or not triggers:
        return
    baseline = [trigger for trigger in triggers if not trigger.is_empathy]
    for trigger in baseline:
        await self._timeline.async_append(
            event_type=EVENT_HORMONE_TRIGGERED,
            content=f"{trigger.kind.value} 上涨 {trigger.rise:.2f}：{trigger.reason}",
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata=trigger.to_metadata(),
        )
    if baseline:
        self._hormones.add(baseline, self._clock.now())
        if self._mood is not None:
            self._mood.add_triggers(baseline, self._clock.now())
    await self._empathy_focus.record(trigger for trigger in triggers if trigger.is_empathy)


async def _async_read_mood(
    self: Heartbeat, person_id: int | None, *, viewer_is_user: bool, strict: bool = False
) -> MoodReading | None:
    read = await self._async_prepare_mood(person_id, viewer_is_user=viewer_is_user, strict=strict)
    return read(self._clock.now(), await self._empathy_focus.active()) if read else None


async def _async_prepare_mood(
    self: Heartbeat,
    person_id: int | None,
    *,
    viewer_is_user: bool,
    strict: bool = False,
    update_caution: bool = True,
) -> Callable[[datetime, Sequence[HormoneTrigger]], MoodReading] | None:
    mood = self._mood
    if mood is None:
        return None
    outcomes = (
        await self._timeline.async_read(
            self._mood_outcomes, self._clock.now() - mood.lookback(), strict=strict
        )
        if self._feedback is not None
        else []
    )
    was_cautious = mood.cautious
    render = self._prepare_mood(
        person_id, viewer_is_user=viewer_is_user, outcomes=outcomes, update_caution=update_caution
    )
    # Only the baseline is durable. The renderer adds temporary empathy later.
    if mood.cautious != was_cautious:
        await self._timeline.async_append(
            event_type=EVENT_MOOD_CAUTION_CHANGED,
            content="进入谨慎状态。" if mood.cautious else "解除谨慎状态。",
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"cautious": mood.cautious},
        )
    return render


def _mood_outcomes(
    self: Heartbeat, since: datetime, *, strict: bool = False
) -> list[FeedbackOutcome]:
    if self._feedback is None:
        return []
    try:
        records = self._feedback.outcomes_since(since)
    except sqlite3.Error:
        if strict:
            raise
        logger.exception("心情：反馈表读不了，这次不算反馈结果")
        return []
    return [
        FeedbackOutcome(
            at=record.outcome_at,
            succeeded=record.outcome is Outcome.SUCCESS,
            category=record.category,
            feedback_id=record.id,
        )
        for record in records
        if record.outcome_at is not None and record.duplicate_of is None
    ]


def _prepare_mood(
    self: Heartbeat,
    person_id: int | None,
    *,
    viewer_is_user: bool,
    outcomes: list[FeedbackOutcome],
    update_caution: bool,
) -> Callable[[datetime, Sequence[HormoneTrigger]], MoodReading] | None:
    mood = self._mood
    if mood is None:
        return None
    reading = self._reading
    stress = reading.stress.level if reading is not None and reading.stress.enabled else 0.0
    return mood.prepare_reading(
        self._clock.now(),
        outcomes,
        stress_level=stress,
        update_caution=update_caution,
        person_id=person_id,
        viewer_is_user=viewer_is_user,
    )
