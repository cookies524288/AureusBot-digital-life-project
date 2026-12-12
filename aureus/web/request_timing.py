"""记录慢网页请求的耗时；只写方法、路由模板、状态码和毫秒数（D207）。

直接实现 ASGI 中间件，而不是 `BaseHTTPMiddleware`：后者会把流式响应先缓冲起来，
下载和 SSE 会因此变慢。计时用单调时钟，只量时长、不是"现在几点"，与 `sqlite.py`
的写事务日志一致（D26）；测试注入假单调时钟。
"""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

# 超过 1 秒记 WARNING、超过 5 秒记 ERROR；阈值是观测工具的一部分，不进配置（D207）。
SLOW_REQUEST_WARNING_SECONDS = 1.0
SLOW_REQUEST_ERROR_SECONDS = 5.0
UNMATCHED_ROUTE = "<unmatched>"
_MILLISECONDS_PER_SECOND = 1000.0


@contextmanager
def request_stage(scope: Scope, name: str) -> Iterator[None]:
    """将固定阶段名的耗时附在本次慢请求记录，使用中间件的单调时钟。"""
    clock = scope.get("aureus_timing_clock")
    if clock is None:
        yield
        return
    started = clock()
    stages = scope.setdefault("aureus_timing_stages", {})
    stages[name] = (started, None)
    try:
        yield
    finally:
        stages[name] = (started, clock())


class RequestTimingMiddleware:
    """记录超过阈值的网页请求耗时；只记方法、路由模板、状态码和毫秒数（D207）。"""

    def __init__(self, app: ASGIApp, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.app = app
        self._clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """只计时 HTTP 请求；WebSocket 和其他连接原样放行。"""
        if scope["type"] != "http":
            # WebSocket 本来就长时间存活，计时没有意义。
            await self.app(scope, receive, send)
            return

        scope["aureus_timing_clock"] = self._clock
        started = self._clock()
        status: str | None = None

        async def send_with_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = str(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        except ClientDisconnect:
            if status is None:
                status = "disconnected"
            raise
        except BaseException:
            # 500 只在还没发出去头的时候记；已经发出的状态码以实际发出的为准。
            if status is None:
                status = "500"
            raise
        finally:
            if status is None:
                status = "disconnected"
            self._record(scope, status, started, self._clock())

    def _record(self, scope: Scope, status: str, started: float, finished: float) -> None:
        """按耗时决定级别；快请求不占日志。"""
        duration = finished - started
        if duration >= SLOW_REQUEST_ERROR_SECONDS:
            level = logging.ERROR
        elif duration >= SLOW_REQUEST_WARNING_SECONDS:
            level = logging.WARNING
        else:
            return
        route = scope.get("route")
        template = getattr(route, "path", None) or UNMATCHED_ROUTE
        # 过桥超时后，核心线程仍可能在退出阶段时补写耗时。
        stages = {
            name: (finished if end is None else min(end, finished)) - begin
            for name, (begin, end) in scope.get("aureus_timing_stages", {}).copy().items()
            if begin <= finished
        }
        logger.log(
            level,
            "网页请求耗时 method=%s route=%s status=%s duration_ms=%.1f%s",
            scope.get("method", ""),
            template,
            status,
            duration * _MILLISECONDS_PER_SECOND,
            "".join(
                f" {name}_ms={seconds * _MILLISECONDS_PER_SECOND:.1f}"
                for name, seconds in stages.items()
            ),
        )
