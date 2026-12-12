"""独白、判断、激素与回复用词记账。"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, tzinfo

from aureus.common import (
    Clock,
    EmpathyConfig,
    HeartbeatConfig,
    JudgeConfig,
)
from aureus.heartbeat.context import (
    build_judge_prompt,
)
from aureus.heartbeat.conversation_deps import ConversationCapabilities, OrganCall
from aureus.heartbeat.conversation_round import (
    _DEFAULT_STRANGER_AFFINITY,
    _JudgeAttempt,
    _PendingJudgment,
    _person_id_of,
    _ReplyJob,
)
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
)
from aureus.heartbeat.judging import SENDER_SUBJECT, Judgment, parse_judgment
from aureus.heartbeat.monologue import GlobalMonologueBuffer, InnerMonologueEntry, MonologueAction
from aureus.heartbeat.planning import (
    Plan,
    ReplyLength,
)
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.reply_strategy import judge_allowed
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
from aureus.organs import (
    CallPurpose,
    OrganCallError,
    OrganRequest,
)
from aureus.people import AffinityBook
from aureus.safety import (
    CallRejectedError,
)
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineRecord,
    VisibilityScope,
)

logger = logging.getLogger(__name__)


class ConversationFeedback:
    """独白、判断、激素与回复用词记账。"""

    def __init__(
        self,
        *,
        affinity: AffinityBook | None,
        call: OrganCall,
        clock: Clock,
        config: HeartbeatConfig,
        empathy: EmpathyConfig | None,
        empathy_focus: EmpathyFocus,
        hormones: Hormones | None,
        judge: JudgeConfig | None,
        timeline: TimelineDatabase,
        timezone: tzinfo | None,
        capabilities: ConversationCapabilities,
    ) -> None:
        self._affinity = affinity
        self._call = call
        self._clock = clock
        self._config = config
        self._empathy = empathy
        self._empathy_focus = empathy_focus
        self._hormones = hormones
        self._judge = judge
        self._timeline = timeline
        self._timezone = timezone
        self._capabilities = capabilities
        self._monologue = GlobalMonologueBuffer()
        self._judge_missing_logged = False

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

    def _start_judgment(
        self,
        job: _ReplyJob,
        register_judgment: Callable[["_PendingJudgment"], None] | None,
    ) -> None:
        """把判断放进独立任务，和规划同时出发（D110、D117）；本轮不再等它。"""
        config = self._judge
        if (
            register_judgment is None
            or config is None
            or not config.enabled
            or not judge_allowed(job.strategy.effective_tier)
        ):
            return
        task = asyncio.create_task(self._judge_emotion(job), name="aureus-judgment")
        register_judgment(
            _PendingJudgment(
                task=task,
                messages=job.messages,
                person_id=job.person_id,
                round_trace=job.round_trace,
                residence=job.residence,
                source_key=job.history_route,
            )
        )

    async def _judge_emotion(self, job: _ReplyJob) -> _JudgeAttempt | None:
        """调判断器官（D68），结果交给心跳在后续轮次收取。任何失败都不影响回复。

        为什么都不抛：判断只是参考，它被网关拒绝不代表回复也会被拒（回复算「回应用户」）。
        """
        config = self._judge
        if config is None or not config.enabled or not judge_allowed(job.strategy.effective_tier):
            return None
        request = OrganRequest(
            organ_id=config.organ,
            prompt=build_judge_prompt(
                job.judge_history, job.messages, job.user_name, self._timezone
            ),
            context={"task": "judge", **reply_sources(job.messages)},
            purpose=CallPurpose.OPTIONAL,
            system_context=job.judge_context,
            model_preference=job.strategy.model_preference,
        )
        try:
            async with asyncio.timeout(config.timeout_seconds):
                response = await self._call(request)
        except TimeoutError:
            logger.warning(
                "判断器官 %s 超过 %s 秒没有返回，跳过判断", config.organ, config.timeout_seconds
            )
            return _JudgeAttempt(failure="超时")
        except CallRejectedError as rejection:
            return _JudgeAttempt(failure=f"被安全网关拒绝：{rejection.reason}")
        except OrganCallError as failure:
            logger.warning("判断器官调用失败，跳过判断：%s", failure)
            return _JudgeAttempt(failure="调用失败")
        except ValueError:
            # 器官没注册：用户没配这个器官，不算出错，只提醒一次（D68 第 7 条）。
            if not self._judge_missing_logged:
                self._judge_missing_logged = True
                logger.warning("没有配判断器官 %s，跳过判断", config.organ)
            return None
        except Exception:
            logger.exception("调用判断器官 %s 时出错，跳过判断", config.organ)
            return _JudgeAttempt(failure="调用出错")
        judgment = parse_judgment(response.suggestion)
        if judgment is None:
            logger.warning("判断器官的建议看不懂，跳过判断")
            return _JudgeAttempt(failure="返回的内容看不懂")
        return _JudgeAttempt(judgment=judgment)

    async def judgment_triggers(
        self,
        judgment: Judgment,
        messages: Sequence[TimelineRecord],
        person_id: int | None,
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
        return (*direct, *await self._empathy_from(judgment, messages, hormones, now))

    async def _empathy_from(
        self,
        judgment: Judgment,
        messages: Sequence[TimelineRecord],
        hormones: Hormones,
        now: datetime,
    ) -> tuple[HormoneTrigger, ...]:
        empathy = self._empathy
        if empathy is None or not empathy.enabled or not judgment.others:
            return ()
        focus = await self._empathy_focus.source_ids()
        candidates = await self._empathy_focus.candidates(focus)
        sources = {record.id: record for record in messages if record.id in focus}
        used = {
            (trigger.source_record_id, trigger.empathy_for.casefold())
            for trigger in candidates
            if trigger.empathy_for is not None
        }
        empathic: list[HormoneTrigger] = []
        for item in judgment.others:
            source_id = item.source_record_id
            if source_id is None and len(messages) == 1:
                source_id = messages[0].id
            source = sources.get(source_id) if source_id is not None else None
            if source is None or (person_id := _person_id_of(source)) is None:
                continue
            key = (source.id, item.subject.casefold())
            if key in used or (
                item.subject != SENDER_SUBJECT and key[1] not in source.content.casefold()
            ):
                continue
            triggers = make_triggers_from_empathy(
                (item,),
                person_id=person_id,
                affinity_of=lambda subject, sender_id=person_id: self._affinity_of(
                    subject, sender_id
                ),
                source_record_id=source.id,
                source_visibility=source.visibility,
                now=now,
                config=hormones.config,
                empathy=empathy,
                recent_triggers=(*candidates, *empathic),
            )
            if triggers and kind_enabled(triggers[0].kind, hormones.config):
                empathic.extend(triggers)
                used.add(key)
        return tuple(empathic)

    def _affinity_of(self, subject: str, sender_id: int) -> float:
        """共情对象的好感（D72 第 2 条）。

        发消息的人取他的好感；消息里提到的人或动物没有档案，好感账关着时，都按陌生人默认值。
        """
        if self._affinity is None:
            return _DEFAULT_STRANGER_AFFINITY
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
