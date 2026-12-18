"""归档 QQ 已送达消息和戳一戳通知（D326）。"""

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Any

from aureus.common.qq_names import normalize_qq_name as display_name
from aureus.common.qq_names import qq_sender_label
from aureus.heartbeat import MessageRoute, OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore

from .onebot import message_id, read_message_segments

logger = logging.getLogger(__name__)


def group_level(value: object) -> str | None:
    """群等级只接受 OneBot 提供的十进制整数，保留其原始数字。"""
    if isinstance(value, str):
        value = value.strip()
        return value if value.isascii() and value.isdecimal() else None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return str(value)
    return None


def describe_poke(
    perception: Perception, route: MessageRoute, payload: dict[str, Any], bot_names: Sequence[str]
) -> Perception:
    """根据通知与自身身份生成可供界面和上下文共同使用的文案。"""
    component = perception.components[0]
    sender = payload.get("sender")
    actor_name = (
        qq_sender_label(
            sender.get("nickname"), sender.get("card") if route.kind == "group" else None
        )
        if isinstance(sender, dict)
        else ""
    )
    bot_name = next((name.strip() for name in bot_names if name.strip()), "")
    if perception.sender_id == route.account_id:
        actor_name = bot_name or actor_name
    target_name = display_name(payload.get("target_name"))
    if component.target_account_id == route.account_id:
        target_name = bot_name or target_name
    target_name = target_name or component.target_account_id or "对方"
    component = replace(component, target_name=target_name)
    return replace(
        perception,
        content=f"{actor_name or perception.sender_id}{component.action or '戳了戳'}"
        f"{target_name}{component.suffix or ''}",
        components=(component,),
    )


async def save_delivered(
    store: InboxStore | None,
    on_message: Callable[[InboxMessage], Awaitable[None] | None] | None,
    message: OutgoingMessage,
    route: MessageRoute,
    receipt_id: object,
    segments: object,
    *,
    direction: str = "outgoing",
) -> None:
    """用平台回执写入收件箱，提交后通知实时订阅。"""
    if store is None:
        return
    identifier = message_id(receipt_id)
    if identifier is None:
        logger.warning("QQ 发送回执缺少有效消息键，无法归档外发消息")
        return
    text, _, quoted, _, components = read_message_segments(segments, route.account_id)
    perception = Perception(
        message.channel,
        route.account_id,
        "[表情]" if message.emoji_digest is not None else text or message.content or "[图片]",
        message.visibility,
        TrustLevel.VERIFIED_CONTACT,
        route=replace(route, message_id=identifier),
        quoted_message_id=quoted,
        source_message_id=message_id(route.message_id) if message.timeline_id is not None else None,
        components=components,
    )
    save = store.add if direction == "incoming" else store.add_delivered
    saved = await asyncio.to_thread(save, perception, sender_name=message.sender_name)
    if saved is not None and on_message is not None:
        result = on_message(saved)
        if inspect.isawaitable(result):
            await result
