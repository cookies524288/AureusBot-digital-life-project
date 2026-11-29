"""CoreBridge 的跨线程语义（D203）：返回、超时区分、核心关闭、取消传播。"""

import asyncio
import logging
import threading
import time
from collections.abc import Iterator

import pytest

from aureus.web.core_bridge import (
    CoreBridge,
    CoreBusy,
    CoreNotRunning,
    CoreTimeout,
    SameLoopBridge,
)

pytestmark = pytest.mark.asyncio


class CoreLoop:
    """在后台线程里跑一个真实的核心事件循环。"""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.running = threading.Event()
        self.thread = threading.Thread(target=self._run, name="synthetic-core")

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.running.set()
        self.loop.run_forever()

    def start(self) -> "CoreLoop":
        self.thread.start()
        assert self.running.wait(timeout=5)
        return self

    def close(self) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        if not self.loop.is_closed():
            self.loop.close()


@pytest.fixture
def core_loop() -> Iterator[CoreLoop]:
    loop = CoreLoop().start()
    try:
        yield loop
    finally:
        loop.close()


async def test_call_and_run_return_results(core_loop: CoreLoop) -> None:
    bridge = CoreBridge(core_loop.loop)

    async def add(left: int, right: int) -> int:
        return left + right

    assert await bridge.call(lambda: add(2, 3), name="math.add") == 5
    state = {"value": "核心循环里的状态"}
    assert await bridge.run(lambda: state["value"], name="state.read") == "核心循环里的状态"


async def test_core_blocked_before_start_raises_busy(core_loop: CoreLoop) -> None:
    bridge = CoreBridge(core_loop.loop)
    blocked = threading.Event()

    def block() -> None:
        blocked.set()
        time.sleep(0.4)

    core_loop.loop.call_soon_threadsafe(block)
    assert blocked.wait(timeout=5)

    async def work() -> str:
        return "too late"

    with pytest.raises(CoreBusy):
        await bridge.call(work, timeout=0.05, name="test.busy")
    # 让核心循环跑完那次人为阻塞并处理取消，避免测试结束时回收未执行的协程。
    await asyncio.sleep(0.5)


async def test_core_started_then_blocked_raises_timeout(
    core_loop: CoreLoop, caplog: pytest.LogCaptureFixture
) -> None:
    bridge = CoreBridge(core_loop.loop)
    started = threading.Event()

    async def slow() -> str:
        started.set()
        await asyncio.sleep(5)
        return "never"

    caplog.set_level(logging.WARNING)
    with pytest.raises(CoreTimeout):
        await bridge.call(slow, timeout=0.1, name="test.timeout")
    assert started.is_set()
    assert any("test.timeout" in record.getMessage() for record in caplog.records)


async def test_core_loop_closed_errors(core_loop: CoreLoop) -> None:
    bridge = CoreBridge(core_loop.loop)
    core_loop.close()

    async def work() -> str:
        return "never"

    with pytest.raises(CoreNotRunning):
        await bridge.call(work, name="test.closed")


async def test_bridge_cancel_propagates(core_loop: CoreLoop) -> None:
    bridge = CoreBridge(core_loop.loop)
    started = threading.Event()
    cancelled = threading.Event()

    async def waiting() -> None:
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    task = asyncio.create_task(bridge.call(waiting, timeout=5, name="test.cancel"))
    assert await asyncio.to_thread(started.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(cancelled.wait, 5)


async def test_same_loop_bridge_is_direct() -> None:
    bridge = SameLoopBridge()

    async def value() -> int:
        return 7

    assert await bridge.call(value, name="same.call") == 7
    assert await bridge.run(lambda: 8, name="same.run") == 8
    assert bridge.run_sync(lambda: 9, name="same.run_sync") == 9
