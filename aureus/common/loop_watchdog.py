"""事件循环卡顿看门狗（D203 第 6 条）。

网页线程和核心线程各有一个事件循环。任一个被同步操作卡住时，维护者需要从日志里
看出卡了多久、卡在哪一行，而不是只看到「网页没反应」。这里用一个守护线程定期检查
事件循环里定时回调更新的时间戳：超过阈值就记录一次卡顿和该线程的调用栈，恢复时
再记录总时长。

调用栈只来自 `sys._current_frames()`，不包含局部变量，因此不会把聊天正文、用户 ID
或密钥写进日志。`stall_seconds == 0` 时不启动看门狗（配置里用它关闭）。
"""

import asyncio
import logging
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# 检查间隔：比最小阈值 0.1 秒还小，保证能看到接近阈值的卡顿。
CHECK_INTERVAL_SECONDS = 0.05


class LoopWatchdog:
    """监测一个事件循环是否长时间没有响应。

    Args:
        loop: 要监测的事件循环；应在循环所在线程调用 `start()`。
        name: 循环名，只用于日志（例如 "core"、"web"）。
        stall_seconds: 超过这么多秒没有执行定时回调就算卡顿；0 表示关闭。
        clock: 单调时钟，返回秒；测试可以注入假时钟。
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        *,
        name: str,
        stall_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._loop = loop
        self._name = name
        self._stall_seconds = stall_seconds
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop_thread_id = threading.get_ident()
        self._last_tick = clock()
        self._tick_handle: asyncio.TimerHandle | None = None
        self._stalled_at: float | None = None
        self._stall_logged = False

    def start(self) -> None:
        """开始监测；`stall_seconds` 为 0 时什么也不做。"""
        if self._stall_seconds <= 0 or self._thread is not None:
            return
        self._loop_thread_id = threading.get_ident()
        self._last_tick = self._clock()
        self._schedule_tick()
        self._thread = threading.Thread(
            target=self._watch,
            name=f"aureus-watchdog-{self._name}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """停止监测；可以重复调用。"""
        self._stop.set()
        self._cancel_tick()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=CHECK_INTERVAL_SECONDS * 4)

    def _schedule_tick(self) -> None:
        if self._stop.is_set():
            return
        self._tick_handle = self._loop.call_later(CHECK_INTERVAL_SECONDS, self._tick)

    def _tick(self) -> None:
        """在事件循环里更新最后一次响应时间，并安排下一次。"""
        self._last_tick = self._clock()
        self._schedule_tick()

    def _cancel_tick(self) -> None:
        handle, self._tick_handle = self._tick_handle, None
        if handle is not None:
            handle.cancel()

    def _watch(self) -> None:
        while not self._stop.wait(CHECK_INTERVAL_SECONDS):
            self._check()

    def _check(self) -> None:
        """检查一次；测试可以直接调用，避免依赖线程调度。"""
        if self._stall_seconds <= 0:
            return
        now = self._clock()
        silent_seconds = now - self._last_tick
        if silent_seconds > self._stall_seconds:
            if not self._stall_logged:
                self._stalled_at = self._last_tick
                self._stall_logged = True
                logger.warning(
                    "事件循环 %s 卡顿 %.2f 秒，当前调用栈：\n%s",
                    self._name,
                    silent_seconds,
                    self._current_stack(),
                )
            return
        if self._stall_logged:
            stalled_at = self._stalled_at if self._stalled_at is not None else self._last_tick
            self._stall_logged = False
            self._stalled_at = None
            logger.info(
                "事件循环 %s 已恢复，共卡顿 %.2f 秒",
                self._name,
                self._last_tick - stalled_at,
            )

    def _current_stack(self) -> str:
        """循环线程此刻的调用栈；线程已退出时说明拿不到。"""
        frame = sys._current_frames().get(self._loop_thread_id)
        if frame is None:
            return "（事件循环线程已退出）"
        return "".join(traceback.format_stack(frame))


@contextmanager
def watch_loop(
    loop: asyncio.AbstractEventLoop, *, name: str, stall_seconds: float
) -> Iterator[LoopWatchdog]:
    """在 with 块期间监测事件循环，退出时停掉看门狗。"""
    watchdog = LoopWatchdog(loop, name=name, stall_seconds=stall_seconds)
    watchdog.start()
    try:
        yield watchdog
    finally:
        watchdog.stop()
