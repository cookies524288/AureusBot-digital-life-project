"""将空闲、夜间和主动联系的工作调度到思考槽（D312）。"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from aureus.body import BodyReading, EnergyTier
from aureus.heartbeat import persona_growth_runner as growth
from aureus.heartbeat.conversation import (
    _ReplyJob,
    _Thought,
    _ThoughtOutcome,
)
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.perception import (
    Perception,
)
from aureus.heartbeat.social_observer import social_scope
from aureus.mood import MoodReading
from aureus.organs import (
    CallPurpose,
)
from aureus.safety import (
    ACTION_CALL_ORGAN,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


async def _maybe_start_initiative(self: Heartbeat) -> None:
    """只在这里读取主动需要的材料；失败就跳过这一拍（D78）。"""
    now = self._clock.now()
    tracker = self._initiative
    await tracker.settle_timeout(now)
    if not tracker.can_consider or self._stop_requested:
        return
    if self._platform_inbox is not None and self._platform_inbox.active_conversation is not None:
        return
    if self._last_conversation_at is None and not self._restore_last_conversation():
        return
    try:
        target = self._last_user_contact
        if target is not None and not self._session_enabled(social_scope(target)):
            return

        async def read_mood(person_id: int | None) -> MoodReading | None:
            return await self._async_read_mood(person_id, viewer_is_user=True, strict=True)

        async def build_conversation(
            destination: Perception,
            person_id: int | None,
            viewer_is_user: bool,
            note: str,
            mood_state: str,
            agenda_state: str,
        ) -> _ReplyJob:
            return await self._conversation_job(
                destination,
                (),
                person_id,
                viewer_is_user=viewer_is_user,
                initiative_note=note,
                mood_state=mood_state,
                agenda_state=agenda_state,
            )

        job = await self._proactive.prepare(
            now,
            target,
            read_body=self._read_initiative_body,
            read_mood=read_mood,
            effective_tier=lambda: self._current_strategy().effective_tier,
            halted=lambda: self._halt_status.halted,
            busy=lambda: (
                self._thought is not None
                or bool(self._unanswered)
                or bool(self._pending)
                or (target is not None and self._reply_outbox.has_pending(target))
            ),
            finding_to_share=self._exploration.finding_to_share,
            user_name=lambda: self._identity.user.name,
            build_conversation=build_conversation,
        )
        if job is None:
            return
        if self._stop_requested or self._maintenance_paused or self._pending:
            return
        tracker.start(now)
        task = asyncio.create_task(self._proactive.run(job), name="aureus-initiative")
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), job.conversation.strategy, initiative=job)
    except Exception:
        logger.exception("主动联系的材料读不了，这一拍不主动")


def _read_initiative_body(self: Heartbeat) -> BodyReading | None:
    if self._body is not None:
        self._reading = self._body.read(last_conversation_at=self._last_conversation_at)
    return self._reading


async def _maybe_start_exploration(self: Heartbeat) -> None:
    """用户来信和主动联系之后才考虑探索，与它们共用一个任务槽（D79）。"""
    tracker, reading = self._exploration, self._reading
    if not tracker.config.enabled:
        return
    mood = await self._async_read_mood(None, viewer_is_user=True)
    prepared = self._idle.prepare_exploration(
        tracker,
        tier=self._current_strategy().effective_tier,
        night=reading.sleep.night if reading is not None else False,
        halted=self._halt_status.halted,
        busy=self._stop_requested
        or self._thought is not None
        or bool(self._unanswered)
        or bool(self._pending),
        cautious=mood.cautious if mood is not None else False,
    )
    if prepared is None:
        return
    started, work = prepared
    task = asyncio.create_task(work, name="aureus-exploration")
    task.add_done_callback(self._on_thought_done)
    self._thought = _Thought(task, (), self._current_strategy(), exploration=started)


def _maybe_start_nightly_reflection(self: Heartbeat) -> None:
    strategy = self._current_strategy()
    work = self._nightly.prepare_reflection(
        busy=bool(self._thought or self._unanswered or self._pending),
        strategy=strategy,
        halted=self._halt_status.halted,
        stopped=self._stop_requested,
        organs=self._available_organs,
    )
    if work is not None:
        task = asyncio.create_task(work, name=REFLECTION_TASK)
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), strategy)


async def _maybe_visit_qzone(self: Heartbeat) -> None:
    platform = self._conversation.qzone
    strategy = self._current_strategy()
    arrivals = self._bound_arrivals

    def allowed() -> bool:
        return (
            self.allows_emoji_delivery()
            and self._bound_arrivals == arrivals
            and not (self._unanswered or self._pending)
            and self._current_strategy().effective_tier
            not in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
        )

    if (
        platform is None
        or self._config.roleplay_mode
        or self._thought is not None
        or self._config.plan_organ not in self._available_organs
        or not allowed()
        or not await platform.ready_for_planner()
        or not allowed()
    ):
        return

    def write_allowed() -> bool:
        if not allowed() or not self._permissions.check(ACTION_CALL_ORGAN).allowed:
            return False
        if self._body is None:
            return True
        return (
            self._body.read_energy().tier not in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
            and self._body.refusal_reason(CallPurpose.OPTIONAL) is None
        )

    run_qzone = self._idle.prepare_qzone(
        platform,
        plan_organ=self._config.plan_organ,
        preference=strategy.model_preference,
        with_monologue=self._config.inner_monologue_enabled,
        record_monologue=self._conversation.record_platform_monologue,
        allowed=allowed,
        write_allowed=write_allowed,
    )

    async def run() -> _ThoughtOutcome:
        await run_qzone()
        return _ThoughtOutcome()

    task = asyncio.create_task(run(), name="aureus-qzone-visit")
    task.add_done_callback(self._on_thought_done)
    self._thought = _Thought(task, (), strategy)


def _maybe_start_diary(self: Heartbeat) -> None:
    """其他任务之后才写日记，始终共用唯一任务槽（D80）。"""
    work = self._nightly.prepare_diary(
        self._identity,
        tier=self._current_strategy().effective_tier,
        halted=self._halt_status.halted,
        busy=bool(self._stop_requested or self._thought or self._unanswered or self._pending),
    )
    if work is not None:
        task = asyncio.create_task(work, name="aureus-diary")
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), self._current_strategy())


async def _finish_persona_review(self: Heartbeat, outcome: growth.PersonaReviewOutcome) -> None:
    identity = await self._nightly.finish_persona_review(outcome, self._identity)
    if identity is not None:
        self._identity = identity


async def _maybe_start_persona_review(self: Heartbeat) -> None:
    job = await self._nightly.prepare_persona_review(
        self._identity,
        tier=self._current_strategy().effective_tier,
        halted=self._halt_status.halted,
        busy=bool(self._stop_requested or self._thought or self._unanswered or self._pending),
    )
    if job is not None and not (self._stop_requested or self._maintenance_paused):
        task = asyncio.create_task(self._nightly.review(job), name="aureus-persona-review")
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), self._current_strategy())
