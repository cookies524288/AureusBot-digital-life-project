"""后台任务调度器：有限 worker、租约、取消和关停（3.144）。"""

import asyncio
import sqlite3
from collections.abc import Callable
from threading import Event, Lock, Thread
from time import monotonic, sleep
from uuid import uuid4

from loguru import logger

from aureus.common import Clock

from .jobs import Job, JobQueue

DEFAULT_WORKER_COUNT = 2
DEFAULT_POLL_SECONDS = 0.1
DEFAULT_LEASE_SECONDS = 30.0
DEFAULT_REFRESH_INTERVAL_SECONDS = 15 * 60

JobHandler = Callable[[Job, "CancellationToken"], object]


class CancellationToken:
    """运行中任务的协作取消信号。"""

    def __init__(self) -> None:
        self._cancelled = Event()

    def cancel(self) -> None:
        """请求取消。"""
        self._cancelled.set()

    def is_cancelled(self) -> bool:
        """是否已经请求取消。"""
        return self._cancelled.is_set()

    def raise_if_cancelled(self) -> None:
        """在可安全中止的位置抛出取消异常。"""
        if self.is_cancelled():
            raise JobCancelledError("后台任务已取消")


class JobCancelledError(RuntimeError):
    """处理函数协作取消时抛出的异常。"""


class BackgroundScheduler:
    """在独立线程的事件循环里领取和执行任务。

    独立线程让调度器不依赖心跳或网页线程，也不会在心跳循环里做同步数据库操作。
    ``stop`` 只停止领取新任务；正在运行的处理函数会完成，未完成任务留在 queued，
    下次启动由租约恢复或直接领取。
    """

    def __init__(
        self,
        jobs: JobQueue,
        clock: Clock,
        *,
        worker_count: int = DEFAULT_WORKER_COUNT,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        refresh_interval_seconds: float = DEFAULT_REFRESH_INTERVAL_SECONDS,
        owner: str | None = None,
    ) -> None:
        if worker_count < 1:
            raise ValueError("后台 worker 数量至少为 1")
        if poll_seconds <= 0:
            raise ValueError("后台领取轮询间隔必须大于 0")
        if lease_seconds <= 0:
            raise ValueError("后台任务租约必须大于 0")
        if refresh_interval_seconds <= 0:
            raise ValueError("后台周期刷新间隔必须大于 0")
        self._jobs = jobs
        self._clock = clock
        self._worker_count = worker_count
        self._poll_seconds = poll_seconds
        self._lease_seconds = lease_seconds
        self._refresh_interval_seconds = refresh_interval_seconds
        self._owner = owner or f"background-{uuid4().hex}"
        self._handlers: dict[str, JobHandler] = {}
        self._thread: Thread | None = None
        self._stop_requested = Event()
        self._ready = Event()
        self._error: BaseException | None = None
        self._tokens: dict[int, CancellationToken] = {}
        self._tokens_lock = Lock()
        self._initial: Callable[[], None] | None = None
        self._periodic: Callable[[], None] | None = None
        self._after_job: Callable[[], None] | None = None

    @property
    def owner(self) -> str:
        """当前调度器的租约所有者。"""
        return self._owner

    @property
    def jobs(self) -> JobQueue:
        """调度器使用的持久化任务队列。"""
        return self._jobs

    @property
    def started(self) -> bool:
        """调度线程是否仍在运行。"""
        return self._thread is not None and self._thread.is_alive()

    @property
    def error(self) -> BaseException | None:
        """调度线程在就绪后异常退出时的原始异常。"""
        return self._error

    def register_handler(self, kind: str, handler: JobHandler) -> None:
        """登记任务类型对应的同步处理函数。"""
        if not kind.strip():
            raise ValueError("任务类型不能为空")
        if kind in self._handlers:
            raise ValueError(f"任务类型 {kind!r} 已经登记")
        self._handlers[kind] = handler

    def start(
        self,
        *,
        initial: Callable[[], None] | None = None,
        periodic: Callable[[], None] | None = None,
        after_job: Callable[[], None] | None = None,
    ) -> None:
        """启动调度线程；initial 在开始领取前执行一次。"""
        if self._thread is not None:
            raise RuntimeError("后台调度器已经启动过")
        self._initial = initial
        self._periodic = periodic
        self._after_job = after_job
        self._thread = Thread(target=self._run, name="aureus-background", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=10):
            raise RuntimeError("后台调度器没有在限定时间内启动")
        if self._error is not None:
            raise RuntimeError("后台调度器启动失败") from self._error

    def stop(self, timeout: float | None = None) -> bool:
        """停止领取新任务并等待运行中的任务结束；超时返回 False。"""
        thread = self._thread
        if thread is None:
            return True
        self._stop_requested.set()
        thread.join(timeout)
        return not thread.is_alive()

    def cancel(self, job_id: int) -> None:
        """取消 queued 任务，或给 running 任务发协作取消信号。"""
        with self._tokens_lock:
            token = self._tokens.get(job_id)
            if token is not None:
                token.cancel()
            else:
                self._jobs.cancel(job_id)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """等待队列中没有 queued/running 任务。"""
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            counts = self._jobs.counts()
            if counts["queued"] == 0 and counts["running"] == 0:
                return True
            sleep(0.02)
        return False

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self._main())
        except BaseException as error:
            self._error = error
            logger.exception("后台调度线程异常退出 role=worker error_type={}", type(error).__name__)
        finally:
            self._ready.set()
            try:
                # 取消 to_thread 的等待并不能停掉同步回调；关闭存储前必须等回调退出。
                loop.run_until_complete(loop.shutdown_default_executor())
            finally:
                loop.close()

    async def _main(self) -> None:
        await asyncio.to_thread(self._jobs.recover, self._clock.now().timestamp())
        if self._initial is not None:
            await asyncio.to_thread(self._initial)
        workers = [
            asyncio.create_task(self._worker(index), name=f"aureus-background-{index}")
            for index in range(self._worker_count)
        ]
        periodic = (
            asyncio.create_task(self._periodic_loop(), name="aureus-background-periodic")
            if self._periodic is not None
            else None
        )
        flusher = (
            asyncio.create_task(self._flush_loop(), name="aureus-background-flush")
            if self._after_job is not None
            else None
        )
        self._ready.set()
        try:
            await asyncio.gather(*workers)
        except BaseException as error:
            # Health must turn red even while another worker drains a blocking callback.
            self._error = error
            self._stop_requested.set()
            raise
        finally:
            helpers = [task for task in (periodic, flusher) if task is not None]
            for task in helpers:
                task.cancel()
            await asyncio.gather(*helpers, *workers, return_exceptions=True)

    async def _worker(self, index: int) -> None:
        while not self._stop_requested.is_set():
            claimed = await asyncio.to_thread(self._claim_job)
            if claimed is None:
                await asyncio.sleep(self._poll_seconds)
                continue
            job, token = claimed
            try:
                await self._run_job(job, token)
            finally:
                with self._tokens_lock:
                    if self._tokens.get(job.id) is token:
                        del self._tokens[job.id]

    def _claim_job(self) -> tuple[Job, CancellationToken] | None:
        # 取消方必须看到已登记的信号，或在领取前把任务从队列移除。
        with self._tokens_lock:
            if self._stop_requested.is_set():
                return None
            job = self._jobs.claim(
                self._owner,
                self._clock.now().timestamp(),
                self._lease_seconds,
            )
            if job is None:
                return None
            token = CancellationToken()
            self._tokens[job.id] = token
            return job, token

    async def _periodic_loop(self) -> None:
        assert self._periodic is not None
        while not self._stop_requested.is_set():
            await asyncio.sleep(self._refresh_interval_seconds)
            if self._stop_requested.is_set():
                return
            try:
                await asyncio.to_thread(self._periodic)
            except Exception as error:
                logger.warning("后台周期刷新失败 role=worker error_type={}", type(error).__name__)

    async def _flush_loop(self) -> None:
        while not self._stop_requested.is_set():
            await asyncio.sleep(self._poll_seconds)
            await self._after_job_done()

    async def _run_job(self, job: Job, token: CancellationToken) -> None:
        if token.is_cancelled():
            await self._cancel_claim(job)
            await self._after_job_done()
            return
        handler = self._handlers.get(job.kind)
        if handler is None:
            if await asyncio.to_thread(
                self._jobs.fail,
                job,
                error=f"未知任务类型：{job.kind}",
                retry=False,
            ):
                logger.warning(
                    "后台任务失败 role=worker id={} kind={} error_type=未知任务类型",
                    job.id,
                    job.kind,
                )
            await self._after_job_done()
            return
        renewal = asyncio.create_task(
            self._renew_lease(job, token), name=f"aureus-background-lease-{job.id}"
        )
        started = monotonic()
        logger.info(
            "后台任务开始 role=worker id={} kind={} owner={}",
            job.id,
            job.kind,
            self._owner,
        )
        try:
            try:
                result = await asyncio.to_thread(handler, job, token)
            except Exception as error:
                if token.is_cancelled():
                    await self._cancel_claim(job)
                    return
                retry = _is_retryable(error)
                if await asyncio.to_thread(
                    self._jobs.fail, job, error=f"{type(error).__name__}: {error}", retry=retry
                ):
                    logger.warning(
                        "后台任务失败 role=worker id={} kind={} elapsed_ms={} "
                        "error_type={} retry={}",
                        job.id,
                        job.kind,
                        int((monotonic() - started) * 1000),
                        type(error).__name__,
                        retry,
                    )
                return
            if token.is_cancelled():
                await self._cancel_claim(job)
            elif await asyncio.to_thread(
                self._jobs.complete, job, result=result if isinstance(result, dict) else None
            ):
                logger.info(
                    "后台任务完成 role=worker id={} kind={} elapsed_ms={}",
                    job.id,
                    job.kind,
                    int((monotonic() - started) * 1000),
                )
        finally:
            renewal.cancel()
            await asyncio.gather(renewal, return_exceptions=True)
            await self._after_job_done()

    async def _cancel_claim(self, job: Job) -> None:
        if await asyncio.to_thread(self._jobs.cancel, job):
            logger.info("后台任务取消 role=worker id={} kind={}", job.id, job.kind)

    async def _renew_lease(self, job: Job, token: CancellationToken) -> None:
        interval = max(0.5, self._lease_seconds / 3)
        while not self._stop_requested.is_set():
            await asyncio.sleep(interval)
            if self._stop_requested.is_set():
                return
            try:
                renewed = await asyncio.to_thread(
                    self._jobs.renew,
                    job,
                    self._clock.now().timestamp(),
                    self._lease_seconds,
                )
            except Exception as error:
                logger.warning(
                    "后台任务续租失败 role=worker id={} error_type={}",
                    job.id,
                    type(error).__name__,
                )
                return
            if not renewed:
                token.cancel()
                return

    async def _after_job_done(self) -> None:
        if self._after_job is None:
            return
        try:
            await asyncio.to_thread(self._after_job)
        except Exception as error:
            logger.warning("后台任务收尾失败 role=worker error_type={}", type(error).__name__)


def _is_retryable(error: BaseException) -> bool:
    if isinstance(error, OSError):
        return True
    if isinstance(error, sqlite3.OperationalError):
        message = str(error).lower()
        return "locked" in message or "busy" in message
    return False
