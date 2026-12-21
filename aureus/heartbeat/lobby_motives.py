"""Private sources for one unified lobby opportunity (D478)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from aureus.body import EnergyTier
from aureus.heartbeat import events
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.initiative import next_interval
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.people.social_ledger import TopicThread
from aureus.timeline import TimelineDatabase, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


@dataclass(frozen=True)
class LobbyMotive:
    """Keep exact source identities out of the Planner UI and diagnostic previews."""

    target: ConversationKey = field(repr=False)
    finding_id: int | None = None
    reflection_id: int | None = None
    followup_threads: tuple[TopicThread, ...] = field(default=(), repr=False)

    def hint(self) -> str:
        """Show the permitted route and categories, never the material itself."""
        kinds = []
        if self.finding_id:
            kinds.append("探索收获")
        if self.reflection_id:
            kinds.append("近期反思")
        if self.followup_threads:
            kinds.append("临期待续话题")
        key = self.target
        route = f"{key.platform} 私聊 {key.recipient_id}"
        return f"可考虑进入 {route}（{'、'.join(kinds)}），也可等待或休息。"


async def eligible_motive(
    host: Heartbeat,
    target: Perception,
    person_id: int | None,
    *,
    after_finding: int = 0,
    deadline: Callable[[datetime, datetime], None] | None = None,
) -> LobbyMotive | None:
    """Apply contact gates before opening private sources for this destination."""
    from aureus.heartbeat.heartbeat_idle_tasks import _reflection_to_share, authorize_contact
    from aureus.heartbeat.social_observer import social_scope

    key = social_scope(target)
    if (
        key.kind == "group"
        or not host._navigation.directory.includes(key)
        or not host._navigation._can_browse(key.platform)
        or host._reply_outbox.has_pending(target)
    ):
        return None
    permit = await authorize_contact(host, target, person_id, deadline=deadline)
    if permit is None:
        return None
    now = host._clock.now()
    finding = reflection = None
    if target.trust is TrustLevel.VERIFIED_USER:
        if host._initiative.config.share_findings_independently:
            finding = await asyncio.to_thread(
                host._exploration.finding_to_share, now, after_id=after_finding
            )
        reflection = await _reflection_to_share(host, now)
    threads = ()
    if person_id is not None and host._affinity is not None and host._social_ledger is not None:
        affinity = await asyncio.to_thread(host._affinity.current, person_id)
        threads = await host._proactive.urgent_threads(now, person_id, target, affinity)
    if not (finding or reflection or threads) or not permit.current():
        return None
    return LobbyMotive(
        key, finding.id if finding else None, reflection.id if reflection else None, threads
    )


class MotiveReview:
    """Wake on new material or existing eligibility boundaries, never on a polling timer."""

    def __init__(self, timeline: TimelineDatabase) -> None:
        self.offered: LobbyMotive | None = None
        self._checked: tuple[object, ...] | None = None
        self._due: datetime | None = None
        self._finding = self._reflection = 0
        self._deferred = False
        self._threads: dict[int, datetime] = {}
        self.close = timeline.add_append_listener(self._changed)

    def _changed(self, record: TimelineRecord) -> None:
        if record.event_type in (events.EVENT_NIGHTLY_REFLECTION, events.EVENT_PROACTIVE_SHARED):
            self.invalidate()

    def invalidate(self) -> None:
        """Reconsider sources on the next eligible beat."""
        self._checked = None

    def decided(self, *, accepted: bool, waiting: bool) -> None:
        """Only a real terminal decision consumes the early opportunity."""
        item = self.offered
        if item is None:
            return
        if not accepted:
            self.invalidate()
            self.offered = None
        elif not waiting:
            self._finding = max(self._finding, item.finding_id or 0)
            self._reflection = max(self._reflection, item.reflection_id or 0)
            self._threads.update((topic.id, topic.expires_at) for topic in item.followup_threads)

    def _deadline(self, when: datetime | None, now: datetime) -> None:
        if when and now < when and (self._due is None or when < self._due):
            self._due = when

    async def choose(self, host: Heartbeat, *, revisit: bool = False) -> LobbyMotive | None:
        """Recheck changed sources or a real eligibility deadline, in one lobby."""
        from aureus.heartbeat.heartbeat_idle_tasks import _collect_candidates
        from aureus.heartbeat.subagent_callbacks import foreground_busy

        tracker, reading = host._initiative, host._reading
        policy, now = tracker.config, host._clock.now()
        generation = host._navigation.window_generation
        if (
            not host._config.unified_lobby_wakeup_enabled
            or not tracker.can_consider
            or not tracker.global_ready(now)
            or tracker.state.contacts_today >= policy.max_per_day
            or (reading and (reading.fatigue.high or reading.sleep.night))
            or host._current_strategy().effective_tier in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
            or foreground_busy(host, generation)
            or not host.allows_emoji_delivery()
        ):
            return None
        ledger, findings = host._social_ledger, host._exploration.findings
        stamp = (
            policy,
            tracker.state,
            host._last_user_contact,
            tracker.friend_revision,
            host._reply_outbox.pending_addresses,
            host._stress_lowering,
            host._initiative_handoff_generation,
            tuple(host._sinks),
            host._platform_route_allowed,
            findings.revision if findings else None,
            ledger.contact_revision if ledger else None,
            host._reflection.enabled,
        )
        if not revisit and self._checked == stamp and (not self._due or now < self._due):
            if not self._deferred:
                return None
            if host._cortisol and await asyncio.to_thread(host._cortisol.should_defer, now):
                return None
        self._deferred = False
        self._checked, self._due = stamp, None
        self._threads = {i: end for i, end in self._threads.items() if now < end}
        urgent = False
        if ledger:
            urgent, self._due = await asyncio.to_thread(ledger.thread_schedule)
        if not urgent and not (
            (policy.share_findings_independently and findings)
            or (policy.share_reflection_independently and host._reflection.enabled)
        ):
            return None
        candidates = await _collect_candidates(host, include_friends=urgent)
        if (
            candidates
            and host._cortisol
            and await asyncio.to_thread(host._cortisol.should_defer, now)
        ):
            self._deferred = True
            return None
        choices = []
        for candidate in candidates:
            state = tracker.target_state(candidate.target_key, now)
            if state.last_skipped_at:
                self._deadline(
                    state.last_skipped_at + timedelta(minutes=policy.skip_cooldown_minutes), now
                )
            if state.last_considered_at:
                self._deadline(
                    state.last_considered_at + next_interval(state.unanswered_streak, policy), now
                )
            if state.last_sent_at:
                self._deadline(
                    state.last_sent_at + next_interval(state.unanswered_streak, policy), now
                )
            motive = await eligible_motive(
                host,
                candidate.destination,
                candidate.person_id,
                after_finding=self._finding,
                deadline=self._deadline,
            )
            if motive is None:
                continue
            fresh = LobbyMotive(
                motive.target,
                motive.finding_id,
                motive.reflection_id if (motive.reflection_id or 0) > self._reflection else None,
                tuple(t for t in motive.followup_threads if t.id not in self._threads),
            )
            if fresh.finding_id or fresh.reflection_id or fresh.followup_threads:
                count = (
                    int(bool(fresh.finding_id))
                    + int(bool(fresh.reflection_id))
                    + len(fresh.followup_threads)
                )
                choices.append(((count, candidate.conversation_affinity), fresh))
        if foreground_busy(host, generation) or not host._navigation._can_act():
            self.invalidate()
            return None
        return max(choices, key=lambda pair: pair[0])[1] if choices else None
