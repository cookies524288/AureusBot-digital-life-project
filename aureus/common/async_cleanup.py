"""异步收尾时保留运行错误和收尾错误。"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager


@asynccontextmanager
async def finish_after(finish: Callable[[], Awaitable[None]] | None) -> AsyncIterator[None]:
    """无论运行成功还是失败都收尾；两者都出错时保留两个异常。"""
    try:
        yield
    except BaseException as error:
        if finish is not None:
            try:
                await finish()
            except BaseException as close_error:
                raise BaseExceptionGroup("运行和收尾均出错", [error, close_error]) from None
        raise
    else:
        if finish is not None:
            await finish()


async def wait_for_cleanup[T](task: asyncio.Task[T]) -> T:
    """取消等待方时仍等已经开始的有界收尾，并保留收尾自己的异常。"""
    cancellation: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if task.cancelled():
                raise
            if cancellation is None:
                cancellation = error
        except BaseException as error:
            if cancellation is not None:
                raise BaseExceptionGroup(
                    "等待收尾时取消且收尾失败", [cancellation, error]
                ) from None
            raise
    try:
        result = task.result()
    except BaseException as error:
        if cancellation is not None:
            raise BaseExceptionGroup("等待收尾时取消且收尾失败", [cancellation, error]) from None
        raise
    if cancellation is not None:
        raise cancellation
    return result
