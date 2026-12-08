"""将空闲、夜间和主动联系的工作调度到思考槽（D312）。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from aureus.agenda.open_loops import OpenLoop
from aureus.body import BodyReading, EnergyTier
from aureus.heartbeat import events
from aureus.heartbeat import persona_growth_runner as growth
from aureus.heartbeat.conversation import (
    _ReplyJob,
    _Thought,
    _ThoughtOutcome,
)
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.perception import (
    Perception,
)
from aureus.heartbeat.proactive_candidates import ProactiveCandidate, platform_candidates
from aureus.heartbeat.social_observer import social_scope
from aureus.mood import MoodReading
from aureus.organs import (
    CallPurpose,
)
from aureus.safety import (
    ACTION_CALL_ORGAN,
)
from aureus.timeline import TimelineQuery, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


async def _maybe_start_initiative(self: Heartbeat, *, forced_reasons: tuple[str, ...] = ()) -> bool:
    """只在这里读取主动需要的材料；失败就跳过这一拍（D78）。"""
    now = self._clock.now()
    tracker = self._initiative
    await tracker.settle_timeout(now)
    if not tracker.can_consider or not tracker.global_ready(now) or _initiative_busy(self):
        return False
    try:
        if not await _initiative_residence_ready(self, now):
            return False
        candidates = await _collect_candidates(self, now)
        if not candidates:
            return False
        reflection = (
            await _reflection_to_share(self, now)
            if any(candidate.target_kind == "user" for candidate in candidates)
            else None
        )

        async def read_mood(person_id: int | None, viewer_is_user: bool) -> MoodReading | None:
            return await self._async_read_mood(
                person_id, viewer_is_user=viewer_is_user, strict=True
            )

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
            candidates,
            read_body=self._read_initiative_body,
            read_mood=read_mood,
            effective_tier=lambda: self._current_strategy().effective_tier,
            halted=lambda: self._halt_status.halted,
            busy=lambda: _initiative_busy(self),
            finding_to_share=self._exploration.finding_to_share,
            reflection=reflection,
            build_conversation=build_conversation,
            forced_reasons=forced_reasons,
        )
        if job is None or _initiative_busy(self):
            return False
        if self._platform_inbox is not None and self._platform_inbox.residence is not None:
            self._platform_inbox.interrupt()
        tracker.start(now)
        task = asyncio.create_task(self._proactive.run(job), name="aureus-initiative")
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), job.conversation.strategy, initiative=job)
        return True
    except Exception:
        logger.exception("主动联系的材料读不了，这一拍不主动")
        return False


def _initiative_busy(self: Heartbeat) -> bool:
    return bool(
        self._stop_requested
        or self._maintenance_paused
        or self._halt_status.halted
        or self._thought
        or self._unanswered
        or self._pending
    )


async def _initiative_residence_ready(self: Heartbeat, now: datetime) -> bool:
    inbox = self._platform_inbox
    if inbox is None or inbox.active_conversation is None:
        return True
    if self._residence_waiting_for_delivery():
        return False
    recent = await asyncio.to_thread(inbox.store.last_incoming, inbox.active_conversation)
    return recent is not None and now - recent.timestamp >= timedelta(
        seconds=self._config.inbox_residence_seconds / 2
    )


def initiative_route_allowed(self: Heartbeat, key: ConversationKey) -> bool:
    """当前渠道、平台账号范围和会话设置须同时允许发言。"""
    return (
        key.platform in self._sinks
        and self._session_enabled(key)
        and (key.kind == "local" or self._platform_route_allowed(key))
    )


async def _collect_candidates(self: Heartbeat, now: datetime) -> list[ProactiveCandidate]:
    candidates: list[ProactiveCandidate] = []
    user = self._last_user_contact
    if (
        user is not None
        and initiative_route_allowed(self, social_scope(user))
        and (
            user.route is None
            or (user.route.kind == "private" and user.route.temporary_group_id is None)
        )
    ):
        person = self._people.find(user.channel, user.sender_id) if self._people else None
        candidates.append(
            ProactiveCandidate(
                "user",
                user,
                person.id if person else None,
                self._identity.user.name,
            )
        )
    inbox = self._platform_inbox
    config = self._initiative.config
    if inbox is not None and (config.allow_friends or config.allow_groups):

        conversations = await asyncio.to_thread(inbox.store.list_conversations)
        candidates.extend(
            await asyncio.to_thread(
                platform_candidates,
                now,
                config,
                conversations,
                lambda key: initiative_route_allowed(self, key),
                self._people,
                inbox.store.last_incoming,
            )
        )
    return [
        candidate
        for candidate in candidates
        if not self._reply_outbox.has_pending(candidate.destination)
    ]


async def _reflection_to_share(self: Heartbeat, now: datetime) -> TimelineRecord | None:
    if not self._initiative.config.share_reflection_independently:
        return None
    local_day = now.astimezone(self._timezone).date()
    reflections = await self._timeline.async_query(
        TimelineQuery(
            event_type=events.EVENT_NIGHTLY_REFLECTION,
            latest=True,
            limit=1,
        )
    )
    if not reflections:
        return None
    reflection = reflections[0]
    # 跨午夜的沉淀使用夜段开始日，也允许凌晨生成并在同日白天分享。
    if reflection.metadata.get("day") not in {
        local_day.isoformat(),
        (local_day - timedelta(days=1)).isoformat(),
    }:
        return None
    shared = await self._timeline.async_query(
        TimelineQuery(
            event_type=events.EVENT_PROACTIVE_SHARED,
            metadata={"reflection_id": reflection.id},
            limit=1,
        )
    )
    return None if shared else reflection


def _read_initiative_body(self: Heartbeat) -> BodyReading | None:
    reading = self._reading
    if reading is None or self._body is None or not reading.circadian.enabled:
        return reading
    # 低活力时提高闲聊门槛，日程和新发现仍可单独触发主动评估。
    social = reading.social_need
    threshold = 1 - (1 - self._body.config.social_need_high_at) * reading.circadian.vitality
    return replace(
        reading, social_need=replace(social, high=social.high and social.level >= threshold)
    )


async def _maybe_start_exploration(
    self: Heartbeat, *, open_loop: OpenLoop | None = None, topic: str | None = None,
) -> None:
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
        open_loop=open_loop,
        topic=topic,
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
        collect_open_loop=self._open_loop_runtime.enabled,
    )
    if work is not None:
        task = asyncio.create_task(work, name=REFLECTION_TASK)
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), strategy)


async def _qzone_ready(self: Heartbeat) -> bool:
    platform = self._conversation.qzone
    return (
        platform is not None
        and not self._config.roleplay_mode
        and not _initiative_busy(self)
        and self._config.plan_organ in self._available_organs
        and self._current_strategy().effective_tier not in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
        and await platform.ready_for_planner()
    )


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
        or not await _qzone_ready(self)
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
        if self._config.focus_working_memory_enabled:
            await self._focus_memory.record_activity(
                "state", "我的人设更新了", scope_label=None, now=self._clock.now()
            )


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
