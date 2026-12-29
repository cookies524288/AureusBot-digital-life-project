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
from aureus.heartbeat.perception import (
    FORWARD_PENDING,
    FORWARD_UNSUPPORTED,
    ForwardLayer,
    same_image_source,
    select_forward_layer,
)

from .onebot import message_text
from .onebot_transport import OneBotError
from .qq_inbox import display_name
from .qq_rich import forward_layer, forward_preview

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
            _start_lookup(channel, message, route)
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


type _Selection = tuple[int, tuple[int, ...]]
type ForwardResults = dict[_Selection, str | None]
_STALE = "合并转发原件已失效或当前不可读取。"
_CONNECTION = "QQ 连接不可用或已更换，无法读取合并转发。"
_UNSUPPORTED = "这层合并转发仅包含暂不支持的内容。"


async def read_merged_forward(
    channel: QQChannel, original: InboxMessage, position: int, path: tuple[int, ...] = ()
) -> str | None:
    """Join admission or another deliberate read without retrying a shared failed lookup."""
    route = original.perception.route
    if route is None or channel._inbox_store is None or not channel._allows_route(route):
        return _STALE
    selection = position, path
    socket = channel._transport.socket
    while True:
        task = channel._fetching.get(original.id)
        if task is None:
            task = _start_lookup(channel, original, route, selection)
            if task is None:
                return _CONNECTION if socket is None else "QQ 合并转发查询繁忙或已停止。"
        # Let the registry's completion callback run even if we joined a finished task.
        await asyncio.wait((task,))
        if channel._transport.socket is not socket or channel._closing:
            return _CONNECTION
        if not channel._allows_route(route):
            return _STALE
        results = task.result()
        if selection in results:
            return results[selection]


def _admission_resources(message: InboxMessage) -> dict[_Selection, str]:
    resources: dict[_Selection, str] = {}
    tickets: set[str] = set()
    for item in message.perception.components:
        if (
            item.kind == "forward"
            and item.forward_id
            and item.text in FORWARD_PENDING
            and (item.forward_id in tickets or len(tickets) < _FORWARD_LOOKUP_LIMIT)
        ):
            tickets.add(item.forward_id)
            resources[item.position, ()] = item.forward_id
    return resources


def _start_lookup(
    channel: QQChannel,
    message: InboxMessage,
    route: MessageRoute,
    selection: _Selection | None = None,
) -> asyncio.Task[ForwardResults] | None:
    socket = channel._transport.socket
    if channel._closing or socket is None or len(channel._fetching) >= channel._OUTGOING_LIMIT:
        return None
    resources = _admission_resources(message) if selection is None else {}
    if selection is None and not resources:
        return None
    task = asyncio.create_task(
        _fetch_forward(channel, socket, message, route, resources, selection)
    )
    channel._fetching[message.id] = task
    task.add_done_callback(lambda _: channel._fetching.pop(message.id))
    return task


def _selected(message: InboxMessage, selection: _Selection) -> ForwardLayer | str:
    position, path = selection
    for item in message.perception.components:
        if item.kind == "forward" and item.position == position:
            return select_forward_layer(item, path)
    return _STALE


async def _request_nodes(
    channel: QQChannel, socket: ClientConnection, identifier: str
) -> list[Any] | str:
    try:
        data = await channel._transport.call(socket, "get_forward_msg", {"id": identifier})
    except (OneBotError, OSError, TimeoutError, WebSocketException) as error:
        logger.warning("QQ 合并转发读取失败（%s）", type(error).__name__)
        return "QQ 合并转发资源请求失败。"
    nodes = data.get("messages", data.get("message"))
    if nodes is None or nodes == []:
        return "QQ 未返回这层合并转发的消息节点。"
    return nodes if isinstance(nodes, list) else _UNSUPPORTED


async def _fetch_forward(
    channel: QQChannel,
    socket: ClientConnection,
    message: InboxMessage,
    route: MessageRoute,
    resources: dict[_Selection, str],
    selection: _Selection | None,
) -> ForwardResults:
    store = channel._inbox_store
    assert store is not None

    def current() -> bool:
        return (
            not channel._closing
            and channel._transport.socket is socket
            and channel._allows_route(route)
        )

    try:
        if selection is not None:
            fresh = await asyncio.to_thread(
                store.get_learning_original, message.conversation, message.id
            )
            if fresh is None or not same_image_source(fresh.perception, message.perception):
                return {selection: _STALE}
            message = fresh
            layer = _selected(message, selection)
            if isinstance(layer, str):
                return {selection: layer}
            if layer.text not in FORWARD_PENDING:
                return {selection: _UNSUPPORTED if layer.text == FORWARD_UNSUPPORTED else None}
            if not layer.forward_id:
                return {selection: "这层合并转发没有可用的资源标识。"}
            resources[selection] = layer.forward_id

        resolved: dict[str, list[Any]] = {}
        failures: dict[str, str] = {}
        for identifier in dict.fromkeys(resources.values()):
            if not current():
                return dict.fromkeys(resources, _STALE)
            nodes = await _request_nodes(channel, socket, identifier)
            if isinstance(nodes, str):
                failures[identifier] = nodes
            else:
                resolved[identifier] = nodes
        results: ForwardResults = {
            key: failures[ticket] for key, ticket in resources.items() if ticket in failures
        }
        if resolved:
            return results | await asyncio.to_thread(
                apply_forward_data, store, message, resolved, current, selection
            )
        return results
    except (SQLiteError, WriteGateTimeoutError):
        logger.exception("QQ 合并转发原件读写失败")
        return dict.fromkeys(
            [selection] if selection is not None else resources, "合并转发原件读写失败。"
        )


def _replace_child(
    children: tuple[ForwardLayer, ...], path: tuple[int, ...], layer: ForwardLayer
) -> tuple[ForwardLayer, ...]:
    index = path[0] - 1
    if len(path) > 1:
        parent = children[index]
        layer = replace(parent, children=_replace_child(parent.children, path[1:], layer))
    return (*children[:index], layer, *children[index + 1 :])


def apply_forward_data(
    store: InboxStore,
    message: InboxMessage,
    resolved: dict[str, list[Any]],
    current: Callable[[], bool],
    selection: _Selection | None = None,
) -> ForwardResults:
    """Append quoted media and update only the selected layer, keeping parent previews folded."""
    source = message.perception
    components = list(source.components)
    attachments = list(source.attachments)
    results: ForwardResults = {}
    for index, item in enumerate(components):
        if item.kind != "forward" or (selection is not None and selection[0] != item.position):
            continue
        path = selection[1] if selection else ()
        target = select_forward_layer(item, path)
        if isinstance(target, str) or target.text not in FORWARD_PENDING:
            continue
        if not target.forward_id or target.forward_id not in resolved:
            continue
        nodes = resolved[target.forward_id]
        start = len(attachments)
        layer = forward_layer(nodes, attachments, depth=len(path))
        indices = (*(item.attachment_indices or ()), *range(start, len(attachments)))
        if path:
            child = replace(layer, forward_id=target.forward_id)
            components[index] = replace(
                item,
                forward_children=_replace_child(item.forward_children or (), path, child),
                attachment_indices=indices,
            )
        else:
            components[index] = replace(
                item,
                text=layer.text,
                forward_children=layer.children,
                forward_media_slots=layer.media_slots,
                forward_preview=forward_preview(nodes),
                attachment_indices=indices,
            )
        results[item.position, path] = _UNSUPPORTED if layer.text == FORWARD_UNSUPPORTED else None
    updated = replace(
        source,
        content=message_text(tuple(components)),
        components=tuple(components),
        attachments=tuple(attachments),
    )
    if not store.enrich_forwards(message, updated, current=current):
        return dict.fromkeys(results, _STALE)
    return results
