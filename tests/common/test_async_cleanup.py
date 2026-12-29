"""验证已开始收尾在重复取消下仍完成，并保留 I/O 异常。"""

import asyncio

import pytest

from aureus.common.async_cleanup import wait_for_cleanup


@pytest.mark.asyncio
async def test_wait_for_cleanup_survives_repeated_cancellation() -> None:
    started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def cleanup() -> None:
        started.set()
        await release.wait()
        finished.set()

    task = asyncio.create_task(cleanup())
    waiter = asyncio.create_task(wait_for_cleanup(task))
    await started.wait()
    waiter.cancel("first")
    await asyncio.sleep(0)
    waiter.cancel("second")
    await asyncio.sleep(0)
    assert not waiter.done() and not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert finished.is_set() and task.done() and not task.cancelled()


@pytest.mark.asyncio
async def test_wait_for_cleanup_preserves_write_failure_after_cancellation() -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def cleanup() -> None:
        started.set()
        await release.wait()
        raise OSError("合成写入失败")

    task = asyncio.create_task(cleanup())
    waiter = asyncio.create_task(wait_for_cleanup(task))
    await started.wait()
    waiter.cancel("first")
    await asyncio.sleep(0)
    waiter.cancel("second")
    await asyncio.sleep(0)
    assert not waiter.done() and not task.done()
    release.set()
    with pytest.raises(BaseExceptionGroup) as caught:
        await waiter
    assert any(isinstance(error, asyncio.CancelledError) for error in caught.value.exceptions)
    assert any(isinstance(error, OSError) for error in caught.value.exceptions)
