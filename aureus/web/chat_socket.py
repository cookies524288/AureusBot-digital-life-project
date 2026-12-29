"""网页聊天 WebSocket 的单连接协议与订阅生命周期。"""

import asyncio
import json
import logging
from collections.abc import Callable
from contextlib import ExitStack, suppress
from dataclasses import asdict
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from aureus.channels import WebChannel
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat import InboundQueueFullError, OutgoingMessage
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.live import (
    TOPIC_INBOX,
    TOPIC_PING,
    TOPIC_RESYNC,
    TOPIC_ROUND,
    LiveEvent,
    LiveEventHub,
)

from .core_bridge import Bridge, BridgeError, CoreBusy, CoreNotRunning, CoreTimeout
from .session import SessionStore

logger = logging.getLogger(__name__)

MAX_CHAT_REQUEST_ID = 2**53 - 1
WS_POLICY_VIOLATION = 1008
OUTBOX_LIMIT = 256
LIVE_OUTBOX_RESERVE = 64
SESSION_RECHECK_SECONDS = 30.0
WS_PING_INTERVAL_SECONDS = 30.0
CORE_BUSY_DETAIL = "核心正忙，未开始执行，可以稍后重试"
CORE_NOT_RUNNING_DETAIL = "核心没有运行，暂时无法处理这个请求"
CORE_TIMEOUT_DETAIL = "已提交，结果未确认，请稍后查看"


class _LiveOutbox:
    """实时事件限额入队，过载时请求网页重同步（D202）。"""

    def __init__(
        self, outbox: asyncio.Queue[OutgoingMessage | LiveEvent], limit: int, reserve: int
    ) -> None:
        self._outbox = outbox
        self._limit = limit
        self._reserve = reserve
        self._resync_queued = False
        self._resync_lost = False

    def enqueue(self, event: LiveEvent) -> None:
        if event.topic == TOPIC_RESYNC:
            self._request_resync()
            return
        if self._outbox.qsize() >= self._limit - self._reserve:
            logger.debug("网页收得太慢，丢掉一条实时事件")
            self._request_resync()
            return
        try:
            self._outbox.put_nowait(event)
        except asyncio.QueueFull:
            logger.debug("网页收得太慢，丢掉一条实时事件")
            self._request_resync()

    def _request_resync(self) -> None:
        if self._resync_queued or self._resync_lost:
            return
        try:
            self._outbox.put_nowait(LiveEvent(TOPIC_RESYNC))
            self._resync_queued = True
        except asyncio.QueueFull:
            self._resync_lost = True

    def take_lost_resync(self) -> bool:
        lost = self._resync_lost
        self._resync_lost = False
        return lost

    def resync_sent(self) -> None:
        self._resync_queued = False


class _CrossThreadDelivery:
    """从核心线程安全投递到网页循环，循环关闭时撤销订阅（D203）。"""

    def __init__(
        self, loop: asyncio.AbstractEventLoop, sink: Callable[[Any], None], *, name: str
    ) -> None:
        self._loop = loop
        self._sink = sink
        self._name = name
        self._unsubscribe: Callable[[], None] | None = None

    def set_unsubscribe(self, unsubscribe: Callable[[], None]) -> None:
        self._unsubscribe = unsubscribe

    def __call__(self, item: Any) -> None:
        try:
            self._loop.call_soon_threadsafe(self._sink, item)
        except RuntimeError:
            logger.debug("%s 推送时网页循环已关闭，取消订阅", self._name)
            unsubscribe, self._unsubscribe = self._unsubscribe, None
            if unsubscribe is not None:
                unsubscribe()
            if isinstance(item, OutgoingMessage) and item.report_delivery_failure:
                item.report_delivery_failure("网页连接已关闭，这段回复没有投递。")


class _ChatOutbox:
    """聊天消息的非阻塞入队，队列满时异步回报投递失败。"""

    def __init__(
        self,
        outbox: asyncio.Queue[OutgoingMessage | LiveEvent],
        bridge: Bridge,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self._outbox = outbox
        self._bridge = bridge
        self._loop = loop
        self._background: set[asyncio.Task[None]] = set()
        self._pending: dict[int, OutgoingMessage] = {}
        self._closed = False

    def enqueue(self, message: OutgoingMessage) -> None:
        if self._closed:
            self._fail(message, "网页连接已关闭，这段回复没有投递。")
            return
        try:
            self._outbox.put_nowait(message)
            self._pending[id(message)] = message
        except asyncio.QueueFull:
            logger.debug("网页收得太慢，丢掉一条聊天消息")
            self._fail(message, "网页收得太慢，这段回复没有投递。")

    async def confirm(self, message: OutgoingMessage) -> None:
        self._pending.pop(id(message), None)
        if message.confirm_delivery is not None:
            await wait_for_cleanup(
                self._loop.create_task(
                    self._bridge.run(message.confirm_delivery, name="chat.confirm_delivery")
                )
            )

    def reject(self, message: OutgoingMessage) -> None:
        self._pending.pop(id(message), None)
        self._fail(message, "消息来源或会话已变化，这段回复没有投递。")

    def close(self) -> None:
        # Includes the item removed from the queue during a failed or interrupted send.
        self._closed = True
        for message in self._pending.values():
            self._fail(message, "网页连接已关闭，这段回复没有投递。")
        self._pending.clear()

    async def finish(self) -> None:
        self.close()
        if self._background:
            await asyncio.gather(*self._background)

    def _fail(self, message: OutgoingMessage, reason: str) -> None:
        if message.report_delivery_failure is None:
            return
        task = self._loop.create_task(self._report_failure(message.report_delivery_failure, reason))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _report_failure(self, failure: Callable[[str], None], reason: str) -> None:
        try:
            await self._bridge.run(lambda: failure(reason), name="chat.report_delivery_failure")
        except BridgeError:
            logger.warning("聊天消息投递失败的回执没有送到核心循环", exc_info=True)


def _same_origin(socket: WebSocket) -> bool:
    """确认浏览器握手来源与当前页面主机相同。"""
    origin = socket.headers.get("origin")
    host = socket.headers.get("x-forwarded-host") or socket.headers.get("host")
    return bool(origin and host and urlsplit(origin).netloc == host)


async def _send_error(
    socket: WebSocket, detail: str, request_id: int | None = None, *, code: str | None = None
) -> None:
    payload: dict[str, str | int] = {"type": "error", "detail": detail}
    if request_id is not None:
        payload["request_id"] = request_id
    if code is not None:
        payload["code"] = code
    await socket.send_json(payload)


async def _push(
    socket: WebSocket,
    outbox: asyncio.Queue[OutgoingMessage | LiveEvent],
    chat: _ChatOutbox,
    sessions: SessionStore,
    token: str,
    live: LiveEventHub,
    allows_conversation: Callable[[ConversationKey], bool] | None,
    live_outbox: _LiveOutbox,
    events_subscribed: bool,
    bridge: Bridge,
) -> None:
    """投递聊天与实时事件，登录失效时关闭连接。"""
    loop = asyncio.get_running_loop()
    next_ping = loop.time() + WS_PING_INTERVAL_SECONDS
    try:
        while True:
            timeout = SESSION_RECHECK_SECONDS
            if events_subscribed:
                timeout = min(timeout, max(0.0, next_ping - loop.time()))
            try:
                item = await asyncio.wait_for(outbox.get(), timeout=timeout)
            except TimeoutError:
                item = None
            if not await sessions.touch(token):
                await socket.close(code=WS_POLICY_VIOLATION)
                return
            if live_outbox.take_lost_resync():
                await socket.send_json({"type": "event", "topic": TOPIC_RESYNC, "data": {}})
            if events_subscribed and loop.time() >= next_ping:
                await socket.send_json({"type": "event", "topic": TOPIC_PING, "data": {}})
                next_ping = loop.time() + WS_PING_INTERVAL_SECONDS
            if isinstance(item, LiveEvent):
                if item.topic == TOPIC_RESYNC:
                    live_outbox.resync_sent()
                if not await bridge.run(lambda: live.paused, name="live.paused"):
                    data = dict(item.data)
                    route = data.get("conversation")
                    if (
                        item.topic in (TOPIC_ROUND, TOPIC_INBOX)
                        and isinstance(route, dict)
                        and (
                            allows_conversation is None
                            or not allows_conversation(ConversationKey(**route))
                        )
                    ):
                        if item.topic == TOPIC_INBOX:
                            continue
                        data = {"active": False}
                    await socket.send_json({"type": "event", "topic": item.topic, "data": data})
            elif item is not None:
                if item.can_deliver and not await bridge.run(
                    item.can_deliver, name="chat.can_deliver"
                ):
                    chat.reject(item)
                    continue
                await socket.send_json(
                    {
                        "type": item.kind.value,
                        "sender": item.sender_name,
                        "content": item.content,
                        "channel": item.channel,
                        **({"id": item.timeline_id} if item.timeline_id is not None else {}),
                        **(
                            {"delivery_key": f"{item.timeline_id}:{item.reply_segment}"}
                            if item.timeline_id is not None and item.reply_segment is not None
                            else {}
                        ),
                        **({"time": item.timestamp.isoformat()} if item.timestamp else {}),
                    }
                )
                await chat.confirm(item)
    except Exception:
        logger.debug("网页连接的推送结束", exc_info=True)
    finally:
        chat.close()


async def _listen(
    socket: WebSocket,
    channel: WebChannel,
    sessions: SessionStore,
    token: str,
    bridge: Bridge,
) -> None:
    """收网页来信并回送对应的入队确认或拒绝原因。"""
    while True:
        raw = await socket.receive_text()
        if not await sessions.touch(token):
            await socket.close(code=WS_POLICY_VIOLATION)
            return
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            await _send_error(socket, "消息格式不对。")
            continue
        request_id = payload.get("request_id")
        if "request_id" in payload and (
            type(request_id) is not int or not 1 <= request_id <= MAX_CHAT_REQUEST_ID
        ):
            await _send_error(socket, "请求编号不对。")
            continue
        text = payload.get("text")
        if not isinstance(text, str):
            await _send_error(socket, "消息格式不对。", request_id)
            continue
        message_key = f"web:{uuid4().hex}" if request_id is not None else None
        try:
            accepted = await bridge.run(
                lambda text=text, message_key=message_key: channel.send_from_user(
                    text, source_message_id=message_key
                ),
                name="web.submit",
            )
        except InboundQueueFullError as error:
            await _send_error(socket, str(error), request_id, code="inbound_queue_full")
            continue
        except CoreBusy:
            await _send_error(socket, CORE_BUSY_DETAIL, request_id, code="core_busy")
            continue
        except CoreNotRunning:
            await _send_error(socket, CORE_NOT_RUNNING_DETAIL, request_id)
            continue
        except CoreTimeout:
            await _send_error(socket, CORE_TIMEOUT_DETAIL, request_id, code="core_timeout")
            continue
        except ValueError as error:
            await _send_error(socket, str(error), request_id)
            continue
        if not accepted:
            await _send_error(socket, "正在关闭或维护，这句没有收到。", request_id)
        elif request_id is not None:
            await socket.send_json(
                {"type": "accepted", "request_id": request_id, "message_key": message_key}
            )


def register_chat_socket(
    app: FastAPI,
    channel: WebChannel,
    sessions: SessionStore,
    live: LiveEventHub,
    bridge: Bridge,
    allows_conversation: Callable[[ConversationKey], bool] | None,
    *,
    password_is_default: Callable[[], bool],
    inbox: InboxStore | None = None,
) -> None:
    """注册网页实时连接路由，并为每条连接管理订阅生命周期。"""

    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:
        token = socket.cookies.get("aureus_session", "")
        if not _same_origin(socket) or not await sessions.touch(token) or password_is_default():
            await socket.close(code=WS_POLICY_VIOLATION)
            return
        await socket.accept()
        outbox: asyncio.Queue[OutgoingMessage | LiveEvent] = asyncio.Queue(maxsize=OUTBOX_LIMIT)
        live_outbox = _LiveOutbox(outbox, OUTBOX_LIMIT, LIVE_OUTBOX_RESERVE)
        web_loop = asyncio.get_running_loop()
        chat = _ChatOutbox(outbox, bridge, web_loop)
        chat_delivery = _CrossThreadDelivery(web_loop, chat.enqueue, name="聊天")
        unsubscribe = channel.subscribe(chat_delivery)
        chat_delivery.set_unsubscribe(unsubscribe)
        subscriptions = ExitStack()
        events_subscribed = socket.query_params.get("events") == "1"
        if events_subscribed:
            live_delivery = _CrossThreadDelivery(web_loop, live_outbox.enqueue, name="实时事件")
            subscriptions.callback(live.subscribe(live_delivery))

            def media_changed(key: ConversationKey) -> None:
                # 收件箱工作线程提交后同步通知，发送前 _push 会再次检查暂停和会话权限。
                if allows_conversation is None or not allows_conversation(key):
                    return
                if bridge.run_sync(lambda: live.paused, name="live.paused"):
                    return
                live_delivery(
                    LiveEvent(TOPIC_INBOX, {"conversation": asdict(key), "media_changed": True})
                )

            if inbox is not None and allows_conversation is not None:
                subscriptions.callback(inbox.media_changes.subscribe(media_changed))
            live_delivery.set_unsubscribe(subscriptions.close)
        pusher = asyncio.create_task(
            _push(
                socket,
                outbox,
                chat,
                sessions,
                token,
                live,
                allows_conversation,
                live_outbox,
                events_subscribed,
                bridge,
            )
        )
        try:
            await _listen(socket, channel, sessions, token, bridge)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            unsubscribe()
            subscriptions.close()
            pusher.cancel()
            with suppress(asyncio.CancelledError):
                await pusher
            await wait_for_cleanup(asyncio.create_task(chat.finish()))
