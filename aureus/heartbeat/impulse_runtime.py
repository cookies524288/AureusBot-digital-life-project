"""在既有空闲任务入口之间执行冲动仲裁。"""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING

from aureus.heartbeat.boredom_drive import BoredomActionKind
from aureus.heartbeat.boredom_stimulation import (
    STIMULATION_EVENTS,
    EffectiveActivity,
    stimulus_action,
)
from aureus.heartbeat.events import EVENT_BOREDOM_RELIEVED
from aureus.heartbeat.heartbeat_idle_tasks import (
    _collect_candidates,
    _initiative_busy,
    _initiative_residence_ready,
)
from aureus.heartbeat.impulse_arbiter import (
    ImpulseArbiter,
    ImpulseKind,
    ImpulseSignals,
    LastImpulseSnapshot,
)
from aureus.organs import CallPurpose
from aureus.organs.topology import resolve_task_organ
from aureus.safety import ACTION_CALL_ORGAN
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

EVENT_IMPULSE_DECIDED = "impulse_decided"


class IdleImpulseRuntime:
    """将调度与既有时间线完成凭据相连。"""

    def __init__(self, arbiter: ImpulseArbiter) -> None:
        self.arbiter = arbiter
        self._running: tuple[ImpulseKind, int, int | None] | None = None
        self._completed_loop_id: int | None = None
        self.last_qzone_visit: datetime | None = None

    @property
    def last(self) -> LastImpulseSnapshot | None:
        """提供最近一次胜出决策。"""
        return self.arbiter.last

    async def settle(self, heartbeat: Heartbeat) -> bool:
        """结算动作；仍在等待真实回执时保留观察窗口。"""
        if self._running is None:
            return True
        kind, baseline, open_loop_id = self._running
        expected = {
            ImpulseKind.SOCIAL_OUTREACH: EffectiveActivity.CHAT_OUTREACH,
            ImpulseKind.EXPLORE_INTEREST: EffectiveActivity.EXPLORE,
            ImpulseKind.VISIT_QZONE: EffectiveActivity.QZONE,
        }.get(kind)
        if expected is not None:
            records = await heartbeat._timeline.async_query(
                TimelineQuery(
                    since_id=baseline,
                    event_types=STIMULATION_EVENTS,
                    limit=-1,
                )
            )
            completed = any(stimulus_action(record) == expected for record in records)
        elif kind is ImpulseKind.OPEN_LOOP:
            completed = open_loop_id is not None and open_loop_id == self._completed_loop_id
            if (
                not completed
                and heartbeat._navigation.lobby_due is not None
                and heartbeat._open_loop_runtime.selected is not None
            ):
                return False
            self._completed_loop_id = None
            heartbeat._open_loop_runtime.selected = None
        else:
            records = await heartbeat._timeline.async_query(
                TimelineQuery(
                    since_id=baseline,
                    event_type=EVENT_BOREDOM_RELIEVED,
                    limit=-1,
                )
            )
            action = (
                EffectiveActivity.READ_INBOX
                if kind is ImpulseKind.BOREDOM_LOBBY
                else EffectiveActivity.MEMORY_REMINISCE
            )
            completed = any(record.metadata.get("action") == action for record in records)
            if not completed and heartbeat._boredom_drive.action is not None:
                return False
        self._running = None
        now = heartbeat._clock.now()
        if completed:
            self.arbiter.record_completion(kind, now)
        else:
            self.arbiter.defer_retry(kind, now)
        return True

    def record_open_loop_completion(self, item_id: int) -> None:
        """只接受当前仲裁所选编号的实际完成回执。"""
        if self._running is not None and self._running[2] == item_id:
            self._completed_loop_id = item_id

    def record_start(
        self,
        decision: LastImpulseSnapshot,
        *,
        started: bool,
        baseline: int,
        open_loop_id: int | None = None,
    ) -> None:
        """交给仲裁器记录准入结果与时间线边界。"""
        self.arbiter.record_start(decision, started=started)
        if started:
            self._running = decision.kind, baseline, open_loop_id


async def start_idle_impulse(heartbeat: Heartbeat) -> None:
    """选择一个符合当前许可和状态的行动，保留关闭时的原顺序。"""
    if not heartbeat._config.impulse_arbiter_enabled:
        await heartbeat._maybe_start_initiative()
        await heartbeat._boredom_drive.maybe_start(heartbeat)
        await heartbeat._maybe_start_exploration()
        await heartbeat._maybe_visit_qzone(timed=True)
        return
    await heartbeat._initiative.settle_timeout(heartbeat._clock.now())
    if not _available(heartbeat):
        return
    if await heartbeat._impulses.settle(heartbeat):
        await _choose(heartbeat)


def _available(heartbeat: Heartbeat) -> bool:
    return (
        not _initiative_busy(heartbeat)
        and not heartbeat._reply_outbox.pending
        and not heartbeat._config.roleplay_mode
        and heartbeat._permissions.check(ACTION_CALL_ORGAN).allowed
        and (
            heartbeat._body is None or heartbeat._body.refusal_reason(CallPurpose.OPTIONAL) is None
        )
    )


async def _choose(heartbeat: Heartbeat) -> None:
    now = heartbeat._clock.now()
    reading = heartbeat._reading
    candidates: set[ImpulseKind] = set()
    loops = heartbeat._open_loop_runtime
    selected = await loops.candidate(heartbeat)
    if selected is not None:
        candidates.add(ImpulseKind.OPEN_LOOP)
    initiative = heartbeat._initiative
    if (
        initiative.can_consider
        and initiative.global_ready(now)
        and await _initiative_residence_ready(heartbeat, now)
        and await _collect_candidates(heartbeat, now)
    ):
        candidates.add(ImpulseKind.SOCIAL_OUTREACH)
    tracker = heartbeat._exploration
    if await asyncio.to_thread(
        tracker.ready,
        now,
        tier=heartbeat._current_strategy().effective_tier,
        night=bool(reading and reading.sleep.night),
    ):
        candidates.add(ImpulseKind.EXPLORE_INTEREST)
    if await heartbeat._qzone_ready():
        candidates.add(ImpulseKind.VISIT_QZONE)
    drive = heartbeat._boredom_drive
    if heartbeat._navigation.platforms() and drive.ready(heartbeat, BoredomActionKind.READ_INBOX):
        candidates.add(ImpulseKind.BOREDOM_LOBBY)
    organ = resolve_task_organ("summarizer", "nightly_reflection", heartbeat._available_organs)
    if (
        organ in heartbeat._available_organs
        and drive.ready(heartbeat, BoredomActionKind.MEMORY_REMINISCE)
        and await drive.has_reminiscence_material(heartbeat)
    ):
        candidates.add(ImpulseKind.REMINISCE)
    if not _available(heartbeat):
        return
    state = ImpulseSignals(
        boredom=reading.boredom.level if reading and reading.boredom.enabled else 0.0,
        energy=reading.energy.fraction if reading and reading.energy.fraction is not None else 0.5,
        fatigue_high=bool(reading and reading.fatigue.high),
        open_loop_passion=selected.passion if selected else 0.0,
        open_loop_due=selected.due_at if selected else None,
    )
    runtime = heartbeat._impulses
    decision = runtime.arbiter.decide(now, state, candidates)
    if decision is None:
        return
    baseline = await asyncio.to_thread(heartbeat._timeline.get_latest_id)
    if not _available(heartbeat):
        return
    match decision.kind:
        case ImpulseKind.OPEN_LOOP:
            assert selected is not None
            await loops.start(heartbeat, selected)
        case ImpulseKind.SOCIAL_OUTREACH:
            await heartbeat._maybe_start_initiative()
        case ImpulseKind.BOREDOM_LOBBY:
            await drive.maybe_start(heartbeat, only=BoredomActionKind.READ_INBOX)
        case ImpulseKind.EXPLORE_INTEREST:
            await heartbeat._maybe_start_exploration()
        case ImpulseKind.VISIT_QZONE:
            await heartbeat._maybe_visit_qzone()
        case ImpulseKind.REMINISCE:
            await drive.maybe_start(heartbeat, only=BoredomActionKind.MEMORY_REMINISCE)
    started = heartbeat._thought is not None
    runtime.record_start(
        decision,
        started=started,
        baseline=baseline,
        open_loop_id=selected.id if decision.kind is ImpulseKind.OPEN_LOOP and selected else None,
    )
    metadata = asdict(decision)
    metadata["decided_at"] = decision.decided_at.isoformat()
    metadata["started"] = started
    reason = decision.reason if started else "胜出后被执行入口拒绝或机会已消失"
    await heartbeat._timeline.async_append(
        EVENT_IMPULSE_DECIDED,
        reason,
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata=metadata,
    )
