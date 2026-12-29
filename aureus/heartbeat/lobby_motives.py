"""Private sources for one unified lobby opportunity (D478)."""

from __future__ import annotations

import asyncio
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
    from collections.abc import Callable

    from aureus.heartbeat.conversation_round import _RoundTrace
    from aureus.heartbeat.heartbeat_idle_tasks import ContactPermit
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.pseudo_cli_context import DispatchStatus, PrepareContext
    from aureus.organs import OrganRequest


@dataclass(frozen=True)
class LobbyMotive:
    """Keep exact source identities out of the Planner UI and diagnostic previews."""

    target: ConversationKey = field(repr=False)
    finding_id: int | None = None
    reflection_id: int | None = None
    followup_threads: tuple[TopicThread, ...] = field(default=(), repr=False)

    def selected(self, kind: str) -> LobbyMotive | None:
        """Narrow a combined offer to the single source chosen with a text reply."""
        if kind == "finding" and self.finding_id is not None:
            return LobbyMotive(self.target, finding_id=self.finding_id)
        if kind == "reflection" and self.reflection_id is not None:
            return LobbyMotive(self.target, reflection_id=self.reflection_id)
        if kind == "topic" and self.followup_threads:
            return LobbyMotive(self.target, followup_threads=self.followup_threads)
        return None

    @property
    def kinds(self) -> tuple[str, ...]:
        """Only these categories may be named on the private reply tool."""
        return tuple(kind for kind in ("finding", "reflection", "topic") if self.selected(kind))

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
    item, _ = await _sources(
        host, target, person_id, after_finding=after_finding, deadline=deadline
    )
    return item


async def current_material(
    host: Heartbeat, target: Perception, person_id: int | None, offered: LobbyMotive
) -> tuple[LobbyMotive | None, str]:
    """Revalidate only the identities which the lobby actually offered."""
    return await _sources(
        host, target, person_id, after_finding=(offered.finding_id or 1) - 1, offered=offered
    )


async def _sources(
    host: Heartbeat,
    target: Perception,
    person_id: int | None,
    *,
    after_finding: int,
    offered: LobbyMotive | None = None,
    deadline: Callable[[datetime, datetime], None] | None = None,
) -> tuple[LobbyMotive | None, str]:
    from aureus.heartbeat.heartbeat_idle_tasks import _reflection_to_share, authorize_contact
    from aureus.heartbeat.navigation_enter import WEB_KEY
    from aureus.heartbeat.social_observer import social_scope

    key = social_scope(target)
    if (
        not host._config.unified_lobby_wakeup_enabled
        or (offered and offered.target != key)
        or key.platform not in host._navigation.platforms()
        or (key.kind == "local" and key != WEB_KEY)
        or key.kind == "group"
        or not host._navigation.directory.includes(key)
        or not host._navigation._can_browse(key.platform)
        or host._reply_outbox.has_pending(target)
    ):
        return None, ""
    permit = await authorize_contact(host, target, person_id, deadline=deadline)
    if permit is None:
        return None, ""
    now = host._clock.now()
    finding = reflection = None
    if target.trust is TrustLevel.VERIFIED_USER:
        if host._initiative.config.share_findings_independently and (
            not offered or offered.finding_id
        ):
            finding = await asyncio.to_thread(
                host._exploration.finding_to_share, now, after_id=after_finding
            )
        if not offered or offered.reflection_id:
            reflection = await _reflection_to_share(host, now)
    threads = ()
    if (
        (not offered or offered.followup_threads)
        and person_id is not None
        and host._affinity is not None
        and host._social_ledger is not None
    ):
        affinity = await asyncio.to_thread(host._affinity.current, person_id)
        threads = await host._proactive.urgent_threads(now, person_id, target, affinity)
    note = []
    if offered:
        if finding and finding.id != offered.finding_id:
            finding = None
        if reflection and reflection.id != offered.reflection_id:
            reflection = None
        threads = tuple(t for t in offered.followup_threads if t in threads)
        if finding:
            note.append(f"探索收获（finding）\n{finding.text}")
        if reflection:
            note.append(f"近期反思（reflection）\n{reflection.content}")
        for thread in threads:
            note.append(f"临期待续话题（topic）\n{thread.topic}")
    if not (finding or reflection or threads) or not permit.current():
        return None, ""
    item = LobbyMotive(
        key, finding.id if finding else None, reflection.id if reflection else None, threads
    )
    if note:
        note.insert(
            0, "【本次私聊的可选素材】仅作为参考。实际采用时在文字回复中选一项，也可以不说。"
        )
    return item, "\n".join(note)


def record_dispatch(prepare: PrepareContext, trace: _RoundTrace) -> PrepareContext:
    """Count sent failures even when the window no longer has a visible preview."""

    def attach(request: OrganRequest) -> Callable[[DispatchStatus], None]:
        publish = prepare(request)

        def dispatched(status: DispatchStatus) -> None:
            trace.planner_dispatched = True
            if publish is not None:
                publish(status)

        return dispatched

    return attach


def lost_window(host: Heartbeat, trace: _RoundTrace | None) -> bool:
    """A different turn owns even the same private address after reacquisition."""
    navigation = host._navigation
    return bool(
        trace
        and trace.lobby_offer
        and (
            navigation.window_generation != trace.lobby_window
            or not navigation.current
            or navigation.current.key != trace.lobby_offer.target
        )
    )


async def adopt_motive(
    host: Heartbeat,
    trace: _RoundTrace | None,
    target: Perception,
    person_id: int | None,
    permit: ContactPermit | None,
    chosen: str,
) -> bool:
    """Bind an exact still-eligible source to the private text receipt."""
    if not trace or not trace.lobby_offer or not permit:
        return False
    selected = trace.lobby_offer.selected(chosen)
    if not selected:
        return False
    current, _ = await current_material(host, target, person_id, selected)
    if (
        current != selected
        or not permit.current()
        or lost_window(host, trace)
        or host._pending
        or host._unanswered
        or host._priority_inbox_pending
    ):
        return False
    trace.lobby_motive = current
    return True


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
