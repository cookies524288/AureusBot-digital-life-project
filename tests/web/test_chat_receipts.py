"""Web delivery settles once per part, even across slow or disconnected pages."""

import asyncio
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from aureus.channels import WebChannel
from aureus.heartbeat import OutgoingMessage
from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.web.chat_socket import _ChatOutbox, _LiveOutbox, _push
from aureus.web.core_bridge import SameLoopBridge
from tests.channels.test_web import FakeHeartbeat, make_message
from tests.heartbeat.test_main_loop import Factory, ScriptedOrgans, said


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["/clear_soft", "/clear_hard"])
@pytest.mark.parametrize("already_confirmed", [False, True])
async def test_clear_retires_web_reply_after_subscriber_handoff(
    tmp_path: Path, command: str, already_confirmed: bool
) -> None:
    factory = Factory(tmp_path / "chat.db")
    rig = factory.make(organs=ScriptedOrgans("旧草稿", "新回复"), planner_max_rounds=1)
    host = rig.heartbeat
    channel = WebChannel(host)
    bridge = SameLoopBridge()
    queue: asyncio.Queue[OutgoingMessage | LiveEvent] = asyncio.Queue()
    page = _ChatOutbox(queue, bridge, asyncio.get_running_loop())
    channel.subscribe(page.enqueue)
    other: list[OutgoingMessage] = []
    channel.subscribe(other.append)
    host.attach_channel("web", channel.show, confirms_delivery=True)
    host.wake_up()
    try:
        assert channel.send_from_user("旧来信")
        await host.beat()
        await host.wait_for_thought()
        await host.beat()
        [old] = other
        assert old.confirm_delivery and old.report_delivery_failure and old.can_deliver
        assert old.content == "旧草稿" and old.can_deliver()
        assert host.submit(said(command))
        await host.beat()
        assert old.can_deliver()
        if already_confirmed:
            old.confirm_delivery()
            await host.flush_channel_records()
        assert channel.send_from_user(command)
        await host.beat()
        assert not old.can_deliver()
        if not already_confirmed:
            old.report_delivery_failure("撤销")
        assert channel.send_from_user("新来信")
        await host.beat()
        await host.wait_for_thought()
        await host.beat()
        socket, sessions = AsyncMock(), AsyncMock()
        sessions.touch.side_effect = [True, True, True, False]
        queue.put_nowait(LiveEvent("round"))
        await _push(
            socket,
            queue,
            page,
            sessions,
            "synthetic",
            LiveEventHub(),
            None,
            _LiveOutbox(queue, 8, 1),
            False,
            bridge,
        )
        await page.finish()
        await host.flush_channel_records()
        command_ack, fresh = [call.args[0]["content"] for call in socket.send_json.await_args_list]
        assert "已清除" in command_ack and fresh == "新回复"
        assert len(rig.records("reply_delivery_failed")) == int(not already_confirmed)
        assert len(rig.records("reply_delivered")) == 1 + int(already_confirmed)
        assert not host._reply_outbox.pending
    finally:
        await page.finish()
        await host.shut_down()
        factory.close()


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
