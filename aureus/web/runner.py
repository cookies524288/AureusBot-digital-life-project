"""网页服务的启动和停止：在专用线程、独立事件循环里运行（路线图 1.10，D203）。

心跳和核心对象留在主（核心）循环；网页线程只跑 uvicorn 和网页循环。关停顺序是
先停网页线程并确认结束，再收尾核心；重启时同样每轮新建一个网页线程。

uvicorn 默认会接管 Ctrl+C 和终止信号，还会重设日志配置：这里都关掉。
信号由 aureus chat 处理（先让心跳写完 shut_down 再退出），日志仍走项目自己的设置。
"""

import asyncio
import contextlib
import hashlib
import logging
import os
import socket
import sys
from collections.abc import Callable, Generator
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path
from threading import Event, Thread

import uvicorn
from fastapi import FastAPI
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.protocol import State

from aureus.common import ConfigError, LoopWatchdog, WebConfig
from aureus.core.crash_report import loop_exception_handler, mark_crash_task

from .core_bridge import CoreBridge

logger = logging.getLogger(__name__)

# 默认只监听本机；allow_remote 打开后监听所有网卡，局域网里的手机才连得上（D53 第 5 条）。
LOOPBACK_HOST = "127.0.0.1"
ALL_INTERFACES_HOST = "0.0.0.0"
_PORT_BYTES = 2
_PID_BYTES = 4
# 重启或退出时，旧内核要尽快释放单实例锁和端口。挂住的请求最多再等这么久，
# 之后由 uvicorn 取消，不能让旧进程一直占着锁（3.49）。
_GRACEFUL_SHUTDOWN_SECONDS = 10
# uvicorn 的优雅关闭最多 10 秒；join 再留 5 秒给线程退出和日志收尾。
STOP_JOIN_SECONDS = _GRACEFUL_SHUTDOWN_SECONDS + 5


def _address_name(home: Path) -> str:
    canonical_home = os.path.normcase(str(home.resolve()))
    return "AureusWeb_" + hashlib.sha256(os.fsencode(canonical_home)).hexdigest()


def running_web_url(home: Path) -> str | None:
    """读取同一数据根目录正在监听的 Windows 网页地址。"""
    instance = running_web_instance(home)
    return instance[0] if instance is not None else None


def running_web_instance(home: Path) -> tuple[str, int] | None:
    """读取网页地址和稳定拥有该服务的启动进程号。"""
    if sys.platform != "win32":
        return None
    try:
        address = SharedMemory(name=_address_name(home))
    except FileNotFoundError:
        return None
    with contextlib.closing(address):
        buffer = address.buf
        assert buffer is not None
        port = int.from_bytes(buffer[:_PORT_BYTES], "big")
        owner = int.from_bytes(buffer[_PORT_BYTES : _PORT_BYTES + _PID_BYTES], "big")
    return (f"http://{LOOPBACK_HOST}:{port}", owner) if port else None


class WebServerError(Exception):
    """网页服务没能启动。消息是中文。"""


def listen_host(config: WebConfig) -> str:
    """按配置决定监听哪个地址。"""
    return ALL_INTERFACES_HOST if config.allow_remote else LOOPBACK_HOST


def check_can_start(config: WebConfig, *, password_is_default: bool) -> None:
    """启动前的检查：局域网开放而密码还是默认的 admin 时拒绝启动（D63 第 6 条）。

    Raises:
        ConfigError: 不能这样启动；消息里写明怎么办。
    """
    if config.allow_remote and password_is_default:
        raise ConfigError(
            "aureus.toml 的 [web] allow_remote 打开了，但网页密码还是默认的 admin，"
            "局域网里的人都知道它。请先把 allow_remote 改回 false，在本机打开网页修改密码，"
            "再重新打开 allow_remote。"
        )


class _WebSocketProtocol(WebSocketsSansIOProtocol):
    def shutdown(self) -> None:
        """对端先关闭时，底层已发送关闭帧；沿用 Uvicorn 的传输收尾。"""
        if self.conn.state in (State.CLOSING, State.CLOSED):
            self.close_sent = True
        super().shutdown()


class _EmbeddedServer(uvicorn.Server):
    """不接管进程信号的 uvicorn 服务：信号由 aureus chat 统一处理。"""

    on_started: Callable[[], None] | None = None

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None, None, None]:
        yield

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        """开始监听后再通知调用方，避免把占用端口的服务当成本次启动的网页。"""
        await super().startup(sockets=sockets)
        if self.started and self.on_started is not None:
            self.on_started()


class WebServer:
    """网页服务：在名为 aureus-web 的专用线程和独立事件循环里跑 uvicorn（D203）。

    用法：`start()` 开始监听；`stop()` 先请 uvicorn 退出并等线程结束；退出前
    调用方必须确认 `join()` 成功，再收尾核心。
    """

    def __init__(
        self,
        app: FastAPI,
        config: WebConfig,
        *,
        home: Path | None = None,
        bridge: CoreBridge | None = None,
        core_loop: asyncio.AbstractEventLoop | None = None,
        on_stop: Callable[[], None] | None = None,
        bind_host: str | None = None,
        bind_port: int | None = None,
        publish_address: bool = True,
    ) -> None:
        self._app = app
        self._config = config
        self._on_stop = on_stop
        self._port = bind_port or config.port
        self._address_name = (
            _address_name(home)
            if home is not None and publish_address and sys.platform == "win32"
            else None
        )
        self._bind_host = bind_host
        self._address: SharedMemory | None = None
        self._bridge = bridge
        self._core_loop = core_loop
        self._server: _EmbeddedServer | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: Thread | None = None
        self._started = Event()
        self._error: BaseException | None = None
        self._listening = False
        self._crash_handler: Callable[[BaseException], None] | None = None

    @property
    def app(self) -> FastAPI:
        """组装好的 FastAPI 应用；测试可以直接交给 TestClient。"""
        return self._app

    @property
    def started(self) -> bool:
        """已经开始监听了吗。"""
        return self._server is not None and self._server.started

    @property
    def port(self) -> int:
        """实际请求监听的端口；worker 用它发布内部监听握手。"""
        return self._port

    @property
    def error(self) -> BaseException | None:
        """监听成功之后网页线程异常退出时的原始异常；启动失败和正常运行中是 None。"""
        return self._error if self._listening else None

    def bind_core_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """登记核心循环；启动器在 asyncio.run 开始后调用（D203）。"""
        self._core_loop = loop
        if self._bridge is not None:
            self._bridge.bind_core_loop(loop)

    def set_crash_handler(self, handler: Callable[[BaseException], None]) -> None:
        """网页线程启动后异常退出时，在核心循环上调用这个回调（D205）。"""
        self._crash_handler = handler

    def start(
        self, *, on_started: Callable[[], None] | None = None, owner_pid: int | None = None
    ) -> None:
        """在专用线程开始服务，直到 `request_stop()`；监听成功后才返回。

        Raises:
            WebServerError: 端口被占用等原因，没能开始监听。
        """
        if self._thread is not None:
            raise RuntimeError("网页服务已经启动过")
        self._thread = Thread(
            target=self._serve,
            args=(on_started, owner_pid),
            name="aureus-web",
            daemon=True,
        )
        self._thread.start()
        self._started.wait()
        if self._error is not None and not self._listening:
            if isinstance(self._error, WebServerError):
                raise self._error
            raise WebServerError("网页服务没有启动，请查看日志。") from self._error

    def _serve(self, on_started: Callable[[], None] | None, owner_pid: int | None) -> None:
        """网页线程入口：建独立循环、装异常处理器和看门狗、运行 uvicorn。"""
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        loop.set_exception_handler(loop_exception_handler)
        watchdog = LoopWatchdog(loop, name="web", stall_seconds=self._config.loop_stall_log_seconds)
        watchdog.start()
        try:
            server = self._build_server()
            server.on_started = lambda: self._publish_address(on_started, owner_pid)
            self._server = server
            loop.run_until_complete(server.serve())
        except SystemExit:
            # uvicorn 绑定端口失败时直接退出进程，这里换成一个能被接住的错误。
            self._error = WebServerError(
                f"网页服务没能在端口 {self._port} 上启动，可能被别的程序占用或被系统保留；"
                "可以在 aureus.toml 的 [web] 里改 port。"
            )
        except BaseException as error:
            # 完整追踪写进日志；摘要里的任务名靠这个标记（D205）。
            self._error = error
            mark_crash_task(error, "aureus-web")
            logger.exception("网页线程异常退出")
        finally:
            watchdog.stop()
            self._clear_address()
            self._started.set()
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()
            self._notify_crash()

    def _build_server(self) -> _EmbeddedServer:
        config = uvicorn.Config(
            self._app,
            host=self._bind_host or listen_host(self._config),
            port=self._port,
            ws=_WebSocketProtocol,
            log_config=None,  # 不让 uvicorn 重设日志
            access_log=False,  # 访问日志会把每次请求的路径都写进日志文件
            lifespan="on",  # Start and stop the portable archive retention task.
            timeout_graceful_shutdown=_GRACEFUL_SHUTDOWN_SECONDS,
        )
        return _EmbeddedServer(config)

    def _publish_address(
        self, on_started: Callable[[], None] | None, owner_pid: int | None
    ) -> None:
        if self._address_name is not None:
            # Windows 在最后一个句柄关闭时移除映射，异常退出也不会留下旧端口。
            self._address = SharedMemory(
                name=self._address_name, create=True, size=_PORT_BYTES + _PID_BYTES
            )
            buffer = self._address.buf
            assert buffer is not None
            buffer[_PORT_BYTES : _PORT_BYTES + _PID_BYTES] = (owner_pid or os.getpid()).to_bytes(
                _PID_BYTES, "big"
            )
            buffer[:_PORT_BYTES] = self._port.to_bytes(_PORT_BYTES, "big")
        self._listening = True
        self._started.set()
        if on_started is not None:
            on_started()

    def _notify_crash(self) -> None:
        """异常退出时请核心停下；由入口在心跳结束后按 3.117 的退出码收尾。"""
        error = self.error
        loop = self._core_loop
        handler = self._crash_handler
        if error is None or loop is None or handler is None or not loop.is_running():
            return
        try:
            loop.call_soon_threadsafe(handler, error)
        except RuntimeError:
            logger.debug("核心循环已经关闭，网页线程异常不再通知")

    def _clear_address(self) -> None:
        if self._address is not None:
            self._address.close()
            self._address = None

    def request_stop(self) -> None:
        """请服务停下来；可以重复调用。"""
        self._clear_address()
        loop = self._loop
        server = self._server
        if loop is None or server is None or loop.is_closed() or not loop.is_running():
            return

        def request_exit() -> None:
            server.should_exit = True

        loop.call_soon_threadsafe(request_exit)

    def join(self, timeout: float = STOP_JOIN_SECONDS) -> bool:
        """等待网页线程真正结束；超时返回 False。"""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def stop(self, timeout: float = STOP_JOIN_SECONDS) -> bool:
        """停止接收请求，等待网页线程结束，再执行关停回调；返回是否按时结束。"""
        self.request_stop()
        joined = self.join(timeout)
        if self._on_stop is not None:
            self._on_stop()
        return joined
