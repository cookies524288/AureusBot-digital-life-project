"""判断结果采用、关系反馈和情绪线索（D312）。"""

from __future__ import annotations

import asyncio
import contextlib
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
    _JudgeAttempt,
    _PendingJudgment,
    _RoundTrace,
)
from aureus.heartbeat.events import (
    EVENT_HORMONE_TRIGGERED,
    EVENT_JUDGMENT,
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
    """收下后台判断的所有权，跑完时叫醒心跳来收取（D110）。"""
    self._pending_judgments.append(pending)
    pending.task.add_done_callback(self._on_thought_done)


async def _collect_finished_judgments(self: Heartbeat) -> None:
    """收取跑完的判断；来源权限失效或轮次作废的迟到建议只丢弃，不写状态（D110）。"""
    if not self._pending_judgments:
        return
    remaining: list[_PendingJudgment] = []
    for pending in self._pending_judgments:
        if pending.invalidated or not self._judgment_source_allowed(pending):
            pending.invalidated = True
            if pending.task.done():
                self._discard_judgment_result(pending)
            else:
                pending.task.cancel()
                remaining.append(pending)
            continue
        if not pending.task.done():
            remaining.append(pending)
            continue
        try:
            attempt = pending.task.result()
        except asyncio.CancelledError:
            continue
        except Exception:
            logger.exception("判断任务出错，丢弃这次结果")
            continue
        if attempt is not None:
            await self._adopt_judgment(pending, attempt)
    self._pending_judgments = remaining


async def _adopt_judgment(
    self: Heartbeat, pending: _PendingJudgment, attempt: _JudgeAttempt
) -> None:
    """在心跳这一拍采纳判断：按采纳时的时钟算触发，再走既有接口写状态（D110）。"""
    triggers = (
        await self._conversation.judgment_triggers(
            attempt.judgment, pending.messages, pending.person_id
        )
        if attempt.judgment is not None
        else ()
    )
    if pending.invalidated or not self._judgment_source_allowed(pending):
        return
    record = await self._record_adopted_judgment(pending, attempt)
    if pending.invalidated or not self._judgment_source_allowed(pending):
        return
    await self._record_triggers(triggers)
    await self._record_affinity(pending.person_id, attempt.judgment, record)
    if (
        self._social_ledger is not None
        and pending.person_id is not None
        and attempt.judgment is not None
    ):
        minimum = self._hormones.config.min_confidence if self._hormones else 0.3
        observations = tuple(
            item.kind for item in attempt.judgment.toward_me if item.confidence >= minimum
        )
        await self._social_ledger.note_judge(
            pending.person_id,
            positive=bool(observations)
            and all(kind is TowardMeKind.PRAISE for kind in observations),
        )


async def _record_adopted_judgment(
    self: Heartbeat, pending: _PendingJudgment, attempt: _JudgeAttempt
) -> TimelineRecord:
    """判断记录沿用原轮次的 round_id 和来源，允许晚于回复出现（D68、D110）。"""
    metadata: dict[str, Any] = dict(reply_sources(pending.messages))
    if pending.round_trace is not None:
        metadata["round_id"] = pending.round_trace.id
    if attempt.judgment is not None:
        content = "判断了刚收到的消息里的情绪。"
        metadata["judgment"] = attempt.judgment.to_metadata()
    else:
        content = f"没判断出刚收到的消息里的情绪：{attempt.failure}"
        metadata["failure"] = attempt.failure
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


def _discard_judgment_result(pending: _PendingJudgment) -> None:
    """丢掉不要的结果，取走任务的异常，免得事件循环报“异常没有被接住”。"""
    if pending.task.cancelled():
        return
    with contextlib.suppress(Exception):
        pending.task.result()


def _invalidate_judgments(
    self: Heartbeat,
    *,
    round_trace: _RoundTrace | None = None,
    residence: InboxResidence | None = None,
) -> None:
    """轮次作废或来源撤权时，取消对应的判断并丢弃结果（D110）。"""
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
        if not pending.task.done():
            pending.task.cancel()


def _invalidate_all_judgments(self: Heartbeat) -> None:
    """急停等全局原因：所有还挂着的判断都不再采纳。"""
    for pending in self._pending_judgments:
        pending.invalidated = True
        if not pending.task.done():
            pending.task.cancel()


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
    await asyncio.to_thread(self._affinity.record_judgment, person_id, events, source.id)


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
    self: Heartbeat, person_id: int | None, *, viewer_is_user: bool, strict: bool = False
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
    return self._prepare_mood(person_id, viewer_is_user=viewer_is_user, outcomes=outcomes)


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
        )
        for record in records
        if record.outcome_at is not None
    ]


def _prepare_mood(
    self: Heartbeat, person_id: int | None, *, viewer_is_user: bool, outcomes: list[FeedbackOutcome]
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
        person_id=person_id,
        viewer_is_user=viewer_is_user,
    )
