"""只监督可安全重跑的后台索引构建（3.66 D2）。"""

import asyncio
import logging
from asyncio import sleep
from collections.abc import Awaitable, Callable, Coroutine
from datetime import datetime, timedelta
from typing import Any, Literal

from aureus.common import Clock
from aureus.organs import OrganCallError

type IndexKind = Literal["expression", "emoji_cache", "emoji_images", "images", "knowledge"]
type IndexBatch = Callable[[], Awaitable[tuple[bool, bool]]]
_BACKOFF_SECONDS = (1.0, 5.0, 30.0)
logger = logging.getLogger(__name__)


class IndexLifecycle:
    """管理整轮索引的唯一在途任务、冷却和失败交接（D381）。"""

    def __init__(self, clock: Clock, wake: asyncio.Event) -> None:
        self._clock = clock
        self._wake = wake
        self._task: asyncio.Task[None] | None = None
        self._retry_at: datetime | None = None

    @property
    def current(self) -> Awaitable[None] | None:
        """允许等待正在构建的这一轮，不提供任务替换入口。"""
        return self._task

    def start(self, build: Callable[[], Coroutine[Any, Any, None] | None]) -> None:
        """未观察的失败仍占用任务位置，不能被新一轮覆盖。"""
        if self._task is not None:
            return
        if self._retry_at is not None and self._clock.now() < self._retry_at:
            return
        work = build()
        if work is None:
            return
        self._task = asyncio.create_task(work, name="aureus-index-builder")
        self._task.add_done_callback(self._finished)

    def defer(self, seconds: float) -> None:
        """从本轮结束时开始冷却。"""
        self._retry_at = self._clock.now() + timedelta(seconds=seconds)

    def reset_cooldown(self) -> None:
        """条件变化后允许下一拍重新探测可构建索引。"""
        self._retry_at = None

    def cancel(self) -> None:
        """在途批次由构建方清理，已提交的批次保留。"""
        task = self._task
        if task is not None and not task.done() and not task.cancelling():
            task.cancel()

    async def close(self, timeout: float) -> None:
        """停机也要观察实际结果，取消期间的异常不能当成正常退出。"""
        task = self._task
        if task is None:
            return
        self.cancel()
        if not task.done():
            _, pending = await asyncio.wait({task}, timeout=timeout)
            if pending:
                raise TimeoutError("后台索引构建取消后未在停机限时内退出")
        self.collect_error()

    def _finished(self, task: asyncio.Task[None]) -> None:
        if self._task is not task:
            return
        if task.cancelled() or task.exception() is None:
            self._task = None
        else:
            self._wake.set()

    def collect_error(self) -> None:
        """只在心跳或关闭路径收取异常一次。"""
        task = self._task
        if task is not None and task.done():
            self._task = None
            if not task.cancelled():
                task.result()


class IndexSupervisor:
    """同一次后台构建中，每种索引只重启三次；成功的批次不重置次数。"""

    def __init__(self) -> None:
        self._restarts: dict[IndexKind, int] = {}

    async def run_batch(self, kind: IndexKind, build: IndexBatch) -> tuple[bool, bool]:
        """重复一批可安全补建的索引；熔断和状态错误原样交给调用者。"""
        while True:
            try:
                return await build()
            except OrganCallError as error:
                if error.skipped_by_circuit:
                    raise
                used = self._restarts.get(kind, 0)
                if used == len(_BACKOFF_SECONDS):
                    logger.exception("后台索引 %s 已用完 %s 次重启机会", kind, used)
                    raise
                delay = _BACKOFF_SECONDS[used]
                self._restarts[kind] = used + 1
                logger.exception("后台索引 %s 失败，%s 秒后第 %s 次重启", kind, delay, used + 1)
            await sleep(delay)
