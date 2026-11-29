"""事件循环卡顿看门狗（D203 第 6 条）：记录卡顿时长和调用栈，0 关闭。"""

import asyncio
import logging
import threading
import time
from collections.abc import Iterator

import pytest

from aureus.common.loop_watchdog import LoopWatchdog


@pytest.fixture
def loop_thread() -> Iterator[tuple[asyncio.AbstractEventLoop, threading.Thread]]:
    """在后台线程里跑一个真实事件循环。"""
    loop = asyncio.new_event_loop()
    running = threading.Event()

    def serve() -> None:
        asyncio.set_event_loop(loop)
        running.set()
        loop.run_forever()

    thread = threading.Thread(target=serve, name="synthetic-loop")
    thread.start()
    assert running.wait(timeout=5)
    try:
        yield loop, thread
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)
        loop.close()


def test_loop_watchdog_logs_stall_with_stack(
    loop_thread: tuple[asyncio.AbstractEventLoop, threading.Thread],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    loop, _thread = loop_thread
    watchdog = LoopWatchdog(loop, name="synthetic", stall_seconds=0.05)
    blocked = threading.Event()

    def block_the_loop() -> None:
        chat_text = "这句聊天正文不应出现在日志里"
        assert chat_text
        blocked.set()
        time.sleep(0.3)

    loop.call_soon_threadsafe(watchdog.start)
    loop.call_soon_threadsafe(block_the_loop)
    assert blocked.wait(timeout=5)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(
        "卡顿" in record.message for record in caplog.records
    ):
        time.sleep(0.01)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(
        "已恢复" in record.message for record in caplog.records
    ):
        time.sleep(0.01)
    loop.call_soon_threadsafe(watchdog.stop)

    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert any("事件循环 synthetic 卡顿" in record.getMessage() for record in warnings)
    stack = "".join(record.getMessage() for record in warnings)
    assert "block_the_loop" in stack
    assert "这句聊天正文不应出现在日志里" not in stack
    assert any(
        "已恢复" in record.getMessage()
        for record in caplog.records
        if record.levelno == logging.INFO
    )


def test_loop_watchdog_disabled_when_zero(
    loop_thread: tuple[asyncio.AbstractEventLoop, threading.Thread],
    caplog: pytest.LogCaptureFixture,
) -> None:
    loop, _thread = loop_thread
    now = 100.0

    def clock() -> float:
        return now

    watchdog = LoopWatchdog(loop, name="disabled", stall_seconds=0, clock=clock)
    watchdog.start()
    now = 1000.0
    watchdog._check()
    watchdog.stop()

    assert watchdog._thread is None
    assert not caplog.records
