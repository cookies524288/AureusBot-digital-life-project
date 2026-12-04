"""HTTP 与 WebSocket 反向代理：浏览器只看见 host，内部令牌只在回环使用。"""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Protocol

import httpx
from fastapi import Request, WebSocket
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.datastructures import Headers
from starlette.responses import Response
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

HOST_TOKEN_HEADER = "X-Aureus-Host-Token"

_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
_FORWARDED_HEADERS = frozenset({"x-forwarded-host", "x-forwarded-proto", "x-forwarded-for"})
_REQUEST_EXCLUDED = _HOP_BY_HOP | {HOST_TOKEN_HEADER.lower()} | _FORWARDED_HEADERS
_RESPONSE_EXCLUDED = _HOP_BY_HOP
_PROXY_TIMEOUT = httpx.Timeout(connect=5.0, read=300.0, write=300.0, pool=5.0)
_WS_CONNECT_TIMEOUT = 5.0


class _DiscardCookies(httpx.Cookies):
    """代理不保存 worker 的 Set-Cookie，浏览器 Cookie 只按请求逐次转发。"""

    def extract_cookies(self, response: httpx.Response) -> None:
        """忽略上游响应里的 Cookie，避免不同浏览器会话串用登录状态。"""


@dataclass(frozen=True)
class ProxyMetrics:
    """host 代理的累计请求数和耗时，不包含路径、查询串或请求体。"""

    requests: int
    failures: int
    total_ms: float
    max_ms: float

    @property
    def average_ms(self) -> float:
        """平均代理耗时；没有请求时为 0。"""
        return self.total_ms / self.requests if self.requests else 0.0

    def to_dict(self) -> dict[str, int | float]:
        """转成可直接放进健康接口的 JSON 字段。"""
        return {
            "requests": self.requests,
            "failures": self.failures,
            "average_ms": round(self.average_ms, 1),
            "max_ms": round(self.max_ms, 1),
        }


class WorkerEndpoint(Protocol):
    """代理只依赖监管器提供的地址、令牌和健康状态。"""

    @property
    def health(self) -> object:
        """当前 worker 健康快照。"""
        ...

    @property
    def worker_url(self) -> str | None:
        """Worker 的回环基地址。"""
        ...

    @property
    def token(self) -> str:
        """仅 host 与 worker 之间使用的内部令牌。"""
        ...


class WorkerProxy:
    """把 host 收到的 HTTP/WS 请求转发给 worker。"""

    def __init__(self, supervisor: WorkerEndpoint) -> None:
        self._supervisor = supervisor
        self._client = httpx.AsyncClient(
            timeout=_PROXY_TIMEOUT,
            follow_redirects=False,
            trust_env=False,
        )
        # httpx 的 cookies setter 会重新包成普通 Cookies；直接替换内部 jar，
        # 让每个浏览器的 Cookie 只来自当前请求，不跨会话串用。
        self._client._cookies = _DiscardCookies()
        self._metrics_lock = Lock()
        self._request_count = 0
        self._failure_count = 0
        self._total_seconds = 0.0
        self._max_seconds = 0.0

    @property
    def metrics(self) -> ProxyMetrics:
        """返回当前累计的代理指标快照。"""
        with self._metrics_lock:
            return ProxyMetrics(
                requests=self._request_count,
                failures=self._failure_count,
                total_ms=self._total_seconds * 1000.0,
                max_ms=self._max_seconds * 1000.0,
            )

    async def close(self) -> None:
        """关闭连接池。"""
        await self._client.aclose()

    async def http(self, request: Request) -> Response:
        """流式转发一个 HTTP 请求，并原样返回状态、头和响应体。"""
        started = monotonic()
        base = self._available_base()
        if base is None:
            self._record(started, failed=True)
            return _unavailable_response(self._supervisor.health)
        headers = _http_request_headers(request, self._supervisor.token)
        url = _worker_url(base, request)
        content = (
            _request_body(request) if request.method not in {"GET", "HEAD", "OPTIONS"} else None
        )
        upstream_request = self._client.build_request(
            request.method,
            url,
            headers=headers,
            content=content,
        )
        try:
            upstream = await self._client.send(upstream_request, stream=True)
        except httpx.TimeoutException:
            self._record(started, failed=True)
            return JSONResponse(
                {"detail": "核心响应超时，请求结果未确认。"},
                status_code=504,
            )
        except httpx.HTTPError:
            self._record(started, failed=True)
            return JSONResponse(
                {"detail": "核心连接已断开，正在等待重启。"},
                status_code=502,
            )

        async def body() -> AsyncIterator[bytes]:
            failed = upstream.status_code >= 500
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            except BaseException:
                failed = True
                raise
            finally:
                await upstream.aclose()
                self._record(started, failed=failed)

        response = StreamingResponse(body(), status_code=upstream.status_code)
        response.raw_headers = [
            (name.lower().encode("latin-1"), value.encode("latin-1"))
            for name, value in upstream.headers.multi_items()
            if name.lower() not in _RESPONSE_EXCLUDED
        ]
        return response

    def _record(self, started: float, *, failed: bool) -> None:
        elapsed = max(0.0, monotonic() - started)
        with self._metrics_lock:
            self._request_count += 1
            if failed:
                self._failure_count += 1
            self._total_seconds += elapsed
            self._max_seconds = max(self._max_seconds, elapsed)

    async def websocket(self, socket: WebSocket, *, upstream_path: str | None = None) -> None:
        """桥接浏览器与 worker 的 WebSocket，保留消息类型、子协议和关闭码。"""
        base = self._available_base(websocket=True)
        if base is None:
            await socket.close(code=1013, reason="核心正在启动或重启。")
            return
        headers = _websocket_request_headers(socket, self._supervisor.token)
        upstream_url = _worker_websocket_url(base, socket, upstream_path=upstream_path)
        try:
            upstream = await connect(
                upstream_url,
                additional_headers=headers,
                subprotocols=socket.scope.get("subprotocols") or None,
                open_timeout=_WS_CONNECT_TIMEOUT,
                ping_interval=20,
                ping_timeout=20,
                close_timeout=5,
                max_size=None,
                proxy=None,
            )
        except (InvalidStatus, OSError, TimeoutError):
            await socket.close(code=1011, reason="核心暂时不可连接。")
            return
        try:
            await socket.accept(subprotocol=upstream.subprotocol)
        except BaseException:
            await upstream.close()
            raise

        browser_to_worker = asyncio.create_task(
            _browser_to_worker(socket, upstream), name="aureus-host-ws-up"
        )
        worker_to_browser = asyncio.create_task(
            _worker_to_browser(upstream, socket), name="aureus-host-ws-down"
        )
        try:
            await asyncio.wait(
                {browser_to_worker, worker_to_browser},
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            browser_to_worker.cancel()
            worker_to_browser.cancel()
            await asyncio.gather(browser_to_worker, worker_to_browser, return_exceptions=True)
            await upstream.close()

    def _available_base(self, *, websocket: bool = False) -> str | None:
        health = self._supervisor.health
        state = getattr(health, "state", "failed")
        if state != "ready":
            return None
        base = self._supervisor.worker_url
        if base is None:
            return None
        if websocket:
            return base.replace("http://", "ws://", 1)
        return base


def _worker_url(base: str, request: Request) -> str:
    raw_path = request.scope.get("raw_path")
    path = raw_path.decode("latin-1") if isinstance(raw_path, bytes) else request.url.path
    query = request.scope.get("query_string", b"").decode("latin-1")
    return f"{base}{path}" + (f"?{query}" if query else "")


def _worker_websocket_url(
    base: str,
    socket: WebSocket,
    *,
    upstream_path: str | None = None,
) -> str:
    raw_path = socket.scope.get("raw_path")
    path = upstream_path or (
        raw_path.decode("latin-1") if isinstance(raw_path, bytes) else socket.url.path
    )
    query = socket.scope.get("query_string", b"").decode("latin-1")
    return f"{base}{path}" + (f"?{query}" if query else "")


async def _request_body(request: Request) -> AsyncIterator[bytes]:
    async for chunk in request.stream():
        if chunk:
            yield chunk


def _http_request_headers(request: Request, token: str) -> list[tuple[str, str]]:
    headers = [
        (name, value)
        for name, value in request.headers.items()
        if name.lower() not in _REQUEST_EXCLUDED
    ]
    client_host = request.client.host if request.client else ""
    headers.extend(_forwarding_headers(request.headers, client_host))
    headers.append((HOST_TOKEN_HEADER, token))
    return headers


def _websocket_request_headers(socket: WebSocket, token: str) -> list[tuple[str, str]]:
    """浏览器握手的转发头。

    `Host` 不转发：websockets 会用上游地址生成 Host，再追加一个同名头会变成重复 Host。
    worker 用代理写入的 `X-Forwarded-Host` 核对浏览器来源，所以这里保留 `Origin`。
    """
    headers = []
    for name in ("origin", "cookie", "user-agent"):
        value = socket.headers.get(name)
        if value is not None:
            headers.append((name, value))
    headers.extend(_forwarding_headers(socket.headers, socket.client.host if socket.client else ""))
    headers.append((HOST_TOKEN_HEADER, token))
    return headers


def _forwarding_headers(headers: Headers, client_host: str) -> Iterable[tuple[str, str]]:
    if headers.get("host"):
        yield ("X-Forwarded-Host", headers["host"])
    if headers.get("origin"):
        yield ("X-Forwarded-Proto", headers["origin"].split(":", 1)[0])
    if client_host:
        # 覆盖浏览器自带的同名头，worker 只信任 host 写入的来源地址。
        yield ("X-Forwarded-For", client_host)


async def _browser_to_worker(socket: WebSocket, upstream: ClientConnection) -> None:
    while True:
        message = await socket.receive()
        if message["type"] == "websocket.disconnect":
            await upstream.close(
                code=int(message.get("code", 1000)),
                reason=str(message.get("reason", ""))[:120],
            )
            return
        text = message.get("text")
        if text is not None:
            await upstream.send(text)
            continue
        data = message.get("bytes")
        if data is not None:
            await upstream.send(data)


async def _worker_to_browser(upstream: ClientConnection, socket: WebSocket) -> None:
    try:
        async for message in upstream:
            if isinstance(message, str):
                await socket.send_text(message)
            else:
                await socket.send_bytes(message)
    except ConnectionClosed:
        pass
    finally:
        code = upstream.close_code or 1000
        reason = upstream.close_reason or ""
        with contextlib.suppress(RuntimeError):
            await socket.close(code=code, reason=reason)


def _unavailable_response(health: object) -> JSONResponse:
    state = getattr(health, "state", "failed")
    error = getattr(health, "error", None)
    if state == "starting":
        detail = "核心正在启动，请稍候。"
    elif state == "restarting":
        detail = "核心正在重启，请稍候。"
    elif state == "stopped":
        detail = "核心已停止。"
    else:
        detail = error or "核心暂时不可用，请查看启动页。"
    return JSONResponse({"detail": detail}, status_code=503)
