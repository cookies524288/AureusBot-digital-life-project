"""定期停用重复及从未召回的习得语言条目。"""

import asyncio
import logging
from datetime import datetime, timedelta

from aureus.common import Clock
from aureus.heartbeat.language_curation import LanguageCuration, maintenance_thread
from aureus.memory import LanguageKind, LanguageStore

logger = logging.getLogger(__name__)


class LanguageMaintenance:
    """由心跳时钟调度、在线程中维护习得语言存储。"""

    def __init__(
        self,
        store: LanguageStore,
        clock: Clock,
        enabled: bool,
        interval: timedelta,
        batch_limit: int,
        curation: LanguageCuration | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._enabled = enabled
        self._interval = interval
        self._batch_limit = batch_limit
        self._curation = curation
        self._next_run: datetime | None = None
        self._task: asyncio.Task[tuple[int, int]] | None = None

    def restore(self) -> None:
        """Anchor the first interval across sessions, then use successful completions only."""
        if not self._enabled:
            return
        self._next_run = self._store.maintenance_anchor() + self._interval

    async def _scheduled(self) -> tuple[int, int]:
        try:
            result = await self.run_once()
            now = self._clock.now()
            await maintenance_thread(self._store.complete_maintenance, now)
        except Exception:
            # Surface the original error without rescheduling on every heartbeat.
            self._next_run = self._clock.now() + min(self._interval, timedelta(minutes=5))
            raise
        self._next_run = now + self._interval
        return result

    def maybe_start(self, now: datetime, *, available: bool = True) -> None:
        """首次心跳启动计时；到期时只安排一个后台任务。"""
        task = self._task
        if task is not None and task.done():
            self._task = None
        if not self._enabled:
            return
        if self._next_run is None:
            self._next_run = now + self._interval
        elif available and now >= self._next_run and self._task is None:
            self._task = asyncio.create_task(self._scheduled(), name="aureus-language-maintenance")
            self._task.add_done_callback(self._finished)
        if not available:
            self.cancel()

    async def run_once(self) -> tuple[int, int]:
        """在线程里完成两类语言的去重和限批停用。"""
        if self._curation is not None:
            return await self._curation.run()
        merged = disabled = 0
        now = self._clock.now()
        for kind in LanguageKind:
            remaining = self._batch_limit - merged - disabled
            if remaining <= 0:
                break
            merged += await maintenance_thread(self._store.deduplicate, kind, remaining)
            remaining = self._batch_limit - merged - disabled
            if remaining > 0:
                disabled += await maintenance_thread(
                    self._store.disable_unused, kind, remaining, now
                )
        logger.info("习得语言维护完成：合并停用 %d 条，无用停用 %d 条", merged, disabled)
        return merged, disabled

    @staticmethod
    def _finished(task: asyncio.Task[tuple[int, int]]) -> None:
        if task.cancelled():
            return
        if error := task.exception():
            logger.error(
                "习得语言维护任务异常",
                exc_info=(type(error), error, error.__traceback__),
            )

    def cancel(self) -> None:
        """暂停、急停或关机时取消尚未完成的维护任务。"""
        if self._task is not None and not self._task.done() and not self._task.cancelling():
            self._task.cancel()

    async def wait(self) -> None:
        """等待在途维护自然结束，消耗已经记录的失败。"""
        task = self._task
        if task is None:
            return
        await asyncio.wait({task})
        if not task.cancelled():
            task.result()
