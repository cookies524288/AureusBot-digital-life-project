"""使用回环服务验证 OneBot 动作与连接清理。"""

import asyncio
import json
from collections.abc import Callable
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.server import ServerConnection, serve

from aureus.channels.onebot_transport import OneBotError, OneBotTransport
from aureus.channels.qq_desktop import DesktopError, QQDesktop
from aureus.common import QQConfig
from aureus.heartbeat.inbox_store import ConversationKey


class _MockSocket:
    def __init__(self) -> None:
        self.frames: asyncio.Queue[str] = asyncio.Queue()
        self.requests: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    def __aiter__(self) -> "_MockSocket":
        return self

    async def __anext__(self) -> str:
        return await self.frames.get()

    async def send(self, frame: str) -> None:
        self.requests.put_nowait(json.loads(frame))


@pytest.fixture
def advance_transport_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[asyncio.AbstractEventLoop], Callable[[float], None]]:
    def install(loop: asyncio.AbstractEventLoop) -> Callable[[float], None]:
        now = loop.time()

        def advance(seconds: float) -> None:
            nonlocal now
            now += seconds

        monkeypatch.setattr(loop, "time", lambda: now)
        return advance

    return install


async def _settle_transport() -> None:
    for _turn in range(8):
        await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.parametrize("action_timeout", [10.0, 90.0])
async def test_backpressure_receipts_wait_at_59_seconds_and_disconnect_at_60(
    advance_transport_clock: Callable[[asyncio.AbstractEventLoop], Callable[[float], None]],
    action_timeout: float,
) -> None:
    advance = advance_transport_clock(asyncio.get_running_loop())
    transport = OneBotTransport(
        QQConfig(action_timeout_seconds=action_timeout, inbound_event_queue_limit=1),
        None,
        lambda _: None,
    )
    remote = _MockSocket()
    socket = cast(ClientConnection, remote)
    transport.socket = socket
    ready = asyncio.Event()
    ready.set()
    events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=1)
    events.put_nowait({"message_id": 1})
    reader = asyncio.create_task(transport._read(socket, ready, events))
    before_pause = asyncio.create_task(transport.call(socket, "before_pause", {}))
    await remote.requests.get()
    remote.frames.put_nowait(json.dumps({"post_type": "message", "message_id": 2}))
    await _settle_transport()
    assert transport._reader_backpressured
    during_pause = asyncio.create_task(transport.call(socket, "during_pause", {}))
    for request in [await remote.requests.get()]:
        remote.frames.put_nowait(
            json.dumps({"echo": request["echo"], "status": "ok", "retcode": 0, "data": {}})
        )
    advance(59)
    await _settle_transport()
    assert not reader.done()
    assert not before_pause.done() and not during_pause.done()
    advance(1)
    await _settle_transport()
    with pytest.raises(TimeoutError):
        await reader
    for pending in (before_pause, during_pause):
        with pytest.raises(OneBotError, match="断开"):
            await pending
    assert transport.socket is None
    assert not transport._pending
    assert not transport._receipt_timeouts and not transport._paused_receipts
    assert not transport._reader_backpressured


@pytest.mark.asyncio
async def test_backpressure_recovery_preserves_order_and_remaining_network_budget(
    advance_transport_clock: Callable[[asyncio.AbstractEventLoop], Callable[[float], None]],
) -> None:
    advance = advance_transport_clock(asyncio.get_running_loop())
    transport = OneBotTransport(QQConfig(), None, lambda _: None)
    remote = _MockSocket()
    socket = cast(ClientConnection, remote)
    transport.socket = socket
    ready = asyncio.Event()
    ready.set()
    events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=1)
    reader = asyncio.create_task(transport._read(socket, ready, events))
    pending = asyncio.create_task(transport.call(socket, "recovered", {}))
    request = await remote.requests.get()
    remote.frames.put_nowait(json.dumps({"post_type": "message", "message_id": 1}))
    await _settle_transport()
    remote.frames.put_nowait(json.dumps({"post_type": "message", "message_id": 2}))
    await _settle_transport()
    advance(59)
    await _settle_transport()
    assert (await events.get()) == {"post_type": "message", "message_id": 1}
    await _settle_transport()
    assert (await events.get()) == {"post_type": "message", "message_id": 2}
    assert not transport._reader_backpressured
    advance(6)
    await _settle_transport()
    assert not pending.done()
    remote.frames.put_nowait(
        json.dumps({"echo": request["echo"], "status": "ok", "retcode": 0, "data": {"ok": 1}})
    )
    assert await pending == {"ok": 1}
    reader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reader
    assert not transport._receipt_timeouts and not transport._paused_receipts


@pytest.mark.asyncio
async def test_recovered_receipt_keeps_only_unused_network_budget(
    advance_transport_clock: Callable[[asyncio.AbstractEventLoop], Callable[[float], None]],
) -> None:
    advance = advance_transport_clock(asyncio.get_running_loop())
    transport = OneBotTransport(QQConfig(), None, lambda _: None)
    remote = _MockSocket()
    socket = cast(ClientConnection, remote)
    pending = asyncio.create_task(transport.call(socket, "no_echo", {}))
    await remote.requests.get()
    advance(3)
    events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=1)
    events.put_nowait({"message_id": 1})
    blocked = asyncio.create_task(transport._put_event(events, {"message_id": 2}))
    await _settle_transport()
    advance(59)
    events.get_nowait()
    await blocked
    advance(6)
    await _settle_transport()
    assert not pending.done()
    advance(1)
    await _settle_transport()
    with pytest.raises(TimeoutError):
        await pending
    assert not transport._pending and not transport._receipt_timeouts


@pytest.mark.asyncio
async def test_cancelled_receipt_during_backpressure_does_not_break_reader_recovery(
    advance_transport_clock: Callable[[asyncio.AbstractEventLoop], Callable[[float], None]],
) -> None:
    advance = advance_transport_clock(asyncio.get_running_loop())
    transport = OneBotTransport(QQConfig(), None, lambda _: None)
    remote = _MockSocket()
    socket = cast(ClientConnection, remote)
    transport.socket = socket
    ready = asyncio.Event()
    ready.set()
    events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=1)
    events.put_nowait({"message_id": 0})
    reader = asyncio.create_task(transport._read(socket, ready, events))
    cancelled = asyncio.create_task(transport.call(socket, "cancelled", {}))
    await remote.requests.get()
    remote.frames.put_nowait(json.dumps({"post_type": "message", "message_id": 1}))
    await _settle_transport()
    assert transport._reader_backpressured
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert not transport._pending
    assert not transport._receipt_timeouts and not transport._paused_receipts
    advance(1)
    assert (await events.get()) == {"message_id": 0}
    await _settle_transport()
    assert (await events.get()) == {"post_type": "message", "message_id": 1}
    assert not transport._reader_backpressured
    assert not reader.done()

    remaining = asyncio.create_task(transport.call(socket, "remaining", {}))
    request = await remote.requests.get()
    advance(9)
    await _settle_transport()
    assert not remaining.done()
    advance(1)
    await _settle_transport()
    with pytest.raises(TimeoutError):
        await remaining
    assert not transport._pending
    assert not transport._receipt_timeouts and not transport._paused_receipts
    assert request["action"] == "remaining"
    reader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reader


@pytest.mark.asyncio
async def test_nonfull_queue_does_not_start_backpressure_or_cap_90_second_actions(
    advance_transport_clock: Callable[[asyncio.AbstractEventLoop], Callable[[float], None]],
) -> None:
    advance = advance_transport_clock(asyncio.get_running_loop())
    transport = OneBotTransport(QQConfig(action_timeout_seconds=90), None, lambda _: None)
    remote = _MockSocket()
    socket = cast(ClientConnection, remote)
    events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=2)
    await transport._put_event(events, {"message_id": 1})
    pending = asyncio.create_task(transport.call(socket, "slow_network", {}))
    await remote.requests.get()
    advance(60)
    await _settle_transport()
    assert not transport._reader_backpressured
    assert not transport._paused_receipts and not pending.done()
    advance(29)
    await _settle_transport()
    assert not pending.done()
    advance(1)
    await _settle_transport()
    with pytest.raises(TimeoutError):
        await pending


@pytest.mark.asyncio
@pytest.mark.parametrize("action_timeout", [10.0, 90.0])
async def test_image_download_keeps_ordinary_timeout_even_during_backpressure(
    advance_transport_clock: Callable[[asyncio.AbstractEventLoop], Callable[[float], None]],
    action_timeout: float,
) -> None:
    advance = advance_transport_clock(asyncio.get_running_loop())
    transport = OneBotTransport(
        QQConfig(action_timeout_seconds=action_timeout), None, lambda _: None
    )
    remote = _MockSocket()
    download = asyncio.create_task(
        transport.download_image(cast(ClientConnection, remote), "image")
    )
    await remote.requests.get()
    events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=1)
    events.put_nowait({"message_id": 1})
    blocked = asyncio.create_task(transport._put_event(events, {"message_id": 2}))
    await _settle_transport()
    advance(min(action_timeout, 60) - 1)
    await _settle_transport()
    assert not download.done()
    if action_timeout > 60:
        events.get_nowait()
        await blocked
        advance(action_timeout - 59)
    else:
        advance(1)
    await _settle_transport()
    with pytest.raises(TimeoutError):
        await download
    if not blocked.done():
        blocked.cancel()
        with pytest.raises(asyncio.CancelledError):
            await blocked
    assert not transport._image_streams


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_onebot_echo_failure_timeout_disconnect_and_shutdown() -> None:
    requests = asyncio.Queue[tuple[ServerConnection, dict[str, Any]]]()
    login_seen = asyncio.Event()

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            if request["action"] == "get_login_info":
                await remote.send(
                    json.dumps(
                        {
                            "echo": request["echo"],
                            "status": "ok",
                            "retcode": 0,
                            "data": {"user_id": "9000"},
                        }
                    )
                )
                await remote.send('{"post_type":"meta_event"}')
            else:
                requests.put_nowait((remote, request))

    async with asyncio.timeout(10), serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(
            enabled=True,
            endpoint=f"ws://127.0.0.1:{port}",
            account_id="9000",
            action_timeout_seconds=0.5,
            reconnect_seconds=0.01,
        )
        transport = OneBotTransport(config, None, lambda _: login_seen.set())
        connection = asyncio.create_task(transport.run())
        try:
            await login_seen.wait()
            socket = transport.socket
            assert socket is not None
            first = asyncio.create_task(transport.call(socket, "first", {}))
            second = asyncio.create_task(transport.call(socket, "second", {}))
            remote, first_request = await requests.get()
            _, second_request = await requests.get()
            await remote.send('{"echo":"unknown","status":"ok","retcode":0}')
            await remote.send(
                json.dumps({"echo": second_request["echo"], "status": "failed", "retcode": 100})
            )
            with pytest.raises(OneBotError, match="拒绝"):
                await second
            assert not first.done()
            await remote.send(
                json.dumps(
                    {"echo": first_request["echo"], "status": "ok", "retcode": 0, "data": {"ok": 1}}
                )
            )
            assert await first == {"ok": 1}
            with pytest.raises(TimeoutError):
                await transport.call(socket, "timeout", {})
            assert (await requests.get())[1]["action"] == "timeout"
            pending = asyncio.create_task(transport.call(socket, "pending", {}))
            await requests.get()
            login_seen.clear()
            await remote.close()
            with pytest.raises(OneBotError, match="断开"):
                await pending

            await login_seen.wait()
            socket = transport.socket
            assert socket is not None
            closing = asyncio.create_task(transport.call(socket, "closing", {}))
            assert (await requests.get())[1]["action"] == "closing"
        finally:
            connection.cancel()
            with pytest.raises(asyncio.CancelledError):
                await connection
        with pytest.raises(OneBotError, match="断开"):
            await closing
        assert transport.socket is None
        assert not transport._pending
        assert not any(task.get_name() == "aureus-onebot-reader" for task in asyncio.all_tasks())


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_slow_queued_event_does_not_block_echo_and_preserves_event_order() -> None:
    events: list[str] = []
    remotes = asyncio.Queue[ServerConnection]()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    burst_finished = asyncio.Event()
    burst_size = 64

    async def receive(payload: dict[str, Any]) -> None:
        events.append(str(payload["message_id"]))
        if payload["message_id"] == 1:
            first_started.set()
            await release_first.wait()
        elif payload["message_id"] == burst_size:
            burst_finished.set()

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            await remote.send(
                json.dumps(
                    {
                        "echo": request["echo"],
                        "status": "ok",
                        "retcode": 0,
                        "data": (
                            {"user_id": "9000"} if request["action"] == "get_login_info" else {}
                        ),
                    }
                )
            )
            if request["action"] == "get_login_info":
                remotes.put_nowait(remote)

    async with asyncio.timeout(10), serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        transport = OneBotTransport(
            QQConfig(
                enabled=True,
                endpoint=f"ws://127.0.0.1:{port}",
                account_id="9000",
                action_timeout_seconds=1,
            ),
            None,
            receive,
        )
        connection = asyncio.create_task(transport.run())
        try:
            async with asyncio.timeout(3):
                while transport.socket is None:
                    await asyncio.sleep(0.01)
            remote = await remotes.get()
            socket = transport.socket
            assert socket is not None
            await remote.send(json.dumps({"post_type": "message", "message_id": 1}))
            await first_started.wait()
            for message_id in range(2, burst_size + 1):
                await remote.send(json.dumps({"post_type": "message", "message_id": message_id}))
            receipt = await transport.call(socket, "during_slow_write", {})
            assert receipt == {}
            assert events == ["1"] and not burst_finished.is_set()
            release_first.set()
            await burst_finished.wait()
            assert events == [str(message_id) for message_id in range(1, burst_size + 1)]
        finally:
            release_first.set()
            connection.cancel()
            with pytest.raises(asyncio.CancelledError):
                await connection


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_full_inbound_queue_pauses_socket_reading_without_losing_events() -> None:
    events: list[int] = []
    remotes = asyncio.Queue[ServerConnection]()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    burst_size = 4

    async def receive(payload: dict[str, Any]) -> None:
        message_id = int(payload["message_id"])
        events.append(message_id)
        if message_id == 1:
            first_started.set()
            await release_first.wait()

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            await remote.send(
                json.dumps(
                    {
                        "echo": request["echo"],
                        "status": "ok",
                        "retcode": 0,
                        "data": {"user_id": "9000"}
                        if request["action"] == "get_login_info"
                        else {},
                    }
                )
            )
            if request["action"] == "get_login_info":
                remotes.put_nowait(remote)

    async with asyncio.timeout(10), serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        transport = OneBotTransport(
            QQConfig(
                enabled=True,
                endpoint=f"ws://127.0.0.1:{port}",
                account_id="9000",
                action_timeout_seconds=3,
                inbound_event_queue_limit=2,
            ),
            None,
            receive,
        )
        connection = asyncio.create_task(transport.run())
        try:
            async with asyncio.timeout(3):
                while transport.socket is None:
                    await asyncio.sleep(0.01)
            remote = await remotes.get()
            socket = transport.socket
            assert socket is not None
            await remote.send(json.dumps({"post_type": "message", "message_id": 1}))
            await first_started.wait()
            for message_id in range(2, burst_size + 1):
                await remote.send(json.dumps({"post_type": "message", "message_id": message_id}))

            call = asyncio.create_task(transport.call(socket, "after_full_queue", {}))
            await asyncio.sleep(0.05)
            assert not call.done()
            assert events == [1]
            assert transport._pending

            release_first.set()
            assert await call == {}
            async with asyncio.timeout(3):
                while len(events) != burst_size:
                    await asyncio.sleep(0.01)
            assert events == list(range(1, burst_size + 1))
        finally:
            release_first.set()
            connection.cancel()
            with pytest.raises(asyncio.CancelledError):
                await connection


@pytest.mark.asyncio
async def test_event_receiver_failure_closes_a_full_bounded_queue() -> None:
    remotes = asyncio.Queue[ServerConnection]()
    first_started = asyncio.Event()
    release_first = asyncio.Event()

    async def receive(payload: dict[str, Any]) -> None:
        if payload["message_id"] == 1:
            first_started.set()
            await release_first.wait()
        raise RuntimeError("synthetic receiver failure")

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            await remote.send(
                json.dumps(
                    {
                        "echo": request["echo"],
                        "status": "ok",
                        "retcode": 0,
                        "data": {"user_id": "9000"}
                        if request["action"] == "get_login_info"
                        else {},
                    }
                )
            )
            if request["action"] == "get_login_info":
                remotes.put_nowait(remote)

    async with asyncio.timeout(10), serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        transport = OneBotTransport(
            QQConfig(
                enabled=True,
                endpoint=f"ws://127.0.0.1:{port}",
                account_id="9000",
                reconnect_seconds=10,
                inbound_event_queue_limit=1,
            ),
            None,
            receive,
        )
        connection = asyncio.create_task(transport.run())
        try:
            async with asyncio.timeout(3):
                while transport.socket is None:
                    await asyncio.sleep(0.01)
            remote = await remotes.get()
            await remote.send(json.dumps({"post_type": "message", "message_id": 1}))
            await first_started.wait()
            await remote.send(json.dumps({"post_type": "message", "message_id": 2}))
            await remote.send(json.dumps({"post_type": "message", "message_id": 3}))
            release_first.set()
            with pytest.raises(RuntimeError, match="synthetic receiver failure"):
                await connection
            assert not any(
                task.get_name() in {"aureus-onebot-reader", "aureus-onebot-events"}
                for task in asyncio.all_tasks()
            )
        finally:
            release_first.set()
            if not connection.done():
                connection.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await connection


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_every_connection_requires_login_before_events_or_sends() -> None:
    logins = asyncio.Queue[tuple[ServerConnection, str]]()
    events = asyncio.Queue[dict[str, Any]]()
    actions: list[str] = []

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            actions.append(request["action"])
            if request["action"] == "get_login_info":
                await remote.send('{"post_type":"message","message_id":"early"}')
                logins.put_nowait((remote, request["echo"]))
            else:
                await remote.send(
                    json.dumps(
                        {
                            "echo": request["echo"],
                            "status": "ok",
                            "retcode": 0,
                            "data": {"message_id": 8001},
                        }
                    )
                )

    async with asyncio.timeout(5), serve(handle, "127.0.0.1", 0) as server:
        config = QQConfig(
            enabled=True,
            endpoint=f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}",
            account_id="9000",
            reconnect_seconds=0.01,
        )
        transport = OneBotTransport(config, None, events.put_nowait)
        desktop = QQDesktop(transport, lambda _: True, AsyncMock())
        key = ConversationKey("qq", "9000", "private", "2100")
        connection = asyncio.create_task(transport.run())
        try:
            for account, last_error in (
                ("9000", None),
                ("9001", "disconnected"),
                ("9000", "account_mismatch"),
            ):
                remote, echo = await logins.get()
                assert transport.status() == {"connected": False, "last_error": last_error}
                with pytest.raises(DesktopError) as blocked:
                    await desktop.send_text(key, "核验前", None, None, lambda: None)
                assert blocked.value.status == 503
                await remote.send(
                    json.dumps(
                        {"echo": echo, "status": "ok", "retcode": 0, "data": {"user_id": account}}
                    )
                )
                await remote.send('{"post_type":"message","message_id":"after"}')
                if account != config.account_id:
                    await remote.wait_closed()
                    assert events.empty()
                    continue
                assert (await events.get())["message_id"] == "after"
                assert await desktop.send_text(key, "核验后", None, None, lambda: None) == "8001"
                assert events.empty()
                await remote.close()
        finally:
            connection.cancel()
            with pytest.raises(asyncio.CancelledError):
                await connection
    assert actions == ["get_login_info", "send_msg", "get_login_info", "get_login_info", "send_msg"]


@pytest.mark.asyncio
async def test_connection_status_tracks_account_verification_errors_and_reconnect() -> None:
    connections = asyncio.Queue[tuple[int, ServerConnection]]()
    count = 0

    async def handle(remote: ServerConnection) -> None:
        nonlocal count
        count += 1
        number = count
        async for frame in remote:
            request = json.loads(frame)
            if request["action"] == "get_login_info":
                user_id = "wrong-account" if number == 1 else "9000"
                await remote.send(
                    json.dumps(
                        {
                            "echo": request["echo"],
                            "status": "ok",
                            "retcode": 0,
                            "data": {"user_id": user_id},
                        }
                    )
                )
                if number > 1:
                    connections.put_nowait((number, remote))

    async def wait_for_status(transport: OneBotTransport, expected: dict[str, object]) -> None:
        async with asyncio.timeout(2):
            while transport.status() != expected:
                await asyncio.sleep(0.01)

    async with asyncio.timeout(10), serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(
            enabled=True,
            endpoint=f"ws://127.0.0.1:{port}/secret-path",
            account_id="9000",
            reconnect_seconds=0.01,
        )
        transport = OneBotTransport(config, "synthetic-token", lambda _: None)
        assert transport.status() == {"connected": False, "last_error": None}
        connection = asyncio.create_task(transport.run())
        try:
            await wait_for_status(transport, {"connected": False, "last_error": "account_mismatch"})
            number, remote = await connections.get()
            assert number == 2
            await wait_for_status(transport, {"connected": True, "last_error": None})
            assert "secret-path" not in str(transport.status())
            await remote.close()
            await wait_for_status(transport, {"connected": False, "last_error": "disconnected"})
            number, _ = await connections.get()
            assert number == 3
            await wait_for_status(transport, {"connected": True, "last_error": None})
        finally:
            connection.cancel()
            with pytest.raises(asyncio.CancelledError):
                await connection
        assert transport.status() == {"connected": False, "last_error": None}
