"""将空闲、夜间和主动联系的工作调度到思考槽（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.agenda.thoughts import Thought
from aureus.body import EnergyTier
from aureus.heartbeat import events, thought_slot
from aureus.heartbeat import persona_growth_runner as growth
from aureus.heartbeat.context import build_identity_context
from aureus.heartbeat.conversation import _ReplyJob, _ThoughtOutcome
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.navigation_context import lobby_context, lobby_state
from aureus.heartbeat.nightly_material import NightlySources
from aureus.heartbeat.perception import (
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planner_tool_catalog import PlannerTool
from aureus.heartbeat.proactive_candidates import (
    ProactiveCandidate,
    TargetKind,
    platform_candidates,
)
from aureus.heartbeat.pseudo_cli_context import idle_snapshot
from aureus.heartbeat.qzone_interaction import SpaceScreen, VisitContext
from aureus.heartbeat.social_observer import social_scope
from aureus.mood import MoodReading
from aureus.organs import (
    CallPurpose,
)
from aureus.safety import (
    ACTION_CALL_ORGAN,
)
from aureus.safety.permissions import ACTION_READ_WEB, ACTION_WEB_SEARCH
from aureus.timeline import TimelineQuery, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


async def _maybe_start_initiative(self: Heartbeat, *, forced_reasons: tuple[str, ...] = ()) -> bool:
    """只在这里读取主动需要的材料；失败就跳过这一拍（D78）。"""
    now = self._clock.now()
    tracker = self._initiative
    if not tracker.can_consider or not tracker.global_ready(now) or _initiative_busy(self):
        return False
    try:
        if not await _initiative_residence_ready(self, now):
            return False
        candidates = await _collect_candidates(self)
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
            read_body=lambda: self._reading,
            read_mood=read_mood,
            effective_tier=lambda: self._current_strategy().effective_tier,
            halted=lambda: self._halt_status.halted,
            busy=lambda: _initiative_busy(self),
            finding_to_share=self._exploration.finding_to_share,
            reflection=reflection,
            build_conversation=build_conversation,
            forced_reasons=forced_reasons,
        )
        if job is None:
            return False

        async def reflection_current(identifier: int) -> bool:
            latest = await _reflection_to_share(self, self._clock.now())
            return latest is not None and latest.id == identifier

        if job.reflection_id is not None and not await reflection_current(job.reflection_id):
            return False
        if _initiative_busy(self):
            return False
        if self._platform_inbox is not None and self._platform_inbox.residence is not None:
            self._platform_inbox.interrupt()
        tracker.start(now)
        thought_slot.start(
            self,
            self._proactive.run(job, reflection_current=reflection_current),
            name="aureus-initiative",
            strategy=job.conversation.strategy,
            initiative=job,
        )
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
    return self._navigation.allows(key)


@dataclass(frozen=True)
class ContactPermit:
    """The verified target and the guard repeated during channel handoff."""

    target_key: str
    person_id: int | None
    current: Callable[[], bool]


async def authorize_contact(
    self: Heartbeat,
    target: Perception,
    person_id: int | None,
    *,
    deadline: Callable[[datetime, datetime], None] | None = None,
) -> ContactPermit | None:
    """Check live policy after planning, leaving browsing and genuine replies alone."""
    tracker = self._initiative
    key = social_scope(target)
    config = tracker.config.model_copy()
    generation = self._initiative_handoff_generation
    uncleared = self._reply_outbox.until_clear(target)
    now = self._clock.now()
    if (
        not tracker.can_consider
        or not tracker.global_ready(now)
        or not initiative_route_allowed(self, key)
        or key.temporary_group_id is not None
    ):
        return None
    kind: TargetKind
    owner = target.trust is TrustLevel.VERIFIED_USER
    people = self._people
    inbox = self._platform_inbox
    through = 0
    neglected = False
    if key.kind == "group":
        if inbox is None or not config.allow_groups:
            return None
        last = await asyncio.to_thread(inbox.store.last_incoming, key)
        if last is None or now - last.timestamp < timedelta(minutes=config.group_silent_minutes):
            return None
        through = last.id
        kind, person_id = "group", None
    else:
        kind = "user" if owner else "friend"
        person = (
            await asyncio.to_thread(people.find, key.platform, key.recipient_id)
            if people is not None
            else None
        )
        if person is None:
            if not (owner and person_id is None and key.kind == "local"):
                return None
        elif person.id != person_id or person.is_user != owner:
            return None
        if not owner:
            affinity = self._affinity
            if (
                not config.allow_friends
                or person_id is None
                or people is None
                or await asyncio.to_thread(people.robots.is_robot, person_id)
                or affinity is None
                or await asyncio.to_thread(affinity.current, person_id) < config.friend_min_affinity
            ):
                return None
        ledger = self._social_ledger
        if ledger is not None and person_id is not None:
            stats = await asyncio.to_thread(ledger.interaction, person_id)
            threshold = ledger.config.neglect_initiative_block_at
            neglected = stats.neglect >= threshold
            decay = ledger.config.neglect_daily_decay
            if neglected and deadline is not None and decay:
                # Equality still blocks. Recheck just after the crossing, without polling.
                days = (stats.neglect - threshold) / decay
                if days < (datetime.max.replace(tzinfo=now.tzinfo) - now).days:
                    deadline(now + timedelta(days=days) + timedelta.resolution, now)
    candidate = ProactiveCandidate(kind, target, person_id, key.recipient_id)
    mood = await self._async_read_mood(person_id, viewer_is_user=kind == "user", strict=True)
    if self._cortisol is not None and await asyncio.to_thread(self._cortisol.should_defer, now):
        return None
    decision = self._proactive.contact_decision(
        now,
        candidate,
        self._reading,
        mood,
        self._current_strategy().effective_tier,
        bool(
            self._pending
            or self._unanswered
            or self._maintenance_paused
            or self._halt_status.halted
        ),
        neglected,
        planned=True,
    )
    if not tracker.consider(decision):
        return None

    def current() -> bool:
        if (
            tracker.config != config
            or self._initiative_handoff_generation != generation
            or not uncleared()
            or not initiative_route_allowed(self, key)
        ):
            return False
        if kind == "group":
            return self._social_receipts.get(key).latest_incoming <= through
        return True

    return ContactPermit(candidate.target_key, person_id, current) if current() else None


async def _collect_candidates(
    self: Heartbeat, *, include_friends: bool = True
) -> list[ProactiveCandidate]:
    candidates: list[ProactiveCandidate] = []
    user = self._last_user_contact
    if (
        user is not None
        and user.trust is TrustLevel.VERIFIED_USER
        and initiative_route_allowed(self, social_scope(user))
        and (
            user.route is None
            or (user.route.kind == "private" and user.route.temporary_group_id is None)
        )
    ):
        person = (
            await asyncio.to_thread(self._people.find, user.channel, user.sender_id)
            if self._people
            else None
        )
        if (person is not None and person.is_user) or (person is None and user.route is None):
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
    affinities: dict[ConversationKey, int] = {}
    if include_friends and inbox is not None and config.allow_friends:
        conversations = await asyncio.to_thread(
            inbox.store.list_conversations,
            include_affinity=self._config.conversation_affinity_enabled,
        )
        affinities = {
            row.key: row.conversation_affinity for row in conversations if row.key.platform == "qq"
        }
        candidates.extend(
            await asyncio.to_thread(
                platform_candidates,
                config,
                conversations,
                lambda key: initiative_route_allowed(self, key),
                self._people,
                inbox.store.last_incoming,
            )
        )
    return [
        replace(
            candidate, conversation_affinity=affinities.get(social_scope(candidate.destination), 0)
        )
        for candidate in candidates
        if not self._reply_outbox.has_pending(candidate.destination)
    ]


async def _reflection_to_share(self: Heartbeat, now: datetime) -> TimelineRecord | None:
    if not self._initiative.config.share_reflection_independently:
        return None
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
    if (
        not timedelta()
        <= now - reflection.timestamp
        <= timedelta(hours=self._config.reflection_lookback_hours)
    ):
        return None
    if not await self._reflection.current(reflection):
        return None
    shared = await self._timeline.async_query(
        TimelineQuery(
            event_type=events.EVENT_PROACTIVE_SHARED,
            metadata={"reflection_id": reflection.id},
            limit=1,
        )
    )
    return None if shared else reflection


async def _maybe_start_exploration(
    self: Heartbeat,
    *,
    thought: Thought | None = None,
    topic: str | None = None,
) -> None:
    """用户来信和主动联系之后才考虑探索，与它们共用一个任务槽（D79）。"""
    tracker, reading = self._exploration, self._reading
    if not tracker.config.enabled:
        return
    arrivals = self._bound_arrivals
    caller = asyncio.current_task()
    store = self._thought_runtime.store

    def available() -> bool:
        return (
            self._bound_arrivals == arrivals
            and not self._priority_inbox_pending
            and not _initiative_busy(self)
            and (caller is None or not caller.cancelling())
            and tracker.config.enabled
            and tracker.has_organ
            and tracker.search is not None
            and self._thought_runtime.store is store
            and store is not None
            and store.enabled
        )

    def admit(connection: Connection, item: Thought) -> bool:
        return (
            store is not None
            and store.current_curiosity(connection, item)
            and self._navigation._can_act()
            and self._permissions.check(ACTION_WEB_SEARCH).allowed
            and self._permissions.check(ACTION_READ_WEB).allowed
            and available()
        )

    mood = await self._async_read_mood(None, viewer_is_user=True)
    prepared = await self._idle.prepare_exploration(
        tracker,
        admit_curiosity=admit if thought is not None else None,
        tier=self._current_strategy().effective_tier,
        night=reading.sleep.night if reading is not None else False,
        halted=self._halt_status.halted,
        busy=self._stop_requested
        or self._thought is not None
        or bool(self._unanswered)
        or bool(self._pending),
        cautious=mood.cautious if mood is not None else False,
        thought=thought,
        topic=topic,
    )
    if prepared is None:
        return
    started, work = prepared
    if thought is not None and not available():
        # D79 keeps a committed start even if an arrival interrupts the handoff.
        work.close()
        return
    thought_slot.start(
        self,
        work,
        name="aureus-exploration",
        strategy=self._current_strategy(),
        exploration=started,
    )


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


async def _maybe_visit_qzone(
    self: Heartbeat, *, timed: bool = False, deletion_only: bool = False
) -> None:
    platform = self._conversation.qzone
    if platform is None:
        return
    # The legacy scheduler checks every beat. Direct entry and boredom have their own triggers.
    if timed and not platform.config.browse_cooldown_seconds:
        minutes = self._config.lobby_idle_wakeup_minutes
        last = self._impulses.last_qzone_visit
        if not minutes or (
            last is not None and self._clock.now() < last + timedelta(minutes=minutes)
        ):
            return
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
        self._config.roleplay_mode
        or self._thought is not None
        or self._config.plan_organ not in self._available_organs
        or not allowed()
        or not await _qzone_ready(self)
        or not allowed()
    ):
        return

    # Public drafting is model work. Bound the complete visit, including setup and the
    # Replier, with the same thinking deadline as chat. A late draft cannot be sent.
    deadline = asyncio.timeout(self._config.thought_deadline_seconds or None)
    working_revision: int | None = None
    navigation = self._navigation
    window = navigation.window_check()
    account, config = platform.qq.account_id, platform.config.model_copy()
    generation = platform._visit_generation
    can_read = platform._can_read()
    reflection: tuple[int | None, str] = (None, "")
    state = ""

    async def evidence_current() -> bool:
        return reflection[0] is None or await self._reflection.snapshot_current(reflection[0])

    def visit_allowed() -> bool:
        return (
            not deadline.expired()
            and allowed()
            and window()
            and self._conversation.qzone is platform
            and platform._visit_generation == generation
            and platform.qq.account_id == account
            and platform.config == config
            and (platform._can_read() if can_read else platform._can_write("delete"))
            and self._conversation.context.working_current(working_revision)
        )

    def write_allowed() -> bool:
        if not visit_allowed() or not self._permissions.check(ACTION_CALL_ORGAN).allowed:
            return False
        if self._body is None:
            return True
        return (
            self._body.read_energy().tier not in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
            and self._body.refusal_reason(CallPurpose.OPTIONAL) is None
        )

    async def compose(source: str, intent: str) -> _ThoughtOutcome:
        if self._config.reply_organ not in self._available_organs:
            return _ThoughtOutcome(notice="回复器不可用，未发布。")
        memories = ""
        if platform.focus_memory is not None:
            summary, selected = await platform.focus_memory.context(
                self._config.focus_activity_retain, reflection_text=reflection[1]
            )
            memories = selected.with_prefix(summary, separator="\n\n", timezone=self._timezone)
        if not await evidence_current() or not write_allowed():
            return _ThoughtOutcome(notice="公开发言未获准。")
        return await self._conversation.delivery.qzone_reply(
            source,
            intent,
            system_context=build_identity_context(
                self._identity,
                self._clock.now(),
                self._timezone,
                include_behavior_style=False,
                contact_account="QQ空间",
            ),
            working_context=memories,
            state=state,
            strategy=strategy,
        )

    async def visit() -> None:
        nonlocal working_revision, generation, reflection, state
        reflection = await self._reflection.snapshot()
        system, memories, working_revision = await lobby_context(
            self, self._clock.now(), reflection=reflection
        )
        state = "\n".join(filter(None, await lobby_state(self, self._clock.now(), strategy)))
        if not visit_allowed():
            return
        self._impulses.last_qzone_visit = self._clock.now()
        platform.authorize_visit()
        generation = platform._visit_generation
        previous = self.pseudo_cli_snapshot() or idle_snapshot(self._clock.now())

        def display(screen: SpaceScreen, tools: tuple[PlannerTool, ...]) -> None:
            snapshot = replace(
                previous,
                updated_at=self._clock.now(),
                page_kind="qzone",
                title_bar=screen.title,
                body_text=screen.body,
                status_bar=screen.status,
                full_screen_text=screen.text,
                page_index=screen.page - 1,
                has_older=screen.more,
                has_newer=screen.page > 1,
                pending_newer_count=0,
                tools_by_category=navigation.pages.group_tools(tools),
                layers=("QQ", "QQ空间"),
                active_scope="QQ空间",
            )
            self.set_pseudo_cli_snapshot(
                snapshot.with_request_from(self.pseudo_cli_snapshot() or previous)
            )

        try:
            await self._idle.visit_qzone(
                platform,
                deletion_only=deletion_only,
                config=self._config,
                system_context=system,
                memories=memories,
                preference=strategy.model_preference,
                compose=compose,
                record_monologue=self._conversation.record_platform_monologue,
                allowed=visit_allowed,
                write_allowed=write_allowed,
                context=VisitContext(state, evidence_current, display),
            )
        finally:
            if platform._visit_generation == generation:
                platform.finish_visit()
                latest = self.pseudo_cli_snapshot()
                if window() and latest is not None and latest.page_kind == "qzone":
                    self.set_pseudo_cli_snapshot(previous.with_request_from(latest))

    async def run() -> _ThoughtOutcome:
        try:
            async with deadline:
                await visit()
        except TimeoutError:
            if not deadline.expired():
                raise
        return _ThoughtOutcome(timed_out=deadline.expired())

    thought_slot.start(self, run(), name="aureus-qzone-visit", strategy=strategy)


def _nightly_sources(self: Heartbeat) -> NightlySources:
    inbox = self._platform_inbox
    return NightlySources(
        self._conversation.chat_history, lambda key: inbox is not None and inbox.allows(key)
    )


async def _maybe_start_diary(self: Heartbeat) -> None:
    """其他任务之后才写日记，始终共用唯一任务槽（D80）。"""
    work = await self._nightly.prepare_diary(
        self._identity,
        sources=_nightly_sources(self),
        tier=self._current_strategy().effective_tier,
        halted=self._halt_status.halted,
        busy=bool(self._stop_requested or self._thought or self._unanswered or self._pending),
    )
    if work is not None:
        thought_slot.start(self, work, name="aureus-diary", strategy=self._current_strategy())


async def _finish_persona_review(self: Heartbeat, outcome: growth.PersonaReviewOutcome) -> None:
    async with self._persona_lock:
        identity = await self._nightly.finish_persona_review(outcome, self._identity)
        if identity is not None:
            self._identity = identity


async def _maybe_start_persona_review(self: Heartbeat) -> None:
    sources = _nightly_sources(self)
    sources.reflection_current = lambda record: (
        self._persona_growth is not None
        and self._persona_growth.config.include_reflection
        and self._reflection.valid_background(record)
    )
    job = await self._nightly.prepare_persona_review(
        self._identity,
        sources=sources,
        tier=self._current_strategy().effective_tier,
        halted=self._halt_status.halted,
        busy=bool(self._stop_requested or self._thought or self._unanswered or self._pending),
    )
    if job is not None and not (self._stop_requested or self._maintenance_paused):
        thought_slot.start(
            self,
            self._nightly.review(job),
            name="aureus-persona-review",
            strategy=self._current_strategy(),
        )
