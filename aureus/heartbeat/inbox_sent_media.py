"""Validated source identities for confirmed QQ image segments (D520)."""

import json
import re
from dataclasses import dataclass
from sqlite3 import Connection
from typing import Literal

from aureus.common.qq_media import image_file_id

from .chat_assets import is_image_asset_name
from .inbox_queries import _MESSAGE_COLUMNS, InboxMessage, _message
from .perception import Perception, VisibilityScope, same_image_source


@dataclass(frozen=True)
class SentMedia:
    """One selected source, identified before QQ transport transforms its bytes."""

    component_position: int
    kind: Literal["sticker", "resend", "asset"]
    digest: str
    source_inbox_id: int | None = None
    source_file_id: str | None = None
    source_position: int | None = None
    asset_name: str | None = None

    def __post_init__(self) -> None:
        if (
            type(self.component_position) is not int
            or self.component_position < 0
            or not isinstance(self.digest, str)
            or not re.fullmatch(r"[a-f0-9]{64}", self.digest)
        ):
            raise ValueError("已发送媒体的分段位置或原图摘要无效")
        if (
            self.source_inbox_id is None
            and self.source_file_id is None
            and self.source_position is None
        ):
            if self.kind == "sticker" and self.asset_name is None:
                return
            if (
                self.kind == "asset"
                and isinstance(self.asset_name, str)
                and is_image_asset_name(self.asset_name)
            ):
                return
        elif (
            self.kind in ("resend", "sticker")
            and self.asset_name is None
            and type(self.source_inbox_id) is int
            and self.source_inbox_id > 0
            and image_file_id(self.source_file_id) is not None
            and type(self.source_position) is int
            and self.source_position >= 0
        ):
            return
        raise ValueError("已发送媒体的种类和来源不匹配")


def _check_original(
    database: Connection,
    conversation_id: int,
    visibility: VisibilityScope,
    item: SentMedia,
    expected: InboxMessage | None,
) -> None:
    """Recheck the original inside the same transaction as the receipt."""
    assert item.source_position is not None
    source = database.execute(
        f"""SELECT {_MESSAGE_COLUMNS}, link.digest
           FROM inbox_messages m JOIN inbox_conversations c ON c.id=m.conversation_id
           LEFT JOIN inbox_media_links link ON link.message_id=m.id AND link.position=?
           WHERE m.id=? AND m.conversation_id=? AND m.visibility=?
             AND m.direction IN ('incoming','outgoing') AND m.sender_id != ''""",
        (item.source_position, item.source_inbox_id, conversation_id, visibility),
    ).fetchone()
    if source is not None:
        current = _message(source)
        if expected is not None and (
            current.id != expected.id
            or current.direction != expected.direction
            or not same_image_source(current.perception, expected.perception, allow_renames=True)
        ):
            raise ValueError("已发送媒体的原件已变更")
        attachments = current.perception.attachments
        if item.source_position < len(attachments):
            reference = attachments[item.source_position]
            if (
                reference.kind == "image"
                and reference.file_id == item.source_file_id
                and not reference.forward_sender
                and (item.kind == "sticker" or not reference.is_emoji)
                and source["digest"] in (None, item.digest)
            ):
                return
    raise ValueError("已发送媒体的原件或附件位置已失效")


def insert_sent_media(
    database: Connection,
    conversation_id: int,
    message_id: int,
    perception: Perception,
    direction: str,
    sent_media: tuple[SentMedia, ...],
    media_source: InboxMessage | None,
) -> None:
    """Persist only actual self-sent QQ image positions, never the quoted trigger."""
    route = perception.route
    if (
        direction != "outgoing"
        or perception.channel != "qq"
        or route is None
        or not route.message_id.strip()
        or not route.account_id.strip()
        or not route.recipient_id.strip()
        or route.account_id != perception.sender_id
        or not (
            (
                route.kind == "group"
                and perception.visibility == VisibilityScope.GROUP
                and not route.temporary_group_id
            )
            or (
                route.kind == "private"
                and perception.visibility in (VisibilityScope.PRIVATE, VisibilityScope.USER_ONLY)
            )
        )
    ):
        raise ValueError("已发送媒体的发件人或会话范围无效")
    positions = {part.position for part in perception.components if part.kind == "image"}
    for item in sent_media:
        if item.component_position not in positions:
            raise ValueError("已发送媒体的图片分段不匹配或重复")
        positions.remove(item.component_position)
        if item.source_inbox_id is not None:
            _check_original(database, conversation_id, perception.visibility, item, media_source)
        elif item.kind == "asset" and route.temporary_group_id:
            raise ValueError("已发送媒体不能使用临时私聊素材")
        database.execute(
            """INSERT INTO inbox_sent_media
               (message_id,component_position,kind,digest,source_inbox_id,source_file_id,
                source_position,asset_name) VALUES(?,?,?,?,?,?,?,?)""",
            (
                message_id,
                item.component_position,
                item.kind,
                item.digest,
                item.source_inbox_id,
                item.source_file_id,
                item.source_position,
                item.asset_name,
            ),
        )


def read_sent_media(
    database: Connection, owners: dict[int, InboxMessage]
) -> dict[int, tuple[SentMedia, ...]]:
    """Resolve only requested receipt IDs, rechecking both ends of any original link."""
    records = database.execute(
        f"""SELECT {_MESSAGE_COLUMNS}, s.component_position, s.kind AS media_kind,
                   s.digest, s.source_inbox_id, s.source_file_id, s.source_position, s.asset_name
            FROM json_each(?) requested
            CROSS JOIN inbox_sent_media s ON s.message_id=requested.value
            JOIN inbox_messages m ON m.id=s.message_id
            JOIN inbox_conversations c ON c.id=m.conversation_id
            LEFT JOIN inbox_messages original ON original.id=s.source_inbox_id
            LEFT JOIN inbox_media_links link
                ON link.message_id=original.id AND link.position=s.source_position
            WHERE m.direction='outgoing' AND m.sender_id=c.account_id AND c.platform='qq'
              AND (s.source_inbox_id IS NULL OR (
                   original.conversation_id=m.conversation_id AND original.visibility=m.visibility
                   AND original.direction IN ('incoming','outgoing')
                   AND (link.digest IS NULL OR link.digest=s.digest)))
            ORDER BY m.id,s.component_position""",
        (json.dumps(list(owners)),),
    )
    grouped: dict[int, list[SentMedia]] = {}
    for record in records:
        owner = owners[record["id"]]
        current = _message(record)
        if owner.conversation == current.conversation and owner.perception == current.perception:
            grouped.setdefault(owner.id, []).append(
                SentMedia(
                    record["component_position"],
                    record["media_kind"],
                    record["digest"],
                    record["source_inbox_id"],
                    record["source_file_id"],
                    record["source_position"],
                    record["asset_name"],
                )
            )
    return {identifier: tuple(items) for identifier, items in grouped.items()}
