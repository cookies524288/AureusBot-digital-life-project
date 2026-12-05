"""主动联系门禁、后台器官调用和完成记录（D76、D312）。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, tzinfo

from aureus.agenda import AgendaStore, Finding, describe_agenda
from aureus.body import BodyReading, EnergyTier
from aureus.common import AttentionDriftConfig, HeartbeatConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.context import (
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
from aureus.heartbeat.initiative import InitiativeDecision, decide
from aureus.heartbeat.initiative_runner import InitiativeTracker
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.planning import InitiativePlan, parse_initiative_plan
from aureus.heartbeat.social_observer import social_scope
from aureus.mood import MoodReading
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from aureus.people import AffinityBook, PeopleDirectory
from aureus.people.social_ledger import THREAD_URGENT_IN, SocialLedger
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineRecord

logger = logging.getLogger(__name__)

InitiativeSend = Callable[
    [Perception, TimelineRecord, Callable[[], None], Callable[[], None]], None
]


class ProactiveCoordinator:
    """将实时运行门禁和单思考槽留在 Heartbeat，负责主动行为本身。"""

    def __init__(
        self,
        tracker: InitiativeTracker,
        config: HeartbeatConfig,
        timezone: tzinfo | None,
        attention_drift: AttentionDriftConfig,
        *,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        finish_reply: Callable[
            [_ReplyJob, _ThoughtOutcome, OrganResponse], Awaitable[_ThoughtOutcome]
        ],
        people: PeopleDirectory | None,
        agenda: AgendaStore | None,
        ledger: SocialLedger | None,
        affinity: AffinityBook | None,
        cortisol: CortisolTiming | None,
    ) -> None:
        self._tracker = tracker
        self._config = config
        self._timezone = timezone
        self._attention_drift = attention_drift
        self._call_organ = call
        self._finish_reply = finish_reply
        self._people = people
        self._agenda = agenda
        self._social_ledger = ledger
        self._affinity = affinity
        self._cortisol = cortisol

    async def prepare(
        self,
        now: datetime,
        target: Perception | None,
        *,
        read_body: Callable[[], BodyReading | None],
        read_mood: Callable[[int | None], Awaitable[MoodReading | None]],
        effective_tier: Callable[[], EnergyTier | None],
        halted: Callable[[], bool],
        busy: Callable[[], bool],
        finding_to_share: Callable[[datetime], Finding | None],
        user_name: Callable[[], str],
        build_conversation: Callable[
            [Perception, int | None, bool, str, str, str], Awaitable[_ReplyJob]
        ],
    ) -> _InitiativeJob | None:
        """读取主动材料，按社交需要、待续话题和退避判断是否创建工作。"""
        tracker = self._tracker
        person = (
            self._people.find(target.channel, target.sender_id)
            if target is not None and self._people is not None
            else None
        )
        person_id = person.id if person is not None else None
        items = (
            self._agenda.open_items(person_id)
            if self._agenda is not None and person_id is not None
            else []
        )
        due = [item for item in items if item.is_due(now)]
        reading = read_body()
        social = reading.social_need if reading is not None else None
        mood = await read_mood(person_id)
        thread_reasons = ()
        neglected = False
        ledger = self._social_ledger
        if ledger is not None and target is not None and person_id is not None:
            stats = await asyncio.to_thread(ledger.interaction, person_id)
            neglected = stats.neglect >= ledger.config.neglect_initiative_block_at
            affinity = (
                await asyncio.to_thread(self._affinity.current, person_id)
                if self._affinity
                else None
            )
            if affinity is not None and affinity >= ledger.config.reconciliation_affinity_below:
                threads = await asyncio.to_thread(
                    ledger.open_threads,
                    person_id,
                    source_scope=social_scope(target).language_scope_key(),
                )
                thread_reasons = tuple(
                    f"待续话题即将到期：{thread.topic}"
                    for thread in threads
                    if thread.expires_at <= now + THREAD_URGENT_IN
                )
        decision = decide(
            now=now,
            config=tracker.config,
            state=tracker.state,
            social_need=social,
            due_items=[f"#{item.id} {item.content}" for item in due],
            effective_tier=effective_tier(),
            night=reading.sleep.night if reading is not None else False,
            halted=halted(),
            busy=busy(),
            cautious=mood.cautious if mood is not None else False,
            has_channel=target is not None,
            thread_reasons=thread_reasons,
            relationship_neglected=neglected,
        )
        if decision.allowed and self._cortisol is not None and self._cortisol.should_defer(now):
            decision = InitiativeDecision(False, "皮质醇调节读数达到延后门槛", ())
        if not tracker.consider(decision) or target is None:
            return None
        finding = finding_to_share(now)
        reasons = decision.reasons
        if finding is not None:
            reasons += (f"前几天查到：{finding.text}（来自网页《{finding.page_title}》）",)
        note = (
            f"【主动联系】这是你主动找{user_name()}，不是在回复。"
            f"原因：{'；'.join(reasons)}。被问起为什么找他，就照实说这些原因。"
        )
        agenda_state = (
            describe_agenda(items, now, self._timezone, limit=self._agenda.config.context_items)
            if self._agenda is not None
            else ""
        )
        return _InitiativeJob(
            conversation=await build_conversation(
                target,
                person_id,
                person is not None and person.is_user,
                note,
                mood.summary if mood is not None else "",
                agenda_state,
            ),
            reasons=reasons,
            social_need=social.level if social is not None else None,
            due_item_ids=tuple(item.id for item in due),
            finding_id=finding.id if finding is not None else None,
            thread_followup=bool(thread_reasons),
        )

    async def run(self, job: _InitiativeJob) -> _ThoughtOutcome:
        """后台只问器官，不写状态；任何失败都朝不打扰的方向倒。"""
        conversation = job.conversation
        plan: InitiativePlan | None = None
        try:
            response = await self._call_organ(
                _organ_request(
                    conversation,
                    organ_id=self._config.plan_organ,
                    task="initiative_plan",
                    prompt=build_initiative_plan_prompt(
                        conversation.history, conversation.user_name, job.reasons, self._timezone
                    ),
                    system_context=conversation.full_context
                    + conversation.social_context
                    + conversation.session_context,
                    purpose=CallPurpose.OPTIONAL,
                )
            )
            plan = parse_initiative_plan(response.suggestion)
            if plan is None:
                return _ThoughtOutcome(notice="规划器返回的内容看不懂")
            if not plan.reach_out:
                return _ThoughtOutcome(initiative_plan=plan, declined=True)
            response = await self._call_organ(
                _organ_request(
                    conversation,
                    organ_id=self._config.reply_organ,
                    task="initiative_reply",
                    prompt=build_initiative_reply_prompt(
                        conversation.history,
                        conversation.user_name,
                        self._timezone,
                        plan.intent,
                        length=conversation.strategy.length_limit,
                        with_splits=self._config.split_reply_enabled,
                    ),
                    system_context=replyer_system_context(
                        conversation.replyer_context
                        + conversation.social_context
                        + conversation.session_context,
                        self._attention_drift,
                    ),
                    purpose=CallPurpose.OPTIONAL,
                )
            )
            if not response.suggestion.strip():
                return _ThoughtOutcome(initiative_plan=plan, notice="回复器返回空内容")
            return await self._finish_reply(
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
        mark_shared: Callable[[int, int], None],
    ) -> None:
        """在收尾任务内记主动回执及已分享的探索收获。"""

        async def complete() -> None:
            message_id = await self._tracker.complete(
                {
                    "reasons": list(job.reasons),
                    "social_need": job.social_need,
                    "due_item_ids": list(job.due_item_ids),
                },
                outcome.initiative_plan,
                outcome.response,
                target,
                outcome.reply_segments,
                send,
                outcome.notice or permission_failure,
                defer,
            )
            if job.finding_id is not None and message_id is not None:
                mark_shared(job.finding_id, message_id)

        await wait_for_cleanup(asyncio.create_task(complete(), name="aureus-initiative-finish"))
