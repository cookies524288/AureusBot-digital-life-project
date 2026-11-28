"""使用回环服务验证 OneBot 动作与连接清理。"""

import asyncio
import json
from typing import Any

import pytest
from websockets.asyncio.server import ServerConnection, serve

from aureus.channels.onebot_transport import OneBotError, OneBotTransport
from aureus.common import QQConfig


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
