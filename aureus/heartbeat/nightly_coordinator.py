"""夜间整理的独立协作器（D312）。"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from datetime import datetime
from typing import Any

from aureus.body import EnergyTier
from aureus.common import Clock
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.diary_runner import DiaryOutcome, DiaryTracker, write_diary
from aureus.heartbeat.nightly_material import NightlySources
from aureus.heartbeat.persona_growth_runner import (
    PersonaGrowthTracker,
    PersonaReviewJob,
    PersonaReviewOutcome,
    review_persona,
)
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse


class NightlyCoordinator:
    """Keep the scheduled diary and persona review independent of D442."""

    def __init__(
        self,
        *,
        clock: Clock,
        diary: DiaryTracker | None,
        persona_growth: PersonaGrowthTracker | None,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
    ) -> None:
        self._clock = clock
        self._diary = diary
        self._persona_growth = persona_growth
        self._call_organ = call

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
        """Persist the completed diary independently of reflection scheduling."""
        assert self._diary is not None
        task = asyncio.create_task(self._diary.finish(outcome), name="aureus-diary-finish")
        await wait_for_cleanup(task)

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
