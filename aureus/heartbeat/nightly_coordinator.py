"""夜间整理的独立协作器（D312）。"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Set
from datetime import date, datetime, timedelta
from typing import Any

from aureus.agenda import AgendaStore
from aureus.attention import WorkingMemory
from aureus.body import Body, EnergyTier
from aureus.common import BudgetCalendar, Clock
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.diary_runner import DiaryOutcome, DiaryTracker, write_diary
from aureus.heartbeat.events import EVENT_DIARY_WRITTEN, EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.nightly_material import NightlySources
from aureus.heartbeat.nightly_reflection import NightlyReflection, reflect_at_night
from aureus.heartbeat.persona_growth_runner import (
    PersonaGrowthTracker,
    PersonaReviewJob,
    PersonaReviewOutcome,
    review_persona,
)
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.identity import Identity
from aureus.memory import MemoryIndex
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope


class NightlyCoordinator:
    """维护夜段状态、反思入场条件与白天工作记忆可见性。"""

    def __init__(
        self,
        *,
        clock: Clock,
        timeline: TimelineDatabase,
        body: Body | None,
        calendar: BudgetCalendar,
        memory_index: MemoryIndex | None,
        working_memory: WorkingMemory | None,
        agenda: AgendaStore | None,
        diary: DiaryTracker | None,
        persona_growth: PersonaGrowthTracker | None,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        reflection_enabled: bool,
    ) -> None:
        self._clock = clock
        self._timeline = timeline
        self._body = body
        self._reflection_calendar = calendar
        self._memory_index = memory_index
        self._working_memory = working_memory
        self._agenda = agenda
        self._diary = diary
        self._persona_growth = persona_growth
        self._call_organ = call
        self._reflection_enabled = reflection_enabled
        self._reflection_pending_day: date | None = None
        self._reflection_diary_day: date | None = None
        self._reflection_recalled = ""
        self._reflection_written_day: date | None = None
        self._reflection_visible_day: date | None = None
        self.reflection_text = ""

    def _reflection_night(self) -> tuple[date, bool] | None:
        """取当前夜段或最近结束的夜段，以夜段起始日本地日期标记。"""
        body = self._body
        if body is None or not body.config.sleep_enabled:
            return None
        now = self._clock.now().astimezone(self._reflection_calendar.timezone)
        night_day = (
            now.date()
            if now.hour >= body.config.night_start_hour
            else (now.date() - timedelta(days=1))
        )
        return night_day, body.read_sleep().night

    def queue_reflection(self, *, diary_day: date | None = None, recalled: str = "") -> None:
        """登记本夜待处理的日记日期或记忆素材。"""
        if not self._reflection_enabled:
            return
        night = self._reflection_night()
        if night is None or not night[1] or night[0] == self._reflection_written_day:
            return
        day = night[0]
        if self._reflection_pending_day != day:
            self._reflection_diary_day = None
            self._reflection_recalled = ""
        self._reflection_pending_day = day
        if diary_day is not None:
            self._reflection_diary_day = diary_day
        if recalled:
            self._reflection_recalled = recalled

    async def refresh_reflection(self) -> None:
        """天亮后把仍可见的夜间沉淀交给工作记忆。"""
        memory = self._working_memory
        if not self._reflection_enabled:
            return
        night = self._reflection_night()
        if night is None or night[1] or night[0] == self._reflection_visible_day:
            return
        day = night[0]
        records = await self._timeline.async_query(
            TimelineQuery(
                event_type=EVENT_NIGHTLY_REFLECTION,
                metadata={"day": day.isoformat()},
                latest=True,
                limit=1,
            )
        )
        text = ""
        if records:
            record = records[0]
            sources = record.metadata.get("source_ids", ())
            index = self._memory_index
            if not sources or (
                index is not None
                and await asyncio.to_thread(index.reflection_sources_current, sources)
            ):
                text = record.content
        if memory is not None:
            memory.note_nightly_reflection(text)
        self.reflection_text = text
        self._reflection_visible_day = day

    def prepare_reflection(
        self,
        *,
        busy: bool,
        strategy: ReplyStrategy,
        halted: bool,
        stopped: bool,
        organs: Set[str],
        collect_open_loop: bool = False,
    ) -> Coroutine[Any, Any, NightlyReflection] | None:
        """消化待处理夜段，并把模型调用交给调度器的唯一槽。"""
        day = self._reflection_pending_day
        if day is None or busy:
            return
        diary_day = self._reflection_diary_day
        recalled = self._reflection_recalled
        self._reflection_pending_day = None
        self._reflection_diary_day = None
        self._reflection_recalled = ""
        if (
            strategy.effective_tier is EnergyTier.OVERDRAFT
            or halted
            or stopped
            or "summarizer" not in organs
            or self._reflection_night() != (day, True)
        ):
            return
        diary_calendar = (
            self._diary.calendar if self._diary is not None else self._reflection_calendar
        )
        diary_day = diary_day or diary_calendar.day_of(self._clock.now())

        async def collect_material() -> NightlyReflection:
            already_written = await self._timeline.async_query(
                TimelineQuery(
                    event_type=EVENT_NIGHTLY_REFLECTION, metadata={"day": day.isoformat()}, limit=1
                )
            )
            if already_written:
                return NightlyReflection(day)
            diaries = await self._timeline.async_query(
                TimelineQuery(
                    event_type=EVENT_DIARY_WRITTEN,
                    metadata={"day": diary_day.isoformat()},
                    latest=True,
                    limit=1,
                )
            )
            agenda = self._agenda
            unfinished = await asyncio.to_thread(agenda.open_items) if agenda is not None else ()
            index = self._memory_index
            material = (
                await asyncio.to_thread(index.recent_reflection_material)
                if index is not None
                else ()
            )
            return await reflect_at_night(
                day,
                diaries[0].content if diaries else "",
                ([recalled] if recalled else []) + [entry.text for entry in material],
                [item.content for item in unfinished[:8]],
                self._call_organ,
                source_ids=tuple(entry.source.encode() for entry in material),
                collect_open_loop=collect_open_loop,
            )

        return collect_material()

    async def finish_reflection(self, outcome: NightlyReflection) -> None:
        """写入经校验的私有沉淀，并更新夜段状态。"""
        if not outcome.text:
            return
        await wait_for_cleanup(
            asyncio.create_task(
                self._timeline.async_append(
                    EVENT_NIGHTLY_REFLECTION,
                    outcome.text,
                    ActorType.ME,
                    visibility=VisibilityScope.PRIVATE,
                    metadata={"day": outcome.day.isoformat(), "source_ids": outcome.source_ids},
                )
            )
        )
        self._reflection_written_day = outcome.day
        if self._reflection_visible_day == outcome.day:
            self._reflection_visible_day = None

    def restore(self, now: datetime) -> None:
        """恢复日记与人设回顾最近尝试日期。"""
        if self._diary is not None:
            self._diary.restore(now)
        if self._persona_growth is not None:
            self._persona_growth.restore(now)

    async def prepare_diary(
        self,
        identity: Identity,
        *,
        tier: EnergyTier | None,
        halted: bool,
        busy: bool,
        sources: NightlySources | None = None,
    ) -> Coroutine[Any, Any, DiaryOutcome] | None:
        """准备当前可执行的日记请求。"""
        if self._diary is None:
            return None
        job = await self._diary.prepare(
            self._clock.now(), identity, tier=tier, halted=halted, busy=busy, sources=sources
        )
        return write_diary(job, self._call_organ) if job is not None else None

    async def finish_diary(self, outcome: DiaryOutcome) -> None:
        """落盘已完成的日记，并登记本夜待处理的沉淀。"""
        assert self._diary is not None
        task = asyncio.create_task(self._diary.finish(outcome), name="aureus-diary-finish")
        await wait_for_cleanup(task)
        if task.result():
            self.queue_reflection(diary_day=outcome.day)

    async def prepare_persona_review(
        self,
        identity: Identity,
        *,
        tier: EnergyTier | None,
        halted: bool,
        busy: bool,
        sources: NightlySources | None = None,
    ) -> PersonaReviewJob | None:
        """日记尝试过后，准备允许执行的人设回顾。"""
        tracker = self._persona_growth
        if tracker is None:
            return None
        return await tracker.prepare(
            self._clock.now(),
            identity,
            tier=tier,
            halted=halted,
            busy=busy,
            sources=sources,
            diary_attempted_today=self._diary is not None
            and self._diary.attempted_day == tracker.calendar.day_of(self._clock.now()),
        )

    async def review(self, job: PersonaReviewJob) -> PersonaReviewOutcome:
        """执行已经准备好的回顾任务。"""
        return await review_persona(job, self._call_organ)

    async def finish_persona_review(
        self, outcome: PersonaReviewOutcome, identity: Identity
    ) -> Identity | None:
        """交给身份接口处理回顾结果并返回采用后的身份。"""
        assert self._persona_growth is not None
        return await self._persona_growth.finish(outcome, identity)
