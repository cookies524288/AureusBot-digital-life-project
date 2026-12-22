"""独白、判断、激素与回复用词记账。"""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from aureus.attention.focus_memory import FocusMemory, focus_record_key
from aureus.common import (
    Clock,
    EmpathyConfig,
    HeartbeatConfig,
)
from aureus.heartbeat.conversation_deps import ConversationCapabilities
from aureus.heartbeat.conversation_identity import _person_id_of
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
)
from aureus.heartbeat.judging import SENDER_SUBJECT, Judgment
from aureus.heartbeat.monologue import GlobalMonologueBuffer, InnerMonologueEntry, MonologueAction
from aureus.heartbeat.planning import (
    Plan,
    ReplyLength,
)
from aureus.hormones import (
    Hormones,
    HormoneTrigger,
    kind_enabled,
    make_triggers_from_empathy,
    make_triggers_from_judgment,
)
from aureus.memory import (
    LanguageKind,
)
from aureus.people import AffinityBook
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineRecord,
    VisibilityScope,
)


class ConversationFeedback:
    """独白、判断、激素与回复用词记账。"""

    def __init__(
        self,
        *,
        affinity: AffinityBook | None,
        stranger_affinity: float,
        clock: Clock,
        config: HeartbeatConfig,
        empathy: EmpathyConfig | None,
        empathy_focus: EmpathyFocus,
        hormones: Hormones | None,
        timeline: TimelineDatabase,
        capabilities: ConversationCapabilities,
        focus_memory: FocusMemory | None = None,
    ) -> None:
        self._affinity = affinity
        self._stranger_affinity = stranger_affinity
        self._clock = clock
        self._config = config
        self._empathy = empathy
        self._empathy_focus = empathy_focus
        self._hormones = hormones
        self._timeline = timeline
        self._capabilities = capabilities
        self._focus_memory = focus_memory
        self._monologue = GlobalMonologueBuffer()

    def restore_monologue(self, now: datetime) -> None:
        """醒来时恢复全局最近的角色自白。"""
        if self._config.inner_monologue_enabled:
            self._monologue.restore(
                self._timeline, now, max_age_seconds=self._config.inner_monologue_max_age_seconds
            )

    def _recent_monologues(
        self,
        plan: Plan,
        scope: str | None = None,
    ) -> tuple[InnerMonologueEntry, ...]:
        if self._config.inner_monologue_enabled:
            return self._monologue.recent(
                self._clock.now(),
                max_age_seconds=self._config.inner_monologue_max_age_seconds,
                reply_event_id=plan.monologue_event_id,
                scope=scope,
            )
        return ()

    def _monologue_reference(self, plan: Plan, scope: str | None = None) -> str:
        parts = []
        if self._config.inner_monologue_enabled:
            parts.append(
                self._monologue.format_for_replyer(
                    self._clock.now(),
                    max_age_seconds=self._config.inner_monologue_max_age_seconds,
                    reply_event_id=plan.monologue_event_id,
                    scope=scope,
                )
            )
        if plan.monologue:
            parts.append(
                "【本次回复的内心独白】\n"
                "按这个意思自然说出来，可以自行组织措辞。不要直接复述独白或透露私人细节。\n"
                f"{plan.monologue}"
            )
        return "\n\n".join(filter(None, parts))

    async def record_platform_monologue(
        self, turn_id: str, action: MonologueAction, text: str
    ) -> int | None:
        """QQ 空间沿用对话的同一个独白缓冲。"""
        if self._config.inner_monologue_enabled:
            return await self._write_monologue(turn_id, "QQ空间", action, text)
        return None

    async def _record_monologue(self, job: _ReplyJob, action: MonologueAction, text: str) -> int:
        route = job.history_route
        if route is None:
            label = "网页" if job.messages[-1].metadata.get("channel") == "web" else "本地"
        elif route.kind == "group":
            label = f"群·{route.recipient_id}"
        else:
            label = "私聊"
        turn_id = str(job.round_trace.id if job.round_trace is not None else job.messages[0].id)
        return await self._write_monologue(
            turn_id,
            label,
            action,
            text,
            target_scope=job.session_scope if job.scoped_thought_context else None,
        )

    async def _write_monologue(
        self,
        turn_id: str,
        label: str,
        action: MonologueAction,
        text: str,
        *,
        target_scope: str | None = None,
        sources: tuple[str, ...] = (),
        internal_only: bool = False,
    ) -> int:
        record = await self._timeline.async_append(
            event_type=EVENT_INNER_MONOLOGUE,
            content=text,
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={
                "turn_id": turn_id,
                "action_kind": action,
                "conversation_label": label,
                **({"target_scope": target_scope} if target_scope is not None else {}),
                **({"internal_only": True} if internal_only else {}),
                **({"association_sources": sources} if sources else {}),
            },
        )
        self._monologue.push(
            InnerMonologueEntry(
                turn_id,
                record.timestamp,
                label,
                action,
                text,
                record.id,
                target_scope,
                internal_only,
            )
        )
        if not internal_only and self._focus_memory is not None:
            await self._focus_memory.record_activity(
                "monologue",
                text,
                scope_label=label,
                now=record.timestamp,
            )
        return record.id

    async def _apply_hormones(
        self, job: _ReplyJob, extra: Sequence[HormoneTrigger], *, now: datetime
    ) -> _ReplyJob:
        """把激素的影响放进这次回复：摘要和行为说明进上下文，低落时回复长度降一档（D69 第 3 条）。

        Args:
            job: 回复要用的材料；每次都从 base_strategy 重新算，重复调用不会叠加。
            extra: 刚算出、还没正式记下的触发。后台任务不写状态（D41），回复却要带上这次的情绪，
                所以先拿它们临时算，正式写入在收结果的那一拍。
            now: 本次计算激素影响使用的时钟时间。
        """
        hormones = self._hormones
        empathic = await self._empathy_focus.active(
            trigger for trigger in extra if trigger.is_empathy
        )
        effective_triggers = (*empathic, *(trigger for trigger in extra if not trigger.is_empathy))
        effects = (
            hormones.effects(
                now,
                person_id=job.person_id,
                viewer_is_user=job.viewer_is_user,
                extra=effective_triggers,
            )
            if hormones is not None
            else None
        )
        if effects is not None and job.round_trace and job.round_trace.is_timed_recheck:
            # A timed turn is never the next incoming message. Only an unanswered wait
            # can still settle the original message's single refusal (D69).
            timed = job.round_trace.timed_chat
            effects = replace(
                effects,
                must_reply=False,
                may_cold_shoulder=bool(
                    effects.may_cold_shoulder
                    and timed
                    and timed.kind == "wait"
                    and not timed.unsolicited
                ),
            )
        strategy = job.base_strategy
        length_note = ""
        if effects is not None and effects.shorten_reply:
            current = strategy.length_limit or ReplyLength.LONG
            length = current.lowered()
            strategy = replace(strategy, length_limit=length)
            length_note = f"低落使本轮回复长度上限调整为：{length.describe()}。"

        def hormone_context(*, plan_first: bool) -> str:
            if effects is None:
                return ""
            return "\n".join(
                filter(None, (effects.context_text(plan_first=plan_first), length_note))
            )

        mood = job.read_mood(now, effective_triggers) if job.read_mood is not None else None
        planner_emotion, replyer_emotion = job.build_contexts(
            hormone_context(plan_first=strategy.plan_first),
            hormone_context(plan_first=False),
            mood.summary if mood is not None else None,
        )
        return replace(
            job,
            strategy=strategy,
            planner_emotion_context=planner_emotion,
            replyer_emotion_context=replyer_emotion,
            effects=effects,
            mood_reading=mood,
        )

    async def judgment_triggers(
        self,
        judgment: Judgment,
        messages: Sequence[TimelineRecord],
        person_id: int | None,
        *,
        pending_empathy: list[HormoneTrigger] | None = None,
    ) -> tuple[HormoneTrigger, ...]:
        """判断被采纳时再算触发（D69 第 2 条、D110）：时钟和最近的触发都按这一刻算。"""
        hormones = self._hormones
        if hormones is None or not messages:
            return ()
        latest = messages[-1]
        now = self._clock.now()
        direct = (
            make_triggers_from_judgment(
                judgment.toward_me,
                person_id=person_id,
                source_record_id=latest.id,
                source_visibility=latest.visibility,
                now=now,
                config=hormones.config,
                recent_triggers=hormones.triggers,
            )
            if person_id is not None
            else []
        )
        empathic = await self._empathy_from(judgment, messages, hormones, now, pending_empathy)
        return (*direct, *empathic)

    async def _empathy_from(
        self,
        judgment: Judgment,
        messages: Sequence[TimelineRecord],
        hormones: Hormones,
        now: datetime,
        pending_empathy: list[HormoneTrigger] | None,
    ) -> tuple[HormoneTrigger, ...]:
        empathy = self._empathy
        if empathy is None or not empathy.enabled or not judgment.others:
            return ()
        focus = await self._empathy_focus.sources()
        candidates = await self._empathy_focus.candidates(focus)
        used = {
            (trigger.source_kind, trigger.source_record_id, trigger.empathy_for.casefold())
            for trigger in candidates
            if trigger.empathy_for is not None
        }
        empathic: list[HormoneTrigger] = []
        for item in judgment.others:
            source_id = item.source_record_id
            if source_id is None and len(messages) == 1:
                source_id = messages[0].id
            matches = [
                record
                for record in messages
                if record.id == source_id
                and (item.source_kind is None or focus_record_key(record)[0] == item.source_kind)
            ]
            if len(matches) != 1:
                continue
            source = matches[0]
            origin = focus_record_key(source)
            if (person_id := _person_id_of(source)) is None:
                continue
            key = (*origin, item.subject.casefold())
            if key in used or (
                item.subject != SENDER_SUBJECT and key[2] not in source.content.casefold()
            ):
                continue
            destination = empathic
            recent = (*candidates, *empathic)
            if origin not in focus:
                if origin[0] != "inbox" or pending_empathy is None:
                    continue
                # Only subjects of the same pending original can qualify together.
                destination = pending_empathy
                recent += tuple(t for t in pending_empathy if t.source_record_id == source.id)
            triggers = make_triggers_from_empathy(
                (item,),
                person_id=person_id,
                affinity_of=lambda subject, sender_id=person_id: self._affinity_of(
                    subject, sender_id
                ),
                source_record_id=source.id,
                source_kind=origin[0],
                source_visibility=source.visibility,
                now=now,
                config=hormones.config,
                empathy=empathy,
                recent_triggers=recent,
            )
            if triggers and kind_enabled(triggers[0].kind, hormones.config):
                destination.extend(triggers)
                used.add(key)
        return tuple(empathic)

    def _affinity_of(self, subject: str, sender_id: int) -> float:
        """共情对象的好感（D72 第 2 条）。

        发消息的人取他的好感；消息里提到的人或动物没有档案，好感账关着时，都按陌生人默认值。
        """
        if self._affinity is None:
            return self._stranger_affinity
        if subject == SENDER_SUBJECT:
            return self._affinity.current(sender_id)
        return self._affinity.config.stranger_affinity

    async def _record_reply_language(self, jargon: list[str], expressions: list[str]) -> None:
        """在回复器收到参考后，异步登记其中实际选中的条目。"""
        if self._capabilities._language is None or not (jargon or expressions):
            return
        now = self._clock.now()
        for kind, keys in ((LanguageKind.JARGON, jargon), (LanguageKind.EXPRESSION, expressions)):
            if keys:
                await asyncio.to_thread(self._capabilities._language.record_usage, kind, keys, now)
