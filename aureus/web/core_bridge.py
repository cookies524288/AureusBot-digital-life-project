"""网页线程调用核心循环的唯一入口（D203）。

网页服务跑在自己的线程和事件循环里；心跳、器官网关、QQ 连接等核心对象只属于核心
循环。网页要读核心内存状态或让核心做事时，把协程投到核心循环执行，再在网页循环上
等结果：

- 核心循环没在运行：立刻报 `CoreNotRunning`，不在网页循环里退回直接调用（D78）。
- 超时且协程还没开始（核心循环被别的事卡住）：报 `CoreBusy`，可以重试。
- 超时但协程已经开始：报 `CoreTimeout`，结果未知，不能当失败重试。
- 调用方取消（浏览器断开、切页）：取消同步传到核心侧任务；已经发出的动作不撤回。

`SameLoopBridge` 是测试和过渡用的同循环实现，生产装配禁止使用；它让单接口测试
不必为每个 create_app 起两个循环。
"""

import asyncio
import concurrent.futures
import logging
import threading
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

# 核心桥自身默认 10 秒；长操作（模型测速等）显式传入自己的超时。前端不再有同名默认超时（D213）。
DEFAULT_TIMEOUT_SECONDS = 10.0


class BridgeError(Exception):
    """过桥失败；子类对应不同的 HTTP 状态。"""


class CoreNotRunning(BridgeError):  # noqa: N818 —— 任务单 D203 的固定接口名
    """核心循环没有运行或已经关闭。"""


class CoreBusy(BridgeError):  # noqa: N818 —— 任务单 D203 的固定接口名
    """核心循环超时前没有开始执行这个协程；可以稍后重试。"""


class CoreTimeout(BridgeError):  # noqa: N818 —— 任务单 D203 的固定接口名
    """核心已经开始执行，但网页没等到结果；结果未知。"""


class Bridge(Protocol):
    """网页路由依赖的最小接口；测试用同循环实现。"""

    async def call(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """在核心循环上执行 factory() 返回的协程，并在当前循环等待结果。"""
        ...

    async def run(
        self,
        function: Callable[[], T],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """在核心循环上执行同步函数（读核心内存状态或同步改状态）。"""
        ...

    def call_sync(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """同步路由（Starlette 工作线程）用的版本，语义同 call。"""
        ...

    def run_sync(
        self,
        function: Callable[[], T],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """同步路由（Starlette 工作线程）用的版本，语义同 run。"""
        ...

    def add_bind_listener(self, listener: Callable[[asyncio.AbstractEventLoop], None]) -> None:
        """核心循环登记后通知一次；同循环实现直接忽略。"""
        ...


class CoreBridge:
    """跨线程实现：把协程投到核心循环，在网页循环上等待。"""

    def __init__(
        self,
        core_loop: asyncio.AbstractEventLoop | None = None,
        *,
        default_timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._core_loop = core_loop
        self._default_timeout = default_timeout
        self._bind_listeners: list[Callable[[asyncio.AbstractEventLoop], None]] = []
        self._bind_lock = threading.Lock()

    @property
    def core_loop(self) -> asyncio.AbstractEventLoop | None:
        """已登记的核心循环；还没有登记时是 None。"""
        return self._core_loop

    def bind_core_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """登记核心循环；启动器在 asyncio.run 开始后调用（D203）。

        已经登记同一个循环时什么也不做；换成另一个循环会报错，避免悄无声息地
        把请求投到已经关闭的旧循环。
        """
        with self._bind_lock:
            if self._core_loop is not None:
                if self._core_loop is loop:
                    return
                raise RuntimeError("核心循环已经登记过，不能换成另一个循环")
            self._core_loop = loop
            listeners = list(self._bind_listeners)
        for listener in listeners:
            listener(loop)

    def add_bind_listener(self, listener: Callable[[asyncio.AbstractEventLoop], None]) -> None:
        """核心循环登记后通知一次；已经登记过就立即通知。"""
        with self._bind_lock:
            loop = self._core_loop
            if loop is None:
                self._bind_listeners.append(listener)
                return
        listener(loop)

    async def call(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """在核心循环上执行 factory() 返回的协程，并在网页循环上等待结果。"""
        future, started = self._submit(factory, name)
        try:
            return await self._wait(future, started, timeout, name)
        except asyncio.CancelledError:
            # 网页方取消了（浏览器断开、切页）：取消要传到核心侧任务。
            future.cancel()
            raise

    async def run(
        self,
        function: Callable[[], T],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """在核心循环上执行同步函数（读核心内存状态或同步改状态）。"""

        async def invoke() -> T:
            return function()

        return await self.call(invoke, timeout=timeout, name=name)

    def call_sync(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """同步路由（Starlette 工作线程）用的版本，语义同 call。"""
        future, started = self._submit(factory, name)
        try:
            return future.result(self._timeout(timeout))
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise self._timeout_error(started, name) from None
        except concurrent.futures.CancelledError:
            raise CoreNotRunning(f"核心循环已关闭，{name} 没有执行") from None

    def run_sync(
        self,
        function: Callable[[], T],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """同步路由（Starlette 工作线程）用的版本，语义同 run。"""

        async def invoke() -> T:
            return function()

        return self.call_sync(invoke, timeout=timeout, name=name)

    def _require_loop(self) -> asyncio.AbstractEventLoop:
        loop = self._core_loop
        if loop is None or loop.is_closed() or not loop.is_running():
            raise CoreNotRunning("核心循环没有运行，请求没有执行")
        return loop

    def _submit(
        self, factory: Callable[[], Awaitable[T]], name: str
    ) -> tuple[concurrent.futures.Future[T], threading.Event]:
        loop = self._require_loop()
        started = threading.Event()

        async def invoke() -> T:
            # 协程真正开始时才设置；核心循环被卡住时它仍是未开始。
            started.set()
            return await factory()

        try:
            future = asyncio.run_coroutine_threadsafe(invoke(), loop)
        except RuntimeError as error:
            raise CoreNotRunning(f"核心循环已关闭，{name} 没有执行") from error
        return future, started

    def _timeout(self, timeout: float | None) -> float:
        return self._default_timeout if timeout is None else timeout

    async def _wait(
        self,
        future: concurrent.futures.Future[T],
        started: threading.Event,
        timeout: float | None,
        name: str,
    ) -> T:
        wrapped = asyncio.wrap_future(future)
        try:
            return await asyncio.wait_for(wrapped, self._timeout(timeout))
        except TimeoutError:
            # 刚好在超时瞬间完成：结果已经拿到，按成功返回。
            if future.done() and not future.cancelled():
                return future.result()
            error = self._timeout_error(started, name)
            future.cancel()
            raise error from None

    def _timeout_error(self, started: threading.Event, name: str) -> BridgeError:
        if started.is_set():
            logger.warning("核心桥 %s 已开始执行但等待超时，结果未确认", name)
            return CoreTimeout(f"{name} 已提交，结果未确认")
        logger.warning("核心桥 %s 在核心循环开始前超时，未执行", name)
        return CoreBusy(f"{name} 核心正忙，未开始执行")


class SameLoopBridge:
    """同循环实现：直接在当前循环执行，只给测试和过渡期用（生产装配禁止）。"""

    async def call(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """在当前循环直接执行协程。"""
        return await factory()

    async def run(
        self,
        function: Callable[[], T],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """在当前循环直接执行同步函数。"""
        return function()

    def call_sync(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """同步路由里的版本：工作线程没有运行中的循环，临时开一个。"""

        async def invoke() -> T:
            return await factory()

        return asyncio.run(invoke())

    def run_sync(
        self,
        function: Callable[[], T],
        *,
        timeout: float | None = None,
        name: str,
    ) -> T:
        """同步路由里的版本：直接调用。"""
        return function()

    def add_bind_listener(self, listener: Callable[[asyncio.AbstractEventLoop], None]) -> None:
        """同循环测试没有「核心循环登记」这一步，保持时间线原来的派发方式。"""
