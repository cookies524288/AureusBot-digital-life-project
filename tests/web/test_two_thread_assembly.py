"""双线程装配（D203）：网页线程、过桥超时、推送跨线程、关停顺序与双入口。"""

import asyncio
import logging
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from websockets.protocol import State

from aureus.channels import WEB_CHANNEL_NAME, WEB_USER_ID, WebChannel
from aureus.cli import windows_launcher
from aureus.cli.chat_command import _chat
from aureus.common import ManualClock, WebConfig
from aureus.heartbeat import MessageKind, OutgoingMessage, Perception
from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebStoreDeps
from aureus.web.core_bridge import CoreBridge
from aureus.web.runner import WebServer, _WebSocketProtocol
from aureus.web.server import CORE_BUSY_DETAIL, CORE_NOT_RUNNING_DETAIL, CORE_TIMEOUT_DETAIL
from tests.web.app_builder import build_web_app

GOOD = "correct horse"
START = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
FAST_HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
SAME_ORIGIN = {"origin": "http://testserver"}


class CoreLoop:
    """后台线程里的核心事件循环。"""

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


class SlowHeartbeat:
    """is_replying_to 很快；状态说明会停住，用来区分 503 和 504。"""

    def __init__(self) -> None:
        self.started = threading.Event()

    def submit(self, perception: Perception) -> bool:
        return True

    def is_replying_to(self, **_kwargs: object) -> bool:
        return False

    @property
    def cognitive_state(self) -> None:
        return None

    @property
    def is_thinking(self) -> bool:
        return False

    def working_memory_capacity(self) -> None:
        return None

    def live_background_image_snapshot(self, _conversation: object = None) -> None:
        return None

    def vital_signs(self) -> None:
        return None

    async def async_describe_state(self) -> str:
        self.started.set()
        await asyncio.sleep(0.5)
        return "合成状态"


class Assembly:
    """网页应用跑在调用方循环里；核心对象只在 core_loop 线程使用。"""

    def __init__(self, tmp_path: Path, core_loop: CoreLoop, *, timeout: float = 0.2) -> None:
        self.clock = ManualClock(START)
        config = WebConfig(login_max_failures=3)
        self.passwords = PasswordStore(tmp_path / "web_password.argon2", FAST_HASHER)
        self.passwords.set_password(GOOD)
        self.sessions = SessionStore(tmp_path / "aureus.db", self.clock, config.session_days)
        self.sessions.open()
        self.timeline = TimelineDatabase(tmp_path / "aureus.db", self.clock)
        self.timeline.open()
        self.auth = WebAuth(self.passwords, self.sessions, LoginLimiter(config, self.clock))
        self.heartbeat = SlowHeartbeat()
        self.channel = WebChannel(self.heartbeat)
        self.live = LiveEventHub()
        self.bridge = CoreBridge(core_loop.loop, default_timeout=timeout)
        self.app = build_web_app(
            config=config,
            auth=self.auth,
            channel=self.channel,
            heartbeat=self.heartbeat,  # type: ignore[arg-type]
            clock=self.clock,
            live_hub=self.live,
            bridge=self.bridge,
            stores=WebStoreDeps(
                session_store=self.sessions,
                timeline_db=self.timeline,
            ),
        )

    def close(self) -> None:
        self.sessions.close()
        self.timeline.close()


async def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": GOOD})
    assert response.status_code == 200


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.mark.asyncio
async def test_web_runs_on_dedicated_thread() -> None:
    app = FastAPI()

    @app.get("/where")
    async def where() -> dict[str, str]:
        return {"thread": threading.current_thread().name}

    server = WebServer(app, WebConfig(port=_free_port()))
    server.start()
    try:
        response = await asyncio.to_thread(httpx.get, f"http://127.0.0.1:{server._port}/where")
        assert response.json()["thread"] == "aureus-web"
        assert server.started
        assert not server.error
    finally:
        assert await asyncio.to_thread(server.stop)
    thread = server._thread
    assert thread is not None
    assert not thread.is_alive()


@pytest.mark.asyncio
async def test_bridge_timeout_not_started_503(tmp_path: Path, core_loop: CoreLoop) -> None:
    assembly = Assembly(tmp_path, core_loop)
    blocked = threading.Event()

    def block() -> None:
        blocked.set()
        time.sleep(0.6)

    core_loop.loop.call_soon_threadsafe(block)
    assert blocked.wait(timeout=5)
    async with await _client(assembly.app) as client:
        await _login(client)
        response = await client.get("/api/chat/typing")
    assembly.close()
    assert response.status_code == 503
    assert response.json()["detail"] == CORE_BUSY_DETAIL
    # 让核心循环跑完阻塞并处理取消，避免测试结束时回收未执行的协程。
    await asyncio.sleep(0.7)


@pytest.mark.asyncio
async def test_bridge_timeout_started_504(tmp_path: Path, core_loop: CoreLoop) -> None:
    assembly = Assembly(tmp_path, core_loop)
    async with await _client(assembly.app) as client:
        await _login(client)
        response = await client.get("/api/overview")
    assembly.close()
    assert assembly.heartbeat.started.is_set()
    assert response.status_code == 504
    assert response.json()["detail"] == CORE_TIMEOUT_DETAIL


@pytest.mark.asyncio
async def test_static_and_login_respond_while_core_blocked(
    tmp_path: Path, core_loop: CoreLoop
) -> None:
    assembly = Assembly(tmp_path, core_loop)
    blocked = threading.Event()

    def block() -> None:
        blocked.set()
        time.sleep(0.5)

    core_loop.loop.call_soon_threadsafe(block)
    assert blocked.wait(timeout=5)
    async with await _client(assembly.app) as client:
        started = time.monotonic()
        index = await client.get("/")
        login = await client.post("/api/login", json={"password": GOOD})
        elapsed = time.monotonic() - started
    assembly.close()
    assert index.status_code == 200
    assert login.status_code == 200
    assert elapsed < 1.0


@pytest.mark.asyncio
async def test_bridge_core_loop_closed_errors(tmp_path: Path, core_loop: CoreLoop) -> None:
    assembly = Assembly(tmp_path, core_loop)
    core_loop.close()
    async with await _client(assembly.app) as client:
        await _login(client)
        response = await client.get("/api/chat/typing")
    assembly.close()
    assert response.status_code == 503
    assert response.json()["detail"] == CORE_NOT_RUNNING_DETAIL


def test_live_event_crosses_threads(
    tmp_path: Path, core_loop: CoreLoop, monkeypatch: pytest.MonkeyPatch
) -> None:
    assembly = Assembly(tmp_path, core_loop)
    pause_checks: list[threading.Thread] = []
    paused = LiveEventHub.paused

    def read_paused(hub: LiveEventHub) -> bool:
        pause_checks.append(threading.current_thread())
        return paused.__get__(hub)

    monkeypatch.setattr(LiveEventHub, "paused", property(read_paused))
    with TestClient(assembly.app, client=("127.0.0.1", 50000)) as client:
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        with client.websocket_connect("/ws?events=1", headers=SAME_ORIGIN) as socket:
            core_loop.loop.call_soon_threadsafe(
                assembly.live.publish, LiveEvent("round", {"active": True})
            )
            message = socket.receive_json()
            assert message["type"] == "event"
            assert message["topic"] == "round"
            assert pause_checks == [core_loop.thread]
    assembly.close()


def test_delivery_confirmation_runs_on_core_loop(tmp_path: Path, core_loop: CoreLoop) -> None:
    assembly = Assembly(tmp_path, core_loop)
    confirmed: list[tuple[int, str]] = []

    def confirm() -> None:
        confirmed.append((threading.get_ident(), threading.current_thread().name))

    message = OutgoingMessage(
        channel=WEB_CHANNEL_NAME,
        recipient_id=WEB_USER_ID,
        content="合成回复",
        kind=MessageKind.REPLY,
        sender_name="合成",
        confirm_delivery=confirm,
    )
    with TestClient(assembly.app, client=("127.0.0.1", 50000)) as client:
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        with client.websocket_connect("/ws", headers=SAME_ORIGIN) as socket:
            core_loop.loop.call_soon_threadsafe(assembly.channel.show, message)
            received = socket.receive_json()
            assert received["content"] == "合成回复"
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not confirmed:
                time.sleep(0.01)
    assembly.close()
    # 回执由网页循环经桥投回核心循环；核心循环线程是 synthetic-core。
    assert confirmed
    assert all(name == "synthetic-core" for _ident, name in confirmed)


@pytest.mark.asyncio
async def test_web_thread_crash_is_logged_and_stops_core(
    core_loop: CoreLoop, caplog: pytest.LogCaptureFixture
) -> None:
    app = FastAPI()
    crashed: list[BaseException] = []
    server = WebServer(app, WebConfig(port=_free_port()))
    server.bind_core_loop(core_loop.loop)
    server.set_crash_handler(crashed.append)
    caplog.set_level(logging.ERROR)

    def explode() -> None:
        raise RuntimeError("合成网页线程崩溃")

    server.start(on_started=explode)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not crashed:
        await asyncio.sleep(0.01)
    assert crashed and isinstance(crashed[0], RuntimeError)
    assert server.error is not None
    assert any("网页线程异常退出" in record.getMessage() for record in caplog.records)
    await asyncio.to_thread(server.join)


class _FakeHeartbeat:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.downtime = None
        self.bot_pronoun = "它"

    def run(self, *, finalize: bool = True) -> Any:
        async def runner() -> None:
            self.events.append("heartbeat.run")

        return runner()

    async def finalize_shutdown(self) -> None:
        self.events.append("finalize")

    def request_stop(self) -> None:
        self.events.append("heartbeat.stop")

    def attach_channel(self, *_args: object, **_kwargs: object) -> None:
        pass


class _FakeWeb:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.error: BaseException | None = None
        self.crash_handler: Any = None
        self.started_thread = ""

    def set_crash_handler(self, handler: Any) -> None:
        self.crash_handler = handler

    def bind_core_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.events.append("bind")

    def start(self, *, on_started: Any = None, owner_pid: int | None = None) -> None:
        self.events.append("web.start")
        self.started_thread = threading.current_thread().name
        if on_started is not None:
            on_started()

    def stop(self) -> bool:
        self.events.append(f"web.stop:{threading.current_thread().name}")
        return True


class _FakeTerminal:
    def __init__(self) -> None:
        self.started = False

    def show(self, _message: object) -> None:
        pass

    def start(self) -> None:
        self.started = True

    def reconnect(self, _heartbeat: object) -> None:
        pass

    async def close(self) -> None:
        pass


def _fake_core(events: list[str]) -> Any:
    web_config = WebConfig(enabled=True, loop_stall_log_seconds=0)
    return SimpleNamespace(
        heartbeat=_FakeHeartbeat(events),
        settings=SimpleNamespace(runtime=SimpleNamespace(web=web_config)),
        qq=None,
        paths=SimpleNamespace(home=Path(".")),
    )


@pytest.mark.asyncio
async def test_chat_command_two_threads() -> None:
    events: list[str] = []
    core = _fake_core(events)
    web = _FakeWeb(events)
    terminal = _FakeTerminal()
    await _chat(core, web, terminal, lambda _text: None, first=True)  # type: ignore[arg-type]
    assert events.index("web.start") < events.index("finalize")
    assert any(item.startswith("web.stop") for item in events)
    assert events.index(
        next(item for item in events if item.startswith("web.stop"))
    ) < events.index("finalize")
    assert "heartbeat.run" in events


@pytest.mark.asyncio
async def test_windows_launcher_two_threads() -> None:
    events: list[str] = []
    core = _fake_core(events)
    web = _FakeWeb(events)
    terminal = _FakeTerminal()

    def stop_on_start() -> None:
        events.append("ready")
        core.heartbeat.request_stop()

    await windows_launcher._run_web(
        core,  # type: ignore[arg-type]
        web,  # type: ignore[arg-type]
        terminal,  # type: ignore[arg-type]
        lambda: events.append("restart"),
        lambda: None,
        tray=False,
        opening_browser=False,
        owner_pid=None,
        on_ready=stop_on_start,
    )
    assert events.index("bind") < events.index("web.start")
    assert events.index("web.start") < events.index("finalize")
    assert events.index(
        next(item for item in events if item.startswith("web.stop"))
    ) < events.index("finalize")


@pytest.mark.asyncio
async def test_restart_cycle_two_threads() -> None:
    """重启时旧网页线程先结束，新的一轮再在新线程上监听（D203）。"""
    app = FastAPI()

    @app.get("/where")
    async def where() -> dict[str, str]:
        return {"thread": threading.current_thread().name}

    thread_ids: list[int] = []
    for _ in range(2):
        server = WebServer(app, WebConfig(port=_free_port()))
        server.start()
        try:
            response = await asyncio.to_thread(httpx.get, f"http://127.0.0.1:{server._port}/where")
            assert response.json()["thread"] == "aureus-web"
            thread = server._thread
            assert thread is not None
            thread_ids.append(thread.ident or 0)
        finally:
            assert await asyncio.to_thread(server.stop)
        assert not thread.is_alive()
    assert len(set(thread_ids)) == 2


@pytest.mark.asyncio
async def test_shutdown_order_web_before_core() -> None:
    """收尾顺序：先停网页线程，再 finalize_shutdown 核心。"""
    events: list[str] = []
    core = _fake_core(events)
    web = _FakeWeb(events)
    await _chat(core, web, _FakeTerminal(), lambda _text: None, first=True)  # type: ignore[arg-type]
    web_stop = next(index for index, item in enumerate(events) if item.startswith("web.stop"))
    assert web_stop < events.index("finalize")


@pytest.mark.asyncio
@pytest.mark.parametrize("state", [State.OPEN, State.CLOSING, State.CLOSED])
async def test_websocket_shutdown_only_sends_close_for_open_connection(state: State) -> None:
    server = WebServer(FastAPI(), WebConfig())._build_server()
    server.config.load()
    assert server.config.ws_protocol_class is _WebSocketProtocol
    protocol = _WebSocketProtocol(server.config, server.server_state, {})
    transport = Mock(spec=asyncio.Transport)
    protocol.transport = transport
    protocol.handshake_complete = True
    protocol.conn.state = state
    protocol.shutdown()
    transport.close.assert_called_once_with()
    assert transport.write.call_count == int(state is State.OPEN)
