"""Web delivery settles once per part, even across slow or disconnected pages."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from aureus.channels import WebChannel
from aureus.heartbeat import OutgoingMessage
from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.web.chat_socket import _ChatOutbox, _LiveOutbox, _push
from aureus.web.core_bridge import SameLoopBridge
from tests.channels.test_web import FakeHeartbeat, make_message


@pytest.mark.asyncio
@pytest.mark.parametrize("other", ["confirmed", "disconnect", "none"])
async def test_full_queue_waits_for_remaining_subscriber(other: str) -> None:
    channel = WebChannel(FakeHeartbeat())
    loop = asyncio.get_running_loop()
    slow: asyncio.Queue[OutgoingMessage | LiveEvent] = asyncio.Queue(1)
    slow.put_nowait(LiveEvent("round"))
    channel.subscribe(_ChatOutbox(slow, SameLoopBridge(), loop).enqueue)
    good: asyncio.Queue[OutgoingMessage | LiveEvent] = asyncio.Queue(1)
    page = _ChatOutbox(good, SameLoopBridge(), loop)
    if other != "none":
        channel.subscribe(page.enqueue)
    results: list[str] = []
    channel.show(
        replace(
            make_message(),
            confirm_delivery=lambda: results.append("delivered"),
            report_delivery_failure=results.append,
        )
    )
    await asyncio.sleep(0)
    if other != "none":
        assert not results
        item = good.get_nowait()
        assert isinstance(item, OutgoingMessage)
        if other == "confirmed":
            await page.confirm(item)
        page.close()
        await asyncio.sleep(0)
    assert len(results) == 1
    assert ("delivered" in results) == (other == "confirmed")


@pytest.mark.asyncio
async def test_failed_socket_rejects_inflight_queued_and_late_parts() -> None:
    channel = WebChannel(FakeHeartbeat())
    outbox: asyncio.Queue[OutgoingMessage | LiveEvent] = asyncio.Queue(5)
    bridge = SameLoopBridge()
    page = _ChatOutbox(outbox, bridge, asyncio.get_running_loop())
    channel.subscribe(page.enqueue)
    socket = AsyncMock()
    socket.send_json.side_effect = RuntimeError("disconnected")
    sessions = AsyncMock()
    sessions.touch.return_value = True
    failed: list[int] = []
    confirmed: list[int] = []

    def send(part: int, allowed: bool = True) -> None:
        channel.show(
            replace(
                make_message(),
                reply_segment=part,
                can_deliver=lambda: allowed,
                confirm_delivery=lambda: confirmed.append(part),
                report_delivery_failure=lambda _: failed.append(part),
            )
        )

    send(1, allowed=False)
    send(2)
    send(3)
    await _push(
        socket,
        outbox,
        page,
        sessions,
        "synthetic",
        LiveEventHub(),
        None,
        _LiveOutbox(outbox, 5, 1),
        False,
        bridge,
    )
    send(4)
    await asyncio.sleep(0)
    assert not confirmed
    assert failed == [1, 2, 3, 4]
    socket.send_json.assert_awaited_once()
