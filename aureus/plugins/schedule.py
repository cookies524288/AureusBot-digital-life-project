"""插件后端 schedule 能力：独立调度线程，不占用心跳循环。"""

from __future__ import annotations

import heapq
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

from aureus.plugins.errors import PluginCapabilityError

logger = logging.getLogger(__name__)

MAX_DELAY_SECONDS = 30 * 24 * 60 * 60
MAX_NAME_LENGTH = 128


@dataclass
class _ScheduledJob[Token]:
    job_id: str
    plugin_id: str
    token: Token
    due: float
    interval: float | None
    name: str
    canceled: bool = False


class PluginScheduler[Token]:
    """按插件 ID 登记和触发定时回调。"""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._jobs: dict[str, _ScheduledJob[Token]] = {}
        self._heap: list[tuple[float, str, _ScheduledJob[Token]]] = []
        self._stop = False
        self._thread: threading.Thread | None = None
        self._callback: Callable[[str, Token], None] | None = None

    def start(self, callback: Callable[[str, Token], None]) -> None:
        """启动调度线程；callback 接收插件 ID 和插件侧回调 token。"""
        with self._condition:
            if self._thread is not None:
                raise RuntimeError("插件调度器已经启动过")
            self._callback = callback
            self._thread = threading.Thread(
                target=self._run,
                name="aureus-plugin-scheduler",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> bool:
        """停止调度线程；已经触发的回调由宿主自己的超时约束。"""
        with self._condition:
            self._stop = True
            self._condition.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return thread is None or not thread.is_alive()

    def register(
        self,
        plugin_id: str,
        token: Token,
        *,
        delay_seconds: float,
        interval_seconds: float | None = None,
        name: str = "",
    ) -> str:
        """登记一次性或周期任务，返回宿主生成的句柄。"""
        if not plugin_id or not token:
            raise PluginCapabilityError("定时任务的插件或回调标识无效。")
        if (
            not isinstance(delay_seconds, (int, float))
            or not 0 <= delay_seconds <= MAX_DELAY_SECONDS
        ):
            raise PluginCapabilityError("定时任务延迟必须在 0–30 天之间。")
        if interval_seconds is not None and (
            not isinstance(interval_seconds, (int, float))
            or not 0 < interval_seconds <= MAX_DELAY_SECONDS
        ):
            raise PluginCapabilityError("定时任务周期必须在 0–30 天之间。")
        if not isinstance(name, str) or len(name) > MAX_NAME_LENGTH:
            raise PluginCapabilityError("定时任务名称过长。")
        job_id = uuid.uuid4().hex
        job = _ScheduledJob(
            job_id=job_id,
            plugin_id=plugin_id,
            token=token,
            due=monotonic() + float(delay_seconds),
            interval=None if interval_seconds is None else float(interval_seconds),
            name=name,
        )
        with self._condition:
            self._jobs[job_id] = job
            heapq.heappush(self._heap, (job.due, job_id, job))
            self._condition.notify()
        return job_id

    def cancel(self, job_id: str, *, plugin_id: str | None = None) -> bool:
        """取消一个任务；不存在返回 False。"""
        with self._condition:
            job = self._jobs.get(job_id)
            if job is None or (plugin_id is not None and job.plugin_id != plugin_id):
                return False
            self._jobs.pop(job_id, None)
            job.canceled = True
            self._condition.notify()
            return True

    def cancel_plugin(self, plugin_id: str) -> int:
        """取消某个插件的全部任务。"""
        with self._condition:
            jobs = [job for job in self._jobs.values() if job.plugin_id == plugin_id]
            for job in jobs:
                job.canceled = True
                self._jobs.pop(job.job_id, None)
            self._condition.notify()
            return len(jobs)

    def _run(self) -> None:
        while True:
            job: _ScheduledJob[Token] | None = None
            with self._condition:
                while not self._stop:
                    self._discard_canceled()
                    if not self._heap:
                        self._condition.wait(timeout=1.0)
                        continue
                    due, _job_id, candidate = self._heap[0]
                    wait = due - monotonic()
                    if wait > 0:
                        self._condition.wait(timeout=min(wait, 1.0))
                        continue
                    heapq.heappop(self._heap)
                    if candidate.canceled:
                        continue
                    job = candidate
                    if candidate.interval is None:
                        self._jobs.pop(candidate.job_id, None)
                    else:
                        candidate.due = monotonic() + candidate.interval
                        heapq.heappush(
                            self._heap,
                            (candidate.due, candidate.job_id, candidate),
                        )
                    break
                if self._stop:
                    return
                callback = self._callback
            if job is not None and callback is not None:
                threading.Thread(
                    target=self._fire,
                    args=(callback, job),
                    name=f"aureus-plugin-callback-{job.plugin_id}",
                    daemon=True,
                ).start()

    def _discard_canceled(self) -> None:
        while self._heap and self._heap[0][2].canceled:
            heapq.heappop(self._heap)

    def _fire(self, callback: Callable[[str, Token], None], job: _ScheduledJob[Token]) -> None:
        try:
            callback(job.plugin_id, job.token)
        except Exception as error:
            logger.warning(
                "插件定时回调失败 plugin_id=%s job=%s error_type=%s",
                job.plugin_id,
                job.job_id,
                type(error).__name__,
            )
