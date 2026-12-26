"""Normalize QQ senders, classify originals and archive delivered messages."""

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Any

from aureus.common.qq_names import normalize_qq_name as display_name
from aureus.common.qq_names import qq_sender_label
from aureus.heartbeat import MessageRoute, OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore, SentMedia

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


def with_sender_names(
    perception: Perception, route: MessageRoute, sender: object, *, notice: bool
) -> Perception:
    """Keep QQ account names separate from group-specific labels before dispatch."""
    if not isinstance(sender, dict):
        return perception
    group = route.kind == "group"
    nickname = display_name(sender.get("nickname"))
    card = display_name(sender.get("card")) if group else ""
    return replace(
        perception,
        sender_nickname=nickname or None,
        sender_group_card=card if card and card != nickname else None,
        sender_group_title=(display_name(sender.get("title")) or None)
        if group and not notice
        else None,
        sender_group_level=group_level(sender.get("level")) if group and not notice else None,
    )


def archive_only(perception: Perception) -> bool:
    """Preserve messages without actionable content outside the reply queue."""
    return not perception.attachments and not any(
        (item.kind == "text" and item.text and item.text.strip())
        or (item.kind == "at" and (item.all_members or item.target_account_id))
        or (item.kind in {"face", "forward", "card"} and item.text)
        for item in perception.components
    )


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
    sent_media: tuple[SentMedia, ...] = (),
    media_source: InboxMessage | None = None,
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
    if direction == "incoming":
        if sent_media or media_source is not None:
            raise ValueError("收到的 QQ 消息不能附带外发媒体")
        saved = await asyncio.to_thread(store.add, perception, sender_name=message.sender_name)
    else:
        saved = await asyncio.to_thread(
            store.add_delivered,
            perception,
            sender_name=message.sender_name,
            sent_media=sent_media,
            media_source=media_source,
        )
    if saved is not None and on_message is not None:
        result = on_message(saved)
        if inspect.isawaitable(result):
            await result
