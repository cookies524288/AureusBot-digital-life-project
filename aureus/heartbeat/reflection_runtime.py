"""Schedule D442 reflection through the existing optional thought slot."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from math import ceil
from typing import TYPE_CHECKING

from aureus.agenda.open_loops import OpenLoopDraft
from aureus.body import EnergyTier
from aureus.common import BudgetCalendar
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.config_heartbeat import MAX_REFLECTION_CALLS
from aureus.heartbeat import events, thought_slot
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.nightly_material import NightlySources
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK, NightlyReflection, reflect_at_night
from aureus.heartbeat.reflection_material import Experience, ReflectionMaterial
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import ACTION_CALL_ORGAN, CallRejectedError, SafetyGateway
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

_SCAN_INTERVAL = timedelta(minutes=1)


class ReflectionTracker:
    """Keep attempt accounting separate from source-checked, successful publication."""

    def __init__(self, host: Heartbeat, calendar: BudgetCalendar) -> None:
        self.host = host
        self.calendar = calendar
        self._last: datetime | None = None
        self._count = 0
        self._next_scan: datetime | None = None
        self._latest: TimelineRecord | None = None

    @property
    def enabled(self) -> bool:
        """Honor the original switch and roleplay restrictions."""
        config = self.host._config
        return config.nightly_reflection_enabled and not config.roleplay_mode

    def restore(self) -> None:
        """Recover the budget, elapsed cooldown and most recent private note."""
        if not self.enabled:
            return
        timeline = self.host._timeline
        self._last, self._count = None, 0
        # Observe one normal scan interval on startup before taking any idle work.
        self._next_scan = self.host._clock.now() + _SCAN_INTERVAL
        attempts = timeline.query(
            TimelineQuery(
                event_type=events.EVENT_REFLECTION_ATTEMPT, latest=True, limit=MAX_REFLECTION_CALLS
            )
        )
        for attempt in attempts:
            self._note(datetime.fromisoformat(attempt.metadata["started_at"]))
        records = timeline.query(
            TimelineQuery(event_type=events.EVENT_NIGHTLY_REFLECTION, latest=True, limit=1)
        )
        if records:
            self._latest = records[0]

    def _today(self, now: datetime) -> int:
        if self._last is None or self.calendar.day_of(now) != self.calendar.day_of(self._last):
            return 0
        return self._count

    def _note(self, now: datetime) -> None:
        self._count = self._today(now) + 1
        self._last = now

    def _gate(self, now: datetime, *, running: bool = False) -> str:
        host = self.host
        config = host._config
        if not self.enabled:
            return "已关闭"
        if "summarizer" not in host._available_organs:
            return "缺少总结模型"
        if self._today(now) >= config.reflection_daily_limit:
            return "已到今日上限"
        if self._last is not None:
            remaining = self._last + timedelta(hours=config.reflection_cooldown_hours) - now
            if remaining > timedelta():
                return f"冷却中，约 {ceil(remaining.total_seconds() / 60)} 分钟后可再反思"
        if host._halt_status.halted or host._stop_requested or host._maintenance_paused:
            return "已暂停"
        if host._current_strategy().effective_tier is EnergyTier.OVERDRAFT:
            return "精力透支"
        if host._reading is not None:
            energy = host._reading.energy
            if (
                energy.optional_ceiling is not None
                and energy.used_today is not None
                and energy.used_today >= energy.optional_ceiling
            ):
                return "今日可选预算已用完"
        if (
            host._pending
            or host._unanswered
            or host._reply_outbox.pending
            or (not running and host._thought)
            or host._navigation.conversation_wait
            or host._navigation.pending_lobby
            or host._navigation.pending_entry
            or host._navigation.pending_lobby_action
            or host._navigation.continuation
        ):
            return "等待空闲"
        if self._next_scan is not None and now < self._next_scan:
            return "等待新经历"
        return ""

    def describe(self) -> str:
        """Report the active gate and budget usage without disclosing material."""
        now = self.host._clock.now()
        thought = self.host._thought
        reason = (
            "正在反思"
            if thought and thought.task.get_name() == REFLECTION_TASK
            else self._gate(now)
        )
        limit = self.host._config.reflection_daily_limit
        return f"自主反思：{reason or '等待检查'}，今日已调用 {self._today(now)}/{limit} 次。"

    def _allows_experience(self, key: ConversationKey) -> bool:
        # D446 mute only controls replies. New language learning keeps its own gate.
        return key.platform in self.host._sinks and (
            key.kind == "local" or self.host._platform_route_allowed(key)
        )

    def _material(self) -> ReflectionMaterial:
        host = self.host
        inbox = host._platform_inbox
        return ReflectionMaterial(
            host._timeline,
            host._memory.index,
            host._exploration.findings,
            NightlySources(
                host._conversation.chat_history,
                lambda key: inbox is not None and self._allows_experience(key),
            ),
            self._allows_experience,
            host._agenda,
        )

    async def maybe_start(self) -> None:
        """Leave the thought slot free until an eligible experience is available."""
        host = self.host
        now = host._clock.now()
        if self._gate(now):
            return
        material = self._material()
        items = await asyncio.to_thread(
            material.select, now, host._config.reflection_lookback_hours
        )
        if not items:
            self._next_scan = now + _SCAN_INTERVAL
            return
        if self._gate(host._clock.now()):
            return
        thought_slot.start(
            host, self._run(items), name=REFLECTION_TASK, strategy=host._current_strategy()
        )

    async def _run(self, items: tuple[Experience, ...]) -> NightlyReflection:
        host = self.host
        evidence = {item.key: item.version for item in items}
        current = await asyncio.to_thread(self._material().current, evidence)
        permission = await asyncio.to_thread(host._permissions.check, ACTION_CALL_ORGAN)
        now = host._clock.now()
        day = self.calendar.day_of(now)
        if not current or self._gate(now, running=True) or not permission.allowed:
            self._next_scan = now + _SCAN_INTERVAL
            return NightlyReflection(day)

        async def invoke(request: OrganRequest) -> OrganResponse:
            return await self._invoke(request, tuple(evidence))

        result = await reflect_at_night(
            day,
            "\n".join(item.text for item in items if item.diary),
            [item.text for item in items if not item.diary and not item.key.startswith("agenda:")],
            [item.text for item in items if item.key.startswith("agenda:")],
            invoke,
            source_ids=tuple(
                key.removeprefix("memory:") for key in evidence if key.startswith("memory:")
            ),
            collect_open_loop=host._open_loop_runtime.enabled,
        )
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise asyncio.CancelledError
        return replace(result, evidence=tuple(evidence.items()))

    async def _invoke(self, request: OrganRequest, keys: tuple[str, ...]) -> OrganResponse:
        """Mark actual entry into the bus, excluding gateway waits and preflight denials."""
        host = self.host
        marker: asyncio.Task[TimelineRecord] | None = None

        def count(started: datetime) -> None:
            nonlocal marker
            self._note(started)
            marker = asyncio.create_task(
                host._timeline.async_append(
                    events.EVENT_REFLECTION_ATTEMPT,
                    "开始自主反思。",
                    ActorType.ME,
                    visibility=VisibilityScope.PRIVATE,
                    metadata={"started_at": started.isoformat(), "sources": keys},
                )
            )

        @contextmanager
        def admitted() -> Iterator[None]:
            count(host._clock.now())
            yield

        try:
            if isinstance(host._organs, SafetyGateway):
                return await host._organs.call(request, measurement=admitted())
            # Direct organ callers have no separate gateway admission hook.
            started = host._clock.now()
            attempted = True
            try:
                return await host._call_organ(request)
            except CallRejectedError as error:
                attempted = error.sent
                raise
            finally:
                if attempted:
                    count(started)
        except CallRejectedError:
            if marker is None:
                self._next_scan = host._clock.now() + _SCAN_INTERVAL
            raise
        finally:
            if marker is not None:
                await wait_for_cleanup(marker)

    async def finish(self, outcome: NightlyReflection) -> None:
        """Publish an accepted note and its optional, linked follow-up."""
        host = self.host
        evidence = dict(outcome.evidence)
        if (
            not outcome.text
            or not self.enabled
            or host._halt_status.halted
            or not await asyncio.to_thread(self._material().current, evidence)
        ):
            return
        record = await host._timeline.async_append(
            events.EVENT_NIGHTLY_REFLECTION,
            outcome.text,
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={
                "day": self.calendar.day_of(host._clock.now()).isoformat(),
                "source_ids": outcome.source_ids,
                "evidence": evidence,
            },
        )
        self._latest = record
        store = host._open_loop_runtime.store
        if store is not None and store.enabled and outcome.next_step:
            await asyncio.to_thread(
                store.add,
                OpenLoopDraft(
                    outcome.next_step, "personal", "reflection", thought_record_id=record.id
                ),
                authorized=lambda: self.enabled and self._material().current(evidence),
            )

    def _current(self, record: TimelineRecord) -> bool:
        if (
            not self.enabled
            or record.event_type != events.EVENT_NIGHTLY_REFLECTION
            or record.actor_type is not ActorType.ME
        ):
            return False
        if "evidence" in record.metadata:
            return self._material().current(record.metadata["evidence"])
        # Pre-D442 diary notes have no index links. Retain their original D304 semantics.
        sources = record.metadata.get("source_ids")
        index = self.host._memory.index
        return not sources or (index is not None and index.reflection_sources_current(sources))

    async def current(self, record: TimelineRecord) -> bool:
        """Recheck a private note before rendering or sharing it."""
        return await asyncio.to_thread(self._current, record)

    def current_loops(self, ids: set[int]) -> set[int]:
        """Return only live references for linked personal follow-ups."""
        return {row.id for row in self.host._timeline.get_many(ids) if self._current(row)}

    async def context(self) -> str:
        """Reopen evidence on the actual context read, even between beats."""
        return (await self.snapshot())[1]

    def valid_background(self, record: TimelineRecord) -> bool:
        """Check the actual immutable note and its mutable evidence, off the event loop."""
        age = self.host._clock.now() - record.timestamp
        return timedelta() <= age <= timedelta(
            hours=self.host._config.reflection_lookback_hours
        ) and self._current(record)

    async def snapshot(self) -> tuple[int | None, str]:
        """Bind the rendered text to its own note ID even if another note appears."""
        record = self._latest
        if record is None or not await asyncio.to_thread(self.valid_background, record):
            return None, ""
        stamp = record.timestamp.astimezone(self.calendar.timezone).isoformat(timespec="minutes")
        return record.id, f"[{stamp}] {record.content}"

    async def snapshot_current(self, identifier: int) -> bool:
        """Reopen only the selected note and evidence before reply adoption."""

        def check() -> bool:
            record = self.host._timeline.get(identifier)
            return record is not None and self.valid_background(record)

        return await asyncio.to_thread(check)
