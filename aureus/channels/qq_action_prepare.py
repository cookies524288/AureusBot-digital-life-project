# Adapted from MaiBot 1.4.8 (GPL-3.0), src/maisaka/builtin_tool/context.py
# and src/maisaka/context/image_attachment.py. See THIRD_PARTY.md.
"""Validate QQ actions and prepare media before the channel authorizes the actual write."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import TYPE_CHECKING, Any

from websockets.asyncio.client import ClientConnection

from aureus.common.image_signatures import image_mime
from aureus.heartbeat import MessageRoute, OutgoingMessage, QQChatAction
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, SentMedia
from aureus.heartbeat.perception import same_image_source

from .onebot import account_id, read_message_segments
from .onebot_transport import OneBotError
from .qq_rich import emoji_id

if TYPE_CHECKING:
    from .qq import QQChannel


@dataclass(frozen=True, kw_only=True)
class QQEmojiCallbacks:
    """The channel checks delivery and catalog permissions independently."""

    read: Callable[[str], bytes | None] | None = None
    allows_asset: Callable[[str], bool] | None = None
    record_use: Callable[[str], None] | None = None
    allows_delivery: Callable[[], bool] | None = None


@dataclass(frozen=True)
class PreparedAction:
    """OneBot inputs for the channel's final source and authority checks."""

    method: str = "send_msg"
    params: dict[str, Any] = field(default_factory=dict)
    image: bytes | None = None
    media: SentMedia | None = None
    source: InboxMessage | None = None


def selected_sticker(digest: str, repeat: InboxMessage | None) -> SentMedia:
    """Only an exact repeat has a source. A duel selects a new catalog item."""
    if repeat is None:
        return SentMedia(0, "sticker", digest)
    attachments = repeat.perception.attachments
    if len(attachments) != 1 or attachments[0].kind != "image":
        raise OneBotError("复读消息没有唯一原图")
    return SentMedia(0, "sticker", digest, repeat.id, attachments[0].file_id, 0)


def check_original(source: InboxMessage, original: Callable[[str], InboxMessage]) -> None:
    """Recheck the selected row and sender after media preparation, allowing preview updates."""
    route = source.perception.route
    if route is None:
        raise OneBotError("目标原件没有回址")
    current = original(route.message_id)
    if current.id != source.id or not same_image_source(
        current.perception, source.perception, allow_renames=True
    ):
        raise OneBotError("投递前目标原件已变化")


def bind_image_position(media: SentMedia, segments: list[dict[str, Any]]) -> tuple[SentMedia, ...]:
    """QQ encodes one image per send. A quote may precede it on the wire."""
    positions = [index for index, part in enumerate(segments) if part["type"] == "image"]
    if len(positions) != 1:
        raise OneBotError("已选媒体与 QQ 图片段不匹配")
    return (replace(media, component_position=positions[0]),)


@dataclass(frozen=True)
class PendingUpload:
    """A non-image asset whose upload still requires final authorization."""

    name: str
    data: bytes


async def prepare_action(
    channel: QQChannel,
    socket: ClientConnection,
    key: ConversationKey,
    route: MessageRoute,
    message: OutgoingMessage,
    action: QQChatAction,
    original: Callable[[str], InboxMessage],
    *,
    native: bool,
) -> PreparedAction | PendingUpload | str:
    """Preserve explicit reaction rejections even outside the native tool path."""
    if action.kind == "react":
        if key.kind != "group":
            return "当前 QQ 连接不支持私聊贴表情，未投递。"
        if emoji_id(action.emoji_id) in (None, "0"):
            return "贴表情编号必须是正整数，未投递。"
    if action.kind in {"at", "poke"}:
        return await _prepare_target(channel, socket, key, route, action, original, native=native)
    if action.kind in {"react", "recall", "resend_image"}:
        prepared = await _prepare_original(channel, socket, key, route, message, action, original)
        if prepared.source is None:
            await asyncio.to_thread(original, action.target_id)
        return prepared
    if action.kind == "send_asset":
        return await _prepare_asset(channel, key, action)
    if action.kind in {"group_ban", "group_kick"}:
        return await _prepare_moderation(channel, socket, key, action, original)
    if action.kind == "plus_one":
        await asyncio.to_thread(original, action.target_id)
    return PreparedAction()


async def _prepare_target(
    channel: QQChannel,
    socket: ClientConnection,
    key: ConversationKey,
    route: MessageRoute,
    action: QQChatAction,
    original: Callable[[str], InboxMessage],
    *,
    native: bool,
) -> PreparedAction:
    notice = channel._recent_notices.get((key, route.message_id))
    received_poke = bool(
        notice
        and notice.components[0].kind == "poke"
        and notice.components[0].target_account_id == key.account_id
        and notice.sender_id == action.target_id
    )
    if received_poke:
        if not channel._config.poke_response_enabled:
            raise OneBotError("被戳回应已关闭")
    elif action.source_message_id and (
        original(action.source_message_id).perception.sender_id != action.target_id
    ):
        raise OneBotError("动作对象不是消息来源")
    if key.kind == "group":
        await channel.desktop.verify_member(socket, key, action.target_id)
    elif (
        action.kind != "poke"
        or (not received_poke and not native)
        or action.target_id != key.recipient_id
    ):
        raise OneBotError("私聊只能回戳当前对方")
    if not received_poke and action.source_message_id:
        original(action.source_message_id)
    if action.kind == "poke":
        if channel._poke_cooling_down(channel._sent_pokes.get((key, action.target_id))):
            raise OneBotError("戳一戳仍在冷却")
        params = {"user_id": action.target_id}
        source_group = key.recipient_id if key.kind == "group" else key.temporary_group_id
        if source_group:
            params["group_id"] = source_group

        return PreparedAction("send_poke", params)
    return PreparedAction()


async def _prepare_original(
    channel: QQChannel,
    socket: ClientConnection,
    key: ConversationKey,
    route: MessageRoute,
    message: OutgoingMessage,
    action: QQChatAction,
    original: Callable[[str], InboxMessage],
) -> PreparedAction:
    row = await asyncio.to_thread(original, action.target_id)
    if action.kind == "recall" and (
        row.direction != "outgoing" or row.perception.sender_id != key.account_id
    ):
        raise OneBotError("只能撤回自己的已送达消息")
    if action.kind == "react":
        if action.proactive and (
            action.target_id != route.message_id or row.direction != "incoming"
        ):
            raise OneBotError("随机贴表情只能针对触发它的原消息")
        if row.perception.sender_id != key.account_id:
            await channel.desktop.verify_member(socket, key, row.perception.sender_id)
    verified = await channel.desktop.verified_message_data(socket, key, row)

    if action.kind == "recall":
        return PreparedAction("delete_msg", {"message_id": action.target_id})
    if action.kind == "react":
        return PreparedAction(
            "set_msg_emoji_like",
            {"message_id": action.target_id, "emoji_id": action.emoji_id, "set": True},
        )
    attachments = row.perception.attachments
    index = action.attachment_index
    if (
        type(index) is not int
        or not 0 <= index < len(attachments)
        or attachments[index].kind != "image"
    ):
        raise OneBotError("指定位置没有原图")
    attachment = attachments[index]
    actual = read_message_segments(verified.get("message"), key.account_id)[3]
    if index >= len(actual) or actual[index] != attachment:
        raise OneBotError("QQ 未确认指定位置的原图")
    media = await channel.read_inbox_attachment(row.perception, attachment)
    if media is None:
        raise OneBotError("指定原图已不可用")
    digest = (await asyncio.to_thread(sha256, media[0])).hexdigest()
    if attachment.is_emoji:
        if (
            channel._emoji.read is None
            or channel._emoji.allows_asset is None
            or not channel._allows_emoji(message, route)
        ):
            raise OneBotError("表情原图未获准外发")
        image = await asyncio.to_thread(channel._read_and_prepare_emoji, digest)
        if image is None:
            raise OneBotError("表情原图没有已获准的素材原件")

    else:
        image = await asyncio.to_thread(channel._prepare_outbound_image, media[0])
    selected = SentMedia(
        0, "sticker" if attachment.is_emoji else "resend", digest, row.id, attachment.file_id, index
    )
    return PreparedAction(image=image, media=selected, source=row)


async def _prepare_asset(
    channel: QQChannel,
    key: ConversationKey,
    action: QQChatAction,
) -> PreparedAction | PendingUpload:
    if channel._read_asset is None:
        raise OneBotError("没有已授权素材库")
    asset = await asyncio.to_thread(channel._read_asset, key, action.target_id)
    if asset is None or asset[0] != action.target_id:
        raise OneBotError("当前会话素材未获准")
    name, data = asset

    if image_mime(data):
        digest = (await asyncio.to_thread(sha256, data)).hexdigest()
        return PreparedAction(
            image=await asyncio.to_thread(channel._prepare_outbound_image, data),
            media=SentMedia(0, "asset", digest, asset_name=name),
        )
    return PendingUpload(name, data)


async def _prepare_moderation(
    channel: QQChannel,
    socket: ClientConnection,
    key: ConversationKey,
    action: QQChatAction,
    original: Callable[[str], InboxMessage],
) -> PreparedAction:
    if key.kind != "group":
        raise OneBotError("群管理动作只能在群聊中执行。")
    target = account_id(action.target_id)
    if target is None or target == key.account_id:
        raise OneBotError("请选择当前群内的其他成员。")
    if action.source_message_id and (
        original(action.source_message_id).perception.sender_id != target
    ):
        raise OneBotError("动作对象不是消息来源")
    target_role = await channel.desktop.member_role(socket, key, target, require_other=True)
    bot_role = await channel.desktop.member_role(socket, key, key.account_id, require_other=False)
    if bot_role not in {"owner", "admin"}:
        raise OneBotError("当前账号不是本群管理员，没有权限执行此操作。")
    if target_role == "owner" or (target_role == "admin" and bot_role != "owner"):
        raise OneBotError("没有权限对群主或管理员执行此操作。")
    if action.kind == "group_ban":
        if not 0 <= action.duration_seconds <= 2_592_000:
            raise OneBotError("禁言时长必须在 0 到 2592000 秒之间。")
        method = "set_group_ban"
        params = {
            "group_id": int(key.recipient_id),
            "user_id": int(target),
            "duration": action.duration_seconds,
        }
    else:
        method = "set_group_kick"
        params = {
            "group_id": int(key.recipient_id),
            "user_id": int(target),
            "reject_add_request": bool(action.reject_add_request),
        }

    return PreparedAction(method, params)
