"""主动联系门禁、后台器官调用和完成记录（D76、D312）。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, tzinfo

from aureus.agenda import AgendaStore, Finding, describe_agenda
from aureus.body import BodyReading, EnergyTier
from aureus.common import AttentionDriftConfig, HeartbeatConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.context import (
    PlanSections,
    build_initiative_plan_prompt,
    build_initiative_reply_prompt,
    replyer_system_context,
)
from aureus.heartbeat.conversation_round import (
    _InitiativeJob,
    _organ_request,
    _ReplyJob,
    _ThoughtOutcome,
)
from aureus.heartbeat.cortisol import CortisolTiming
from aureus.heartbeat.initiative import (
    InitiativeConditions,
    InitiativeDecision,
    decide,
    next_interval,
)
from aureus.heartbeat.initiative_runner import InitiativeSend, InitiativeTracker
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_limits import effective_limits, planner_limits
from aureus.heartbeat.planning import InitiativePlan, parse_initiative_plan
from aureus.heartbeat.proactive_candidates import ProactiveCandidate
from aureus.heartbeat.social_observer import social_scope
from aureus.mood import MoodReading
from aureus.organs import CallPurpose, OrganRequest, OrganResponse, PromptStore
from aureus.organs.context_window import ContextAllowance
from aureus.people import AffinityBook, PeopleDirectory
from aureus.people.social_ledger import THREAD_URGENT_IN, SocialLedger, TopicThread
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineRecord

logger = logging.getLogger(__name__)
_PROPOSAL_CHANGED = "待续话题或记忆来源已变化，本次不主动联系。"


@dataclass(frozen=True, kw_only=True)
class InitiativeReplyDeps:
    """Conversation callbacks for planning, drafting and finishing proactive replies."""

    call: Callable[[OrganRequest], Awaitable[OrganResponse]]
    reply_instructions: Callable[[_ReplyJob], str]
    finish_reply: Callable[[_ReplyJob, _ThoughtOutcome, OrganResponse], Awaitable[_ThoughtOutcome]]
    memory_current: Callable[[_ReplyJob], Awaitable[bool]]
    prompts: PromptStore | None = None


class ProactiveCoordinator:
    """将实时运行门禁和单思考槽留在 Heartbeat，负责主动行为本身。"""

    def __init__(
        self,
        tracker: InitiativeTracker,
        config: HeartbeatConfig,
        timezone: tzinfo | None,
        attention_drift: AttentionDriftConfig,
        *,
        reply: InitiativeReplyDeps,
        people: PeopleDirectory | None,
        agenda: AgendaStore | None,
        ledger: SocialLedger | None,
        affinity: AffinityBook | None,
        cortisol: CortisolTiming | None,
        context_allowances: dict[str, ContextAllowance] | None = None,
    ) -> None:
        self._tracker = tracker
        self._config = config
        self._context_allowances = context_allowances
        self._timezone = timezone
        self._attention_drift = attention_drift
        self._reply = reply
        self._people = people
        self._agenda = agenda
        self._social_ledger = ledger
        self._affinity = affinity
        self._cortisol = cortisol

    async def prepare(
        self,
        now: datetime,
        candidates: list[ProactiveCandidate],
        *,
        read_body: Callable[[], BodyReading | None],
        read_mood: Callable[[int | None, bool], Awaitable[MoodReading | None]],
        effective_tier: Callable[[], EnergyTier | None],
        halted: Callable[[], bool],
        busy: Callable[[], bool],
        finding_to_share: Callable[[datetime], Finding | None],
        reflection: TimelineRecord | None,
        build_conversation: Callable[
            [Perception, int | None, bool, str, str, str], Awaitable[_ReplyJob]
        ],
        forced_reasons: tuple[str, ...] = (),
    ) -> _InitiativeJob | None:
        """读取主动材料，按到期约定、待续话题和退避判断是否创建工作。"""
        tracker = self._tracker
        reading = read_body()
        if not tracker.global_ready(now):
            return None
        scored: list[tuple[ProactiveCandidate, MoodReading | None, str, tuple[int, ...]]] = []
        finding = (
            finding_to_share(now) if any(c.target_kind == "user" for c in candidates) else None
        )
        for candidate in candidates:
            if candidate.target_kind == "group":
                continue
            mood = await read_mood(candidate.person_id, candidate.target_kind == "user")
            row = await self._score_candidate(
                now,
                candidate,
                reading,
                mood,
                effective_tier(),
                halted() or busy(),
                finding,
                reflection,
                forced_reasons,
            )
            if row is not None:
                scored.append((row[0], mood, *row[1:]))
        if not scored or busy() or halted():
            return None
        if self._cortisol is not None and await asyncio.to_thread(self._cortisol.should_defer, now):
            tracker.consider(InitiativeDecision(False, "皮质醇调节读数达到延后门槛", ()))
            return None
        if busy() or halted():
            return None
        candidate, mood, agenda_state, due = max(scored, key=lambda row: row[0].score)
        if not tracker.consider(InitiativeDecision(True, "", candidate.reasons)):
            return None
        whom = f"{candidate.display_name}聊天"
        note = f"【主动联系】这是你主动找{whom}，不是在回复。原因：{'；'.join(candidate.reasons)}。"
        return _InitiativeJob(
            conversation=await build_conversation(
                candidate.destination,
                candidate.person_id,
                candidate.target_kind == "user",
                note,
                mood.summary if mood is not None else "",
                agenda_state,
            ),
            reasons=candidate.reasons,
            due_item_ids=due,
            finding_id=candidate.finding_id,
            reflection_id=candidate.reflection_id,
            destination=candidate.destination,
            target_key=candidate.target_key,
            target_kind=candidate.target_kind,
            display_name=candidate.display_name,
            followup_threads=candidate.followup_threads,
        )

    async def _score_candidate(
        self,
        now: datetime,
        candidate: ProactiveCandidate,
        reading: BodyReading | None,
        mood: MoodReading | None,
        effective_tier: EnergyTier | None,
        busy: bool,
        finding: Finding | None,
        reflection: TimelineRecord | None,
        forced_reasons: tuple[str, ...],
    ) -> tuple[ProactiveCandidate, str, tuple[int, ...]] | None:
        person_id = candidate.person_id
        target = candidate.destination
        items = (
            await asyncio.to_thread(self._agenda.open_items, person_id)
            if self._agenda is not None and person_id is not None
            else []
        )
        due = [item for item in items if item.is_due(now)]
        threads = ()
        neglected = False
        ledger = self._social_ledger
        affinity = (
            await asyncio.to_thread(self._affinity.current, person_id)
            if (self._affinity is not None and person_id is not None)
            else None
        )
        config = self._tracker.config
        if candidate.target_kind == "friend" and (
            affinity is None or affinity < config.friend_min_affinity
        ):
            return None
        if ledger is not None and person_id is not None:
            stats = await asyncio.to_thread(ledger.interaction, person_id)
            neglected = stats.neglect >= ledger.config.neglect_initiative_block_at
            threads = await self.urgent_threads(now, person_id, target, affinity)
        reasons = forced_reasons + tuple(f"待续话题即将到期：{item.topic}" for item in threads)
        if candidate.target_kind != "user":
            finding = reflection = None
        if finding is not None and config.share_findings_independently:
            reasons += (f"前几天查到：{finding.text}（来自网页《{finding.page_title}》）",)
        if reflection is not None and config.share_reflection_independently:
            reasons += (
                f"有一段尚未分享的反思（{reflection.timestamp.isoformat()}）：{reflection.content}",
            )
        decision = self.contact_decision(
            now,
            candidate,
            reading,
            mood,
            effective_tier,
            busy,
            neglected,
            due_items=tuple(f"#{item.id} {item.content}" for item in due),
            reasons=reasons,
        )
        if not decision.allowed:
            self._tracker.consider(decision)
            return None
        reasons = decision.reasons
        if finding is not None and not config.share_findings_independently:
            reasons += (f"前几天查到：{finding.text}（来自网页《{finding.page_title}》）",)
        agenda_state = (
            describe_agenda(items, now, self._timezone, limit=self._agenda.config.context_items)
            if self._agenda is not None
            else ""
        )
        return (
            replace(
                candidate,
                reasons=reasons,
                personal_affinity=affinity or 0.0,
                followup_threads=threads,
                finding_id=finding.id if finding is not None else None,
                reflection_id=reflection.id
                if reflection is not None and config.share_reflection_independently
                else None,
            ),
            agenda_state,
            tuple(item.id for item in due),
        )

    async def urgent_threads(
        self, now: datetime, person_id: int, target: Perception, affinity: float | None
    ) -> tuple[TopicThread, ...]:
        """Use the same authorized private topic candidates for legacy and lobby decisions."""
        ledger = self._social_ledger
        if (
            ledger is None
            or affinity is None
            or affinity < ledger.config.reconciliation_affinity_below
        ):
            return ()
        threads = await asyncio.to_thread(
            ledger.open_threads, person_id, source_scope=social_scope(target).language_scope_key()
        )
        return tuple(item for item in threads if item.expires_at <= now + THREAD_URGENT_IN)

    async def topics_current(self, threads: Sequence[TopicThread]) -> bool:
        """Recheck the exact selected records, including expiry and original evidence."""
        ledger = self._social_ledger
        return not threads or (
            ledger is not None and await asyncio.to_thread(ledger.social_current, threads, None)
        )

    async def _proposal_current(self, job: _InitiativeJob) -> bool:
        """A reason can be used even when the independent social context budget is zero."""
        threads = (*job.followup_threads, *job.conversation.social_threads)
        if not await self.topics_current(tuple(dict.fromkeys(threads))):
            return False
        return await self._reply.memory_current(job.conversation)

    def contact_decision(
        self,
        now: datetime,
        candidate: ProactiveCandidate,
        reading: BodyReading | None,
        mood: MoodReading | None,
        effective_tier: EnergyTier | None,
        busy: bool,
        neglected: bool,
        *,
        due_items: tuple[str, ...] = (),
        reasons: tuple[str, ...] = (),
        planned: bool = False,
    ) -> InitiativeDecision:
        """Share hard limits with the lobby, which has already chosen an action."""
        config = self._tracker.config
        state = self._tracker.target_state(candidate.target_key, now)
        group = candidate.target_kind == "group"
        actual_interval = (
            timedelta(hours=config.group_cooldown_hours)
            if group
            else next_interval(state.unanswered_streak, config)
        )
        if state.last_sent_at is not None and now - state.last_sent_at < actual_interval:
            return InitiativeDecision(False, "距离上次主动发言还不够久", ())
        if state.last_skipped_at is not None and now - state.last_skipped_at < timedelta(
            minutes=config.skip_cooldown_minutes
        ):
            return InitiativeDecision(False, "距离上次考虑还不够久", ())
        return decide(
            now=now,
            config=config,
            state=replace(
                state,
                last_considered_at=None,
                contacts_today=self._tracker.state.contacts_today,
                unanswered_streak=0 if group else state.unanswered_streak,
                pending_since=None if group else state.pending_since,
            ),
            due_items=due_items,
            conditions=InitiativeConditions(
                effective_tier=effective_tier,
                night=reading.sleep.night if reading is not None else False,
                halted=False,
                busy=busy,
                cautious=mood.cautious if mood is not None else False,
                has_channel=True,
            ),
            thread_reasons=reasons,
            relationship_neglected=neglected,
            require_reason=not planned,
        )

    async def run(
        self,
        job: _InitiativeJob,
        *,
        reflection_current: Callable[[int], Awaitable[bool]] | None = None,
    ) -> _ThoughtOutcome:
        """后台只问器官，不写状态；任何失败都朝不打扰的方向倒。"""
        conversation = job.conversation
        material = PlanSections(
            memory=conversation.working_context,
            social=conversation.social_context,
            state=(conversation.dynamic_context, conversation.planner_emotion_context),
            activity=(
                conversation.thoughts_prompt,
                conversation.memos_prompt,
                conversation.session_context,
                conversation.activity_context,
            ),
        )
        plan: InitiativePlan | None = None
        try:
            if not await self._proposal_current(job):
                return _ThoughtOutcome(notice=_PROPOSAL_CHANGED)
            budget = PlannerBudget(
                *planner_limits(self._config, self._context_allowances, self._config.plan_organ),
                background=(conversation.working_context, conversation.activity_context),
                prompts=self._reply.prompts,
            )
            response = await self._reply.call(
                budget.fit(
                    _organ_request(
                        conversation,
                        organ_id=self._config.plan_organ,
                        task="initiative_plan",
                        prompt=build_initiative_plan_prompt(
                            conversation.history,
                            job.display_name or conversation.user_name,
                            job.reasons,
                            self._timezone,
                            material=material,
                        ),
                        system_context=conversation.full_context,
                        system_suffix=conversation.contact_context,
                        purpose=CallPurpose.OPTIONAL,
                    ),
                    None,
                )
            )
            plan = parse_initiative_plan(response.suggestion)
            if plan is None:
                return _ThoughtOutcome(notice="规划器返回的内容看不懂")
            if not plan.reach_out:
                return _ThoughtOutcome(initiative_plan=plan, declined=True)
            if job.reflection_id is not None and (
                reflection_current is None or not await reflection_current(job.reflection_id)
            ):
                return _ThoughtOutcome(initiative_plan=plan, notice="反思来源或分享权限已变化")
            if not await self._proposal_current(job):
                return _ThoughtOutcome(initiative_plan=plan, notice=_PROPOSAL_CHANGED)
            route = self._config.reply_organ
            allowance = self._context_allowances.get(route) if self._context_allowances else None
            budget = PlannerBudget(
                *effective_limits(0, None, allowance),
                background=(conversation.working_context, conversation.activity_context),
                prompts=self._reply.prompts,
            )
            request = _organ_request(
                conversation,
                organ_id=route,
                task="initiative_reply",
                prompt=build_initiative_reply_prompt(
                    conversation.history,
                    conversation.user_name,
                    self._timezone,
                    plan.intent,
                    length=conversation.strategy.length_limit,
                    with_splits=self._config.split_reply_enabled,
                    material=replace(
                        material,
                        state=(conversation.dynamic_context, conversation.replyer_emotion_context),
                        activity=(*material.activity, _opening(job)),
                        trigger=conversation.initiative_note,
                    ),
                ),
                system_context=replyer_system_context(
                    self._reply.reply_instructions(conversation),
                    self._attention_drift,
                ),
                system_suffix=conversation.contact_context,
                purpose=CallPurpose.OPTIONAL,
            )
            response = await self._reply.call(budget.fit(request, None))
            if not response.suggestion.strip():
                return _ThoughtOutcome(initiative_plan=plan, notice="回复器返回空内容")
            return await self._reply.finish_reply(
                conversation, _ThoughtOutcome(initiative_plan=plan, response=response), response
            )
        except CallRejectedError as error:
            return _ThoughtOutcome(initiative_plan=plan, notice=error.reason)
        except Exception as error:
            logger.exception("主动联系调用器官失败，这次不说")
            return _ThoughtOutcome(
                initiative_plan=plan, notice=f"器官调用失败：{type(error).__name__}"
            )

    async def finish(
        self,
        job: _InitiativeJob,
        outcome: _ThoughtOutcome,
        target: Perception | None,
        send: InitiativeSend,
        permission_failure: str,
        defer: Callable[[Callable[[], Awaitable[None]]], None],
    ) -> None:
        """在收尾任务内记主动决定并请求发送。"""

        async def complete() -> None:
            # Recheck after contact authorization, before the D443 message is adopted.
            failure = outcome.notice or permission_failure
            if (
                target
                and outcome.response
                and not failure
                and not await self._proposal_current(job)
            ):
                failure = _PROPOSAL_CHANGED
            await self._tracker.complete(
                {
                    "reasons": list(job.reasons),
                    "due_item_ids": list(job.due_item_ids),
                    "initiative_target": job.target_key,
                    "person_id": job.conversation.person_id,
                },
                outcome.initiative_plan,
                outcome.response,
                target,
                outcome.reply_segments,
                send,
                failure,
                defer,
            )

        await wait_for_cleanup(asyncio.create_task(complete(), name="aureus-initiative-finish"))


def _opening(job: _InitiativeJob) -> str:
    if job.target_kind == "friend":
        return "按你与这位好友的关系自然开场，不要把好友当成绑定用户。"
    return ""
