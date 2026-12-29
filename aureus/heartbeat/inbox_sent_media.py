"""Validated source identities for confirmed QQ image segments (D520)."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Literal

from aureus.common.qq_media import image_file_id
from aureus.common.sqlite import read_only_connection

from .chat_assets import is_image_asset_name
from .inbox_notes import attachment_notes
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


class InboxMediaQueries:
    """Bound all internal media lookups to the received page or its persisted links."""

    _path: Path

    def sent_media_for(self, rows: Sequence[InboxMessage]) -> dict[int, tuple[SentMedia, ...]]:
        """Batch current associations for an already authorized page of outgoing messages."""
        owners = {row.id: row for row in rows if row.direction == "outgoing"}
        if not owners:
            return {}
        with read_only_connection(self._path) as database:
            return read_sent_media(database, owners)

    def media_rows_for(
        self, rows: Sequence[InboxMessage], sent: Mapping[int, tuple[SentMedia, ...]]
    ) -> dict[int, InboxMessage]:
        """Return internal notes for the current page and its verified original links."""
        if not rows:
            return {}
        with read_only_connection(self._path) as database:
            return read_media_rows(database, rows, sent)

    def sent_originals_for(
        self, sent: Mapping[int, tuple[SentMedia, ...]]
    ) -> dict[SentMedia, tuple[str, int]]:
        """Look up available resends before verifying the local bytes outside SQLite."""
        if not sent:
            return {}
        with read_only_connection(self._path) as database:
            return read_sent_originals(database, sent)


_SENT_COLUMNS = """s.component_position, s.kind AS media_kind, s.digest,
                   s.source_inbox_id, s.source_file_id, s.source_position, s.asset_name"""


def _selection(row: Row) -> SentMedia:
    return SentMedia(
        row["component_position"],
        row["media_kind"],
        row["digest"],
        row["source_inbox_id"],
        row["source_file_id"],
        row["source_position"],
        row["asset_name"],
    )


def read_sent_media(
    database: Connection, owners: dict[int, InboxMessage]
) -> dict[int, tuple[SentMedia, ...]]:
    """Resolve only requested receipt IDs, rechecking both ends of any original link."""
    records = database.execute(
        f"""SELECT {_MESSAGE_COLUMNS}, {_SENT_COLUMNS}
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
            grouped.setdefault(owner.id, []).append(_selection(record))
    return {identifier: tuple(items) for identifier, items in grouped.items()}


def read_media_rows(
    database: Connection,
    rows: Sequence[InboxMessage],
    sent: Mapping[int, tuple[SentMedia, ...]],
) -> dict[int, InboxMessage]:
    """Recheck page witnesses and fetch confirmed originals in the same bounded read."""
    requested = {row.id: row for row in rows}
    records = database.execute(
        f"""WITH requested(id, owner, position) AS (
                SELECT value, NULL, NULL FROM json_each(?)
                UNION ALL
                SELECT s.source_inbox_id, s.message_id, s.component_position
                FROM json_each(?) ids CROSS JOIN inbox_sent_media s ON s.message_id=ids.value
                WHERE s.source_inbox_id IS NOT NULL)
            SELECT {_MESSAGE_COLUMNS}, r.owner, {_SENT_COLUMNS}
            FROM requested r CROSS JOIN inbox_messages m ON m.id=r.id
            JOIN inbox_conversations c ON c.id=m.conversation_id
            LEFT JOIN inbox_sent_media s ON s.message_id=r.owner AND s.component_position=r.position
            WHERE m.direction IN ('incoming','outgoing')""",
        (json.dumps(list(requested)), json.dumps(list(requested.keys() & sent.keys()))),
    )
    current: dict[int, InboxMessage] = {}
    originals: list[tuple[int, InboxMessage]] = []
    for record in records:
        row = _message(record)
        notes = attachment_notes(row.perception, record["image_notes"], include_catalog=True)
        row = replace(row, attachment_notes=notes)
        if record["owner"] is not None:
            if _selection(record) in sent[record["owner"]]:
                originals.append((record["owner"], row))
            continue
        expected = requested[row.id]
        if (
            row.direction == expected.direction
            and row.conversation == expected.conversation
            and same_image_source(row.perception, expected.perception, allow_renames=True)
        ):
            current[row.id] = row
    permitted: dict[int, InboxMessage] = {}
    for owner, source in originals:
        receipt = current.get(owner)
        if (
            receipt is not None
            and receipt.direction == "outgoing"
            and receipt.conversation == source.conversation
            and receipt.perception.visibility == source.perception.visibility
        ):
            permitted[source.id] = source
    return current | permitted


def read_sent_originals(
    database: Connection, sent: Mapping[int, tuple[SentMedia, ...]]
) -> dict[SentMedia, tuple[str, int]]:
    """Return verification inputs only for the exact surviving source and file link."""
    requested = [owner for owner, items in sent.items() if any(i.kind == "resend" for i in items)]
    if not requested:
        return {}
    records = database.execute(
        f"""SELECT s.message_id, {_SENT_COLUMNS}, a.mime, a.size
           FROM json_each(?) ids CROSS JOIN inbox_sent_media s ON s.message_id=ids.value
           JOIN inbox_messages m ON m.id=s.message_id
           JOIN inbox_messages original ON original.id=s.source_inbox_id
           JOIN inbox_media_links link ON link.message_id=original.id
               AND link.position=s.source_position AND link.file_id=s.source_file_id
               AND link.digest=s.digest
           JOIN inbox_media_assets a ON a.digest=link.digest AND a.available=1
           WHERE s.kind='resend' AND m.direction='outgoing'
               AND original.direction IN ('incoming','outgoing')
               AND original.visibility=m.visibility
               AND original.conversation_id=m.conversation_id""",
        (json.dumps(requested),),
    )
    result: dict[SentMedia, tuple[str, int]] = {}
    for record in records:
        item = _selection(record)
        if item in sent[record["message_id"]]:
            result[item] = record["mime"], record["size"]
    return result
