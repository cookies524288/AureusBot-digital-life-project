"""Commit QQ inbox messages and enrich forwarded content and group names asynchronously."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable
from dataclasses import replace
from sqlite3 import Error as SQLiteError
from typing import TYPE_CHECKING, Any

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import WebSocketException

from aureus.common.sqlite import WriteGateTimeoutError
from aureus.heartbeat import MessageRoute, Perception
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore

from .onebot import message_text
from .onebot_transport import OneBotError
from .qq_inbox import display_name
from .qq_rich import FORWARD_UNAVAILABLE, forward_preview, forward_summary

if TYPE_CHECKING:
    from .qq import QQChannel

logger = logging.getLogger(__name__)
_FORWARD_LOOKUP_LIMIT = 3


async def save_inbox(
    channel: QQChannel,
    perception: Perception,
    route: MessageRoute,
    payload: dict[str, Any],
    *,
    archive: str | None = None,
) -> bool:
    """Persist before starting deferred lookups or notifying the heartbeat."""
    assert channel._inbox_store is not None
    nickname = perception.sender_nickname or ""
    group = route.kind == "group"
    group_id = route.recipient_id
    name = display_name(payload.get("group_name")) if group else nickname
    if group and name:
        channel._group_names[group_id] = name
    sender_name = perception.sender_group_card or nickname
    conversation_name = (name or channel._group_names.get(group_id, "")) if group else name
    try:
        if archive is not None:
            message = await asyncio.to_thread(
                channel._inbox_store.archive,
                perception,
                sender_name=sender_name,
                conversation_name=conversation_name,
                notice=archive == "notice",
            )
        else:
            message = await asyncio.to_thread(
                channel._inbox_store.add,
                perception,
                sender_name=sender_name,
                conversation_name=conversation_name,
            )
    except (SQLiteError, WriteGateTimeoutError):
        logger.exception("QQ 收件箱写入失败")
        return False
    if message is not None:
        if message.direction == "incoming" and message.perception.has_shared_content:
            _resolve_forwards(channel, message, route)
        await channel.attachments.enqueue(message)
        if channel._on_inbox_message is not None:
            result = channel._on_inbox_message(message)
            if inspect.isawaitable(result):
                await result
        socket = channel._transport.socket
        if (
            group
            and socket is not None
            and group_id not in channel._group_names
            and (group_id not in channel._group_lookups)
        ):
            channel._group_lookups[group_id] = asyncio.create_task(
                _lookup_group_name(channel, socket, message.conversation),
                name="aureus-qq-group-name",
            )
    return True


async def _lookup_group_name(
    channel: QQChannel, socket: ClientConnection, key: ConversationKey
) -> None:
    group_id = key.recipient_id
    try:
        data = await channel._transport.call(socket, "get_group_info", {"group_id": group_id})
        name = display_name(data.get("group_name"))
        if name and group_id not in channel._group_names:
            assert channel._inbox_store is not None
            await asyncio.to_thread(
                channel._inbox_store.rename,
                key,
                name,
                current=lambda: group_id not in channel._group_names,
            )
            # A named message may have arrived after commit but before this task resumed.
            channel._group_names.setdefault(group_id, name)
    except (
        OSError,
        TimeoutError,
        WebSocketException,
        OneBotError,
        SQLiteError,
        WriteGateTimeoutError,
    ):
        logger.debug("QQ 群名暂不可用")
    finally:
        channel._group_lookups.pop(group_id, None)


async def read_merged_forward(channel: QQChannel, original: InboxMessage, position: int) -> None:
    """Join pending admission work or resolve only the requested resource on demand."""
    route = original.perception.route
    store = channel._inbox_store
    if route is None or store is None or not channel._allows_route(route):
        return
    key = original.conversation, route.message_id
    if pending := channel._fetching.get(key):
        await asyncio.shield(pending)
    message = await asyncio.to_thread(store.get_message_by_id, original.id)
    if message is None or message.conversation != original.conversation:
        return
    task = _resolve_forwards(channel, message, route, position)
    if task is not None:
        await asyncio.shield(task)


def _resolve_forwards(
    channel: QQChannel, message: InboxMessage, route: MessageRoute, position: int | None = None
) -> asyncio.Task[None] | None:
    """Enrich only a committed envelope. Never wait for a resource on admission."""
    socket = channel._transport.socket
    if channel._closing or socket is None or len(channel._fetching) >= channel._OUTGOING_LIMIT:
        return
    resources = dict.fromkeys(
        item.forward_id
        for item in message.perception.components
        if item.kind == "forward"
        and item.forward_id
        and item.text == FORWARD_UNAVAILABLE
        and (position is None or item.position == position)
    )
    if not resources:
        return
    key = message.conversation, route.message_id
    if key in channel._fetching:
        return channel._fetching[key]
    task = asyncio.create_task(
        _fetch_forward(channel, socket, message, route, list(resources)[:_FORWARD_LOOKUP_LIMIT])
    )
    channel._fetching[key] = task
    task.add_done_callback(lambda _: channel._fetching.pop(key))
    return task


async def _fetch_forward(
    channel: QQChannel,
    socket: ClientConnection,
    message: InboxMessage,
    route: MessageRoute,
    resources: list[str],
) -> None:
    store = channel._inbox_store
    assert store is not None

    def current() -> bool:
        return channel._transport.socket is socket and channel._allows_route(route)

    resolved: dict[str, list[Any]] = {}
    for identifier in resources:
        if not current():
            return
        try:
            data = await channel._transport.call(socket, "get_forward_msg", {"id": identifier})
        except (OneBotError, OSError, TimeoutError, WebSocketException) as error:
            logger.warning("QQ 合并转发读取失败（%s）", type(error).__name__)
            continue
        nodes = data.get("messages", data.get("message"))
        if isinstance(nodes, list) and nodes:
            resolved[identifier] = nodes
    if not resolved or not current():
        return
    try:
        await asyncio.to_thread(apply_forward_data, store, message, resolved, current)
    except (SQLiteError, WriteGateTimeoutError):
        logger.exception("QQ 合并转发预览保存失败")


def apply_forward_data(
    store: InboxStore,
    message: InboxMessage,
    resolved: dict[str, list[Any]],
    current: Callable[[], bool],
) -> None:
    """Append forward media without changing the positions of the sender's attachments."""
    source = message.perception
    components = list(source.components)
    attachments = list(source.attachments)
    for index, item in enumerate(components):
        if (
            item.kind != "forward"
            or item.text != FORWARD_UNAVAILABLE
            or not item.forward_id
            or item.forward_id not in resolved
        ):
            continue
        start = len(attachments)
        nodes = resolved[item.forward_id]
        components[index] = replace(
            item,
            text=forward_summary(nodes, attachments),
            forward_preview=forward_preview(nodes),
            attachment_indices=tuple(range(start, len(attachments))),
        )
    updated = replace(
        source,
        content=message_text(tuple(components)),
        components=tuple(components),
        attachments=tuple(attachments),
    )
    store.enrich_forwards(message, updated, current=current)
