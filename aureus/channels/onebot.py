"""通道 channels：SnowLuma 正向 OneBot 的消息编解码。

协议参考 snowluma-adapter 1.1.8（GPL-v3.0-or-later）；对应路径见 THIRD_PARTY.md。
"""

import re
from base64 import b64encode
from typing import Any
from uuid import uuid4

from aureus.heartbeat import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    OutgoingMessage,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from aureus.heartbeat.inbox_queries import EMOJI_PLACEHOLDER

from .qq_rich import (
    card_summary,
    emoji_id,
    face_label,
    file_name,
    forward_card,
    forward_preview,
    forward_summary,
    image_reference,
)
from .qq_rich import media_file_id as media_file_id

QQ_CHANNEL_NAME = "qq"
_ACCOUNT_ID = re.compile(r"[1-9][0-9]{0,19}")
_MESSAGE_ID = re.compile(r"-?[1-9][0-9]{0,19}")
_FORWARD_BASE64 = re.compile(r"[A-Za-z0-9+][A-Za-z0-9+/]*={0,2}")


def account_id(value: object) -> str | None:
    """把 OneBot 数字账号规范为人物档案使用的字符串"""
    return _read_id(value, _ACCOUNT_ID)


def message_id(value: object) -> str | None:
    """规范 OneBot 事件或发送回执中的消息键。"""
    return _read_id(value, _MESSAGE_ID)


def _read_id(value: object, pattern: re.Pattern[str]) -> str | None:
    if type(value) not in (int, str):
        return None
    result = str(value)
    return result if pattern.fullmatch(result) else None


def _forward_id(data: dict[str, Any], *, json_card: bool) -> str | None:
    """Only get_forward_msg accepts opaque Base64 IDs containing slashes."""
    primary = ("resid", "id") if json_card else ("id", "resid")
    for key in (*primary, "res_id", "forward_id"):
        value = data.get(key)
        if identifier := media_file_id(value):
            return identifier
        if (
            isinstance(value, str)
            and len(value) <= 256
            and len(value) % 4 == 0
            and _FORWARD_BASE64.fullmatch(value)
        ):
            return value
    return None


def decode_message(payload: dict[str, Any], receiving_account: str) -> Perception | None:
    """从 OneBot 消息事件提取正文、发言者和回投地址"""
    if (
        payload.get("post_type") != "message"
        or account_id(payload.get("self_id")) != receiving_account
    ):
        return None
    sender = payload.get("sender")
    sender_id = account_id(payload.get("user_id"))
    if sender_id is None and "user_id" not in payload and isinstance(sender, dict):
        sender_id = account_id(sender.get("user_id"))
    identifier = message_id(payload.get("message_id"))
    kind = payload.get("message_type")
    group_id = account_id(payload.get("group_id"))
    if not sender_id or sender_id == receiving_account or not identifier:
        return None
    if kind == "group" and group_id:
        route = MessageRoute(receiving_account, "group", group_id, identifier)
        visibility = VisibilityScope.GROUP
    elif kind == "private":
        if payload.get("sub_type") == "group" and group_id is None:
            return None
        route = MessageRoute(receiving_account, "private", sender_id, identifier, group_id)
        visibility = VisibilityScope.PRIVATE
    else:
        return None
    text, mentioned, quoted, attachments, components = read_message_segments(
        payload.get("message"), receiving_account
    )
    if not text:
        if attachments:
            labels = {"image": "[图片]", "record": "[语音]", "file": "[文件]", "video": "[视频]"}
            text = " ".join(
                EMOJI_PLACEHOLDER
                if item.kind == "image" and item.is_emoji
                else labels[item.kind] + item.name
                for item in attachments
            )
        elif any(item.kind == "poke" for item in components):
            text = "[窗口抖动]"
        elif quoted is not None:
            text = "[引用消息]"
        else:
            return None
    timestamp = payload.get("time")
    return Perception(
        QQ_CHANNEL_NAME,
        sender_id,
        text,
        visibility,
        TrustLevel.VERIFIED_CONTACT,
        route=route,
        mentioned=mentioned,
        quoted_message_id=quoted,
        source_timestamp=timestamp if type(timestamp) is int else None,
        source_message_id=f"{receiving_account}:{identifier}",
        attachments=attachments,
        components=components,
    )


def decode_poke_notice(payload: dict[str, Any], receiving_account: str) -> Perception | None:
    """按 SnowLuma 的 notify/poke 事件区分群戳和普通私聊戳，不构造可引用消息。"""
    if (
        payload.get("post_type") != "notice"
        or payload.get("notice_type") != "notify"
        or payload.get("sub_type") != "poke"
        or account_id(payload.get("self_id")) != receiving_account
    ):
        return None
    target = account_id(payload.get("target_id"))
    if "group_id" in payload:
        group = account_id(payload["group_id"])
        if group is None:
            return None
        actor = account_id(payload.get("user_id"))
        if actor is None or target is None:
            return None
        kind, recipient, visibility = "group", group, VisibilityScope.GROUP
    else:
        peer = account_id(payload.get("user_id"))
        actor = account_id(payload.get("sender_id"))
        if (
            peer is None
            or peer == receiving_account
            or {actor, target} != {receiving_account, peer}
        ):
            return None
        kind, recipient, visibility = "private", peer, VisibilityScope.PRIVATE
    timestamp = payload.get("time")
    return Perception(
        QQ_CHANNEL_NAME,
        actor or "",
        f"{actor}{_notice_text(payload.get('action')) or '戳了戳'}{target}"
        f"{_notice_text(payload.get('suffix')) or ''}",
        visibility,
        TrustLevel.UNVERIFIED,
        route=MessageRoute(receiving_account, kind, recipient, f"poke:{uuid4().hex}"),
        source_timestamp=timestamp if type(timestamp) is int else None,
        components=(
            MessageComponent(
                "poke",
                0,
                target_account_id=target,
                action=_notice_text(payload.get("action")),
                suffix=_notice_text(payload.get("suffix")),
            ),
        ),
    )


def decode_recall_notice(payload: dict[str, Any], receiving_account: str) -> Perception | None:
    """解码群/好友撤回；原消息号放在组件，不把通知伪装成原消息。"""
    if (
        payload.get("post_type") != "notice"
        or payload.get("notice_type") not in {"group_recall", "friend_recall"}
        or account_id(payload.get("self_id")) != receiving_account
    ):
        return None
    target = message_id(payload.get("message_id"))
    if target is None:
        return None
    notice_type = payload["notice_type"]
    if notice_type == "group_recall":
        recipient = account_id(payload.get("group_id"))
        actor = account_id(payload.get("operator_id"))
        original = account_id(payload.get("user_id"))
        if not recipient or not actor or not original:
            return None
        kind, visibility = "group", VisibilityScope.GROUP
    else:
        recipient = account_id(payload.get("user_id"))
        original = None
        if not recipient or recipient == receiving_account or payload.get("group_id") is not None:
            return None
        actor = recipient
        kind, visibility = "private", VisibilityScope.PRIVATE
    timestamp = payload.get("time")
    return Perception(
        QQ_CHANNEL_NAME,
        actor,
        "[消息撤回]",
        visibility,
        TrustLevel.UNVERIFIED,
        route=MessageRoute(receiving_account, kind, recipient, f"recall:{target}"),
        source_timestamp=timestamp if type(timestamp) is int else None,
        components=(
            MessageComponent(
                "recall",
                0,
                target_message_id=target,
                target_account_id=original,
                action=notice_type,
            ),
        ),
    )


def decode_reaction_notice(payload: dict[str, Any], receiving_account: str) -> Perception | None:
    """解码 SnowLuma 的群消息贴表情通知，保留目标消息与当前 likes 快照。"""
    if (
        payload.get("post_type") != "notice"
        or payload.get("notice_type") != "group_msg_emoji_like"
        or account_id(payload.get("self_id")) != receiving_account
    ):
        return None
    group = account_id(payload.get("group_id"))
    target = message_id(payload.get("message_id"))
    actor = account_id(payload.get("user_id", payload.get("operator_id")))
    if not group or not target or not actor or actor == receiving_account:
        return None
    likes = payload.get("likes")
    action = payload.get("sub_type")
    if not isinstance(likes, list) or action not in ("add", "remove"):
        return None
    components = []
    for like in likes[:32]:
        if not isinstance(like, dict) or (identifier := emoji_id(like.get("emoji_id"))) is None:
            continue
        count = like.get("count")
        if type(count) is not int or count < 0:
            continue
        components.append(
            MessageComponent(
                "reaction",
                len(components),
                target_message_id=target,
                target_account_id=actor,
                emoji_id=identifier,
                count=count,
                action=action,
            )
        )
    if not components:
        return None
    stamp = payload.get("time") if type(payload.get("time")) is int else None
    signature = ",".join(f"{part.emoji_id}.{part.count}" for part in components)
    return Perception(
        QQ_CHANNEL_NAME,
        actor,
        "[消息表情回应]",
        VisibilityScope.GROUP,
        TrustLevel.UNVERIFIED,
        route=MessageRoute(
            receiving_account,
            "group",
            group,
            f"reaction:{target}:{actor}:{action}:{stamp}:{signature}",
        ),
        source_timestamp=stamp,
        components=tuple(components),
    )


def _notice_text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def message_text(components: tuple[MessageComponent, ...]) -> str:
    """Project each component exactly once, including after resource resolution."""
    parts: list[str] = []
    for item in components:
        if item.kind == "at":
            if item.all_members:
                parts.append("@全体成员 ")
            elif item.target_account_id is not None:
                parts.append(f"@{item.target_account_id} ")
        elif item.kind == "forward":
            parts.append(item.forward_preview or "[合并转发] …")
        elif item.kind in ("text", "face", "card") and item.text:
            parts.append(item.text)
    return "".join(parts).strip()


def read_message_segments(
    message: object, receiving_account: str
) -> tuple[str, bool, str | None, tuple[MediaReference, ...], tuple[MessageComponent, ...]]:
    """提取原始数组的顺序与事实，同时保留心跳使用的正文兼容格式。"""
    if isinstance(message, str):
        return message.strip(), False, None, (), (MessageComponent("text", 0, text=message),)
    if not isinstance(message, list):
        return "", False, None, (), ()
    attachments: list[MediaReference] = []
    components: list[MessageComponent] = []
    mentioned = False
    quoted = None
    for position, segment in enumerate(message):
        if not isinstance(segment, dict) or not isinstance(data := segment.get("data"), dict):
            components.append(MessageComponent("unknown", position))
            continue
        segment_kind = segment.get("type")
        if segment_kind == "json" and (card := forward_card(data)) is not None:
            segment_kind, data = "forward", card
        match segment_kind:
            case "text" if isinstance(text := data.get("text"), str):
                components.append(MessageComponent("text", position, text=text))
            case "at":
                all_members = data.get("qq") == "all"
                target = account_id(data.get("qq"))
                mentioned |= not all_members and target == receiving_account
                components.append(
                    MessageComponent(
                        "at", position, target_account_id=target, all_members=all_members
                    )
                )
            case "reply":
                target_message = message_id(data.get("id"))
                quoted = quoted or target_message
                components.append(
                    MessageComponent("reply", position, target_message_id=target_message)
                )
            case "image" | "record" | "video" | "file" as kind:
                reference = None
                if kind == "image":
                    reference = image_reference(data)
                else:
                    file_value = (
                        data.get("file_id")
                        or (data.get("id") if kind == "file" else None)
                        or data.get("file")
                    )
                    if identifier := media_file_id(file_value):
                        reference = MediaReference(
                            kind,
                            identifier,
                            name=file_name(data.get("name")) if kind in {"video", "file"} else "",
                        )
                index = len(attachments) if reference is not None else None
                if reference is not None:
                    attachments.append(reference)
                components.append(
                    MessageComponent(
                        kind,
                        position,
                        attachment_index=index,
                        text=file_name(data.get("name")) or None,
                    )
                )
            case "face":
                identifier = emoji_id(data.get("id"))
                components.append(
                    MessageComponent(
                        "face",
                        position,
                        text=face_label(identifier, data.get("raw"))
                        if identifier is not None
                        else None,
                        emoji_id=identifier,
                    )
                )
            case "forward":
                start = len(attachments)
                # Only native forwards carry original nodes. A JSON card is a reference.
                json_card = segment["type"] == "json"
                nodes = None if json_card else data.get("content", data.get("messages"))
                summary = forward_summary(nodes, attachments)
                components.append(
                    MessageComponent(
                        "forward",
                        position,
                        text=summary,
                        forward_id=_forward_id(data, json_card=json_card),
                        forward_preview=forward_preview(nodes),
                        attachment_indices=tuple(range(start, len(attachments))),
                    )
                )
            case "json" | "xml":
                summary = card_summary(data)
                components.append(MessageComponent("card", position, text=summary))
            case "poke":
                poke_type = data.get("type")
                components.append(
                    MessageComponent(
                        "poke", position, poke_type=poke_type if type(poke_type) is int else None
                    )
                )
            case _:
                components.append(MessageComponent("unknown", position))
    ordered = tuple(components)
    return message_text(ordered), mentioned, quoted, tuple(attachments), ordered


def encode_message(
    message: OutgoingMessage, route: MessageRoute, *, image: bytes | None = None
) -> dict[str, Any]:
    """按 SnowLuma 的 send_msg 编码；仅按显式请求引用原消息。"""
    action = message.qq_action
    if action is not None and action.kind == "face":
        identifier = emoji_id(action.emoji_id)
        if identifier is None:
            raise ValueError("QQ 原生表情编号无效")
        part = {"type": "face", "data": {"id": identifier}}
    elif action is not None and action.kind == "at":
        target = account_id(action.target_id)
        if target is None or route.kind != "group":
            raise ValueError("QQ @ 只支持群内有效账号")
        part = {"type": "text", "data": {"text": message.content}}
    elif image is not None and (action is None or action.kind in {"resend_image", "send_asset"}):
        part = {
            "type": "image",
            "data": {
                "file": "base64://" + b64encode(image).decode("ascii"),
                **({"sub_type": 1} if message.emoji_digest else {}),
            },
        }
    elif action is not None and action.kind == "plus_one":
        if not message.content.strip():
            raise ValueError("复读动作没有可发送的正文")
        part = {"type": "text", "data": {"text": message.content}}
    elif action is None and message.content.strip():
        part = {"type": "text", "data": {"text": message.content}}
    else:
        raise ValueError("动作没有可发送的消息段")
    segments = [part]
    if message.quote_source:
        segments.insert(0, {"type": "reply", "data": {"id": route.message_id}})
    if action is not None and action.kind == "at":
        segments.insert(int(message.quote_source), {"type": "at", "data": {"qq": action.target_id}})
    params: dict[str, Any] = {"message_type": route.kind, "message": segments}
    if route.kind == "group":
        params["group_id"] = route.recipient_id
    else:
        params["user_id"] = route.recipient_id
        if route.temporary_group_id is not None:
            params["group_id"] = route.temporary_group_id
    return params
