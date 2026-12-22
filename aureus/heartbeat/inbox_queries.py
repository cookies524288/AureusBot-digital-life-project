"""收件箱会话与原件的行映射和只读查询。"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from sqlite3 import Connection, Row
from threading import Lock
from typing import TYPE_CHECKING, Literal, TypeGuard

from aureus.common.inbox_message_schema import INCOMING_MESSAGE, USER_VISIBLE_MESSAGE
from aureus.common.qq_names import normalize_qq_name
from aureus.common.sqlite import read_only_connection

from .perception import (
    ForwardLayer,
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
    same_image_source,
)

if TYPE_CHECKING:
    from aureus.timeline import TimelineRecord

logger = logging.getLogger(__name__)

_KEY = (
    "platform = ? AND account_id = ? AND kind = ? AND recipient_id = ? AND temporary_group_id = ?"
)
_UNREAD = f"m.{INCOMING_MESSAGE} AND m.id > COALESCE(c.last_read_id, 0)"
USER_VISIBLE_INBOX_MESSAGE = f"m.{USER_VISIBLE_MESSAGE}"
HEARD_LIMIT = 1_000
_SUMMARY_MESSAGE = f"{USER_VISIBLE_INBOX_MESSAGE} AND m.direction IN ('incoming', 'outgoing')"
_PREVIEW_LENGTH = 80
_AFFINITY_WINDOW = 64
_AFFINITY_GAP = timedelta(minutes=30)
_AFFINITY_PER_TURN = 5
_AFFINITY_MAX = 100
_MEDIA_LABELS = {"image": "图片", "record": "语音", "file": "文件", "video": "视频"}
EMOJI_PLACEHOLDER = "【表情包】"
_MESSAGE_COLUMNS = f"""
m.*, c.platform, c.account_id, c.kind, c.recipient_id, c.temporary_group_id, c.name,
       NOT ({_UNREAD}) AS is_read
"""
_MESSAGES = f"""
SELECT {_MESSAGE_COLUMNS}
FROM inbox_messages m JOIN inbox_conversations c ON c.id = m.conversation_id
"""


def _affinity_projection(visibility: str) -> str:
    """Limit the route by visible inbox IDs before checking interaction evidence (D406)."""
    return f""", (
        SELECT json_group_array(json_array(direction, arrived))
        FROM (
            SELECT m.direction, m.sender_id, m.trust,
                   COALESCE(m.received_at, m.timestamp) AS arrived
            FROM inbox_messages m WHERE m.conversation_id = c.id{visibility}
            ORDER BY m.id DESC LIMIT {_AFFINITY_WINDOW}
        ) recent
        WHERE (recent.direction = 'outgoing' AND recent.sender_id = c.account_id)
           OR (recent.direction = 'incoming' AND recent.sender_id != c.account_id
               AND recent.trust IN ('{TrustLevel.VERIFIED_CONTACT}', '{TrustLevel.VERIFIED_USER}'))
    ) AS affinity_evidence"""


def _conversation_affinity(evidence: str) -> int:
    """Count changes of side, preserving the full precision of receipt times."""
    rows: list[tuple[str, str]] = json.loads(evidence)
    turns = sum(
        1
        for (side, at), (other, previous) in pairwise(rows)
        if side != other
        and abs(datetime.fromisoformat(at) - datetime.fromisoformat(previous)) <= _AFFINITY_GAP
    )
    return min(_AFFINITY_MAX, _AFFINITY_PER_TURN * turns)


@dataclass(frozen=True)
class ConversationKey:
    """平台账号下的群聊、普通私聊或临时私聊。"""

    platform: str
    account_id: str
    kind: str
    recipient_id: str
    temporary_group_id: str | None = None

    @classmethod
    def from_perception(cls, perception: Perception) -> ConversationKey:
        """从已通过通道范围检查的感知提取会话。"""
        route = perception.route
        if route is None:
            raise ValueError("收件箱感知必须有回投地址")
        return cls(
            perception.channel,
            route.account_id,
            route.kind,
            route.recipient_id,
            route.temporary_group_id,
        )

    def parameters(self) -> tuple[str, ...]:
        """SQLite 使用空串表示没有临时群号，保证唯一键可比较。"""
        return (
            self.platform,
            self.account_id,
            self.kind,
            self.recipient_id,
            self.temporary_group_id or "",
        )

    def language_scope_key(self) -> str:
        """以完整路由区分平台、账号、群聊和私聊，不以名称或群号猜测。"""
        return json.dumps(self.parameters(), separators=(",", ":"))

    @classmethod
    def from_scope_key(cls, value: str) -> ConversationKey:
        """读回本系统保存的完整会话键，不用显示名配对。"""
        platform, account_id, kind, recipient_id, temporary_group_id = json.loads(value)
        return cls(platform, account_id, kind, recipient_id, temporary_group_id or None)


@dataclass(frozen=True)
class InboxConversation:
    """会话列表中的名称、未读数量和最新消息。"""

    key: ConversationKey
    name: str
    unread_count: int
    last_message_id: int
    last_timestamp: datetime
    last_message_preview: str | None = None
    avatar_message_id: int | None = None
    conversation_affinity: int = 0


@dataclass(frozen=True)
class InboxMessage:
    """保存后可重建原始感知的收件箱条目。"""

    id: int
    conversation: ConversationKey
    perception: Perception
    sender_name: str
    conversation_name: str
    timestamp: datetime
    status: str
    direction: str = "incoming"
    # 消息实际收到的时刻（D142）：防抖按它算批次起点，不用平台给的发送时间。
    received_at: datetime | None = None
    attachment_notes: tuple[InboxImageNote | None, ...] = ()

    @property
    def bot_sender_name(self) -> str:
        """Prefer the original nickname, retaining the historic display when unavailable."""
        return self.perception.sender_nickname or self.sender_name

    @property
    def media_notes(self) -> tuple[str, ...]:
        """Render visible descriptions without losing positions or forward attribution."""
        result: list[str] = []
        for position, note in enumerate(self.attachment_notes):
            item = self.perception.attachments[position]
            if item.forward_sender and self.perception.has_shared_content:
                continue
            label = "表情包" if item.is_emoji else _MEDIA_LABELS[item.kind]
            text = note.value if note else "没有已取得的说明"
            if item.forward_sender:
                text = f"[转发引文 · {item.forward_sender}] {text}"
            result.append(f"[附件 {position + 1} · {label}] {text}")
        return tuple(result)

    def live_media_notes(self) -> tuple[tuple[int, str], ...]:
        """Render only resolved attachment notes for live chat and viewport context."""
        result: list[tuple[int, str]] = []
        for position, note in enumerate(self.attachment_notes):
            if note is None or not note.value.strip():
                continue
            item = self.perception.attachments[position]
            if item.forward_sender and self.perception.has_shared_content:
                continue
            prefix = f"[转发引文 · {item.forward_sender}] " if item.forward_sender else ""
            if item.is_emoji:
                text = f"{prefix}{EMOJI_PLACEHOLDER}{note.value}"
            elif item.kind == "image":
                text = f"{prefix}[图片：{note.value}]"
            else:
                text = f"{prefix}[附件 {position + 1} · {_MEDIA_LABELS[item.kind]}] {note.value}"
            result.append((position, text))
        return tuple(result)


def legacy_attachment_placeholders(perception: Perception) -> list[str]:
    """Recognize legacy OneBot attachment-only projections where emojis used [图片]."""
    return [f"[{_MEDIA_LABELS[item.kind]}]{item.name}" for item in perception.attachments]


def attachment_placeholders(perception: Perception) -> list[str]:
    """Recognize OneBot's attachment-only projection, distinguishing emojis from images."""
    return [
        EMOJI_PLACEHOLDER
        if item.kind == "image" and item.is_emoji
        else f"[{_MEDIA_LABELS[item.kind]}]{item.name}"
        for item in perception.attachments
    ]


def has_embedded_quotation(text: str) -> bool:
    """Legacy records without component boundaries cannot attribute these excerpts."""
    return any(marker in text for marker in _SHARED_MARKERS)


def authored_text(perception: Perception) -> str:
    """Keep original text runs separate across embedded QQ material (D419)."""
    if perception.channel != "qq":
        return perception.content
    if not perception.components:
        if (
            perception.content == " ".join(attachment_placeholders(perception))
            or perception.content == " ".join(legacy_attachment_placeholders(perception))
            or has_embedded_quotation(perception.content)
        ):
            return ""
        return perception.content
    parts: list[str] = []
    for part in perception.components:
        parts.append((part.text or "") if part.kind == "text" else "\n")
    return "".join(parts).strip()


_SHARED_MARKERS = (
    "[合并转发]",
    "[合并转发引文开始",
    "[合并转发：未取得转发内容]",
    "[分享卡片引文开始",
)


@dataclass(frozen=True)
class InboxImageNote:
    """原件某一位置已经取得的说明，或只能用于查询表情库的摘要。"""

    source: Literal["vlm", "emoji_catalog", "voice", "document", "video"]
    value: str
    exact_emoji: bool = False


type AttachmentSnapshot = tuple[Perception, MediaReference, InboxImageNote | None]


def matches_attachment_snapshot(
    snapshot: AttachmentSnapshot | None, source: Perception, attachment: MediaReference
) -> TypeGuard[AttachmentSnapshot]:
    """Validate a visible attachment before using its pixels or caption."""
    return (
        snapshot is not None
        and snapshot[1] == attachment
        and same_image_source(snapshot[0], source, allow_renames=True)
    )


def _parse_notes(raw: str) -> dict[str, object]:
    try:
        notes = json.loads(raw)
        if not isinstance(notes, dict):
            raise ValueError("image_notes 不是对象")
        return notes
    except (TypeError, ValueError):
        logger.warning("收件箱图片说明格式损坏，按无说明处理")
        return {}


def read_attachment_note(raw: str | dict[str, object], position: int) -> InboxImageNote | None:
    """Read a saved note at its original position after validating its source and shape."""
    try:
        notes = _parse_notes(raw) if isinstance(raw, str) else raw
        note = notes.get(str(position))
        if note is None:
            return None
        if (
            isinstance(note, list)
            and len(note) == 2
            and note[0] in {"vlm", "emoji_catalog", "emoji_exact", "voice", "document", "video"}
            and isinstance(note[1], str)
        ):
            if note[0] == "emoji_exact":
                return InboxImageNote("emoji_catalog", note[1], exact_emoji=True)
            return InboxImageNote(note[0], note[1])
        raise ValueError("image_notes 条目格式不对")
    except (TypeError, ValueError):
        logger.warning("收件箱图片说明格式损坏，按无说明处理")
        return None


def _attachment_data(item: MediaReference) -> tuple[str | bool, ...]:
    base = (item.kind, item.file_id, item.is_emoji)
    if item.forward_sender:
        return (*base, item.name, item.forward_sender)
    return (*base, item.name) if item.name else base


def _note_source(item: MediaReference) -> str:
    return {
        "image": "emoji_catalog" if item.is_emoji else "vlm",
        "record": "voice",
        "file": "document",
        "video": "video",
    }[item.kind]


def _note_matches(item: MediaReference, source: str) -> bool:
    return (
        source == _note_source(item)
        or (item.kind == "image" and item.is_emoji and source == "vlm")
        or (item.kind == "file" and source in ("voice", "vlm", "video"))
    )


def _history_notes(perception: Perception, raw: str) -> tuple[InboxImageNote | None, ...]:
    if not perception.attachments:
        return ()
    notes = _parse_notes(raw)
    result: list[InboxImageNote | None] = []
    for position, item in enumerate(perception.attachments):
        note = read_attachment_note(notes, position)
        if (
            note is None
            or note.source == "emoji_catalog"
            or not note.value.strip()
            or not _note_matches(item, note.source)
        ):
            note = None
        result.append(note)
    return tuple(result)


def _conversation(row: Row) -> ConversationKey:
    return ConversationKey(
        row["platform"],
        row["account_id"],
        row["kind"],
        row["recipient_id"],
        row["temporary_group_id"] or None,
    )


def _find_visible_message(
    database: Connection, conversation: ConversationKey, identifier: int
) -> Row | None:
    return database.execute(
        f"{_MESSAGES} WHERE {_KEY} AND {USER_VISIBLE_INBOX_MESSAGE} AND m.id = ? "
        "AND m.direction != 'recalled'",
        (*conversation.parameters(), identifier),
    ).fetchone()


def _message(row: Row, *, history_notes: bool = False) -> InboxMessage:
    key = _conversation(row)
    nickname = normalize_qq_name(row["sender_nickname"]) if key.platform == "qq" else ""
    card = normalize_qq_name(row["sender_name"]) if nickname and key.kind == "group" else ""
    components = json.loads(row["components"])
    content = row["content"]
    for component in components:
        # Older D371 rows stored the full quotation in both columns. Keep the
        # private component but fold the redundant copy on every bot-facing read.
        if component.get("kind") == "forward" and (body := component.get("text")):
            if body.startswith("[合并转发引文开始"):
                first = body.split("\n", 2)[1:2]
                preview = first[0].partition("：")[2][:5] if first else ""
                content = content.replace(body.rstrip(), f"[合并转发] {preview}…", 1)
            elif body == "[合并转发：未取得转发内容]":
                content = content.replace(body, "[合并转发] …", 1)
        if component.get("forward_children") is not None:
            component["forward_children"] = ForwardLayer.from_children(
                component["forward_children"]
            )
        if component.get("attachment_indices") is not None:
            component["attachment_indices"] = tuple(component["attachment_indices"])
    perception = Perception(
        key.platform,
        row["sender_id"],
        content,
        VisibilityScope(row["visibility"]),
        TrustLevel(row["trust"]),
        route=MessageRoute(
            key.account_id, key.kind, key.recipient_id, row["message_id"], key.temporary_group_id
        ),
        mentioned=bool(row["mentioned"]),
        quoted_message_id=row["quoted_message_id"],
        source_timestamp=row["source_timestamp"],
        source_message_id=row["source_message_id"],
        attachments=tuple(MediaReference(*value) for value in json.loads(row["attachments"])),
        components=tuple(MessageComponent(**value) for value in components),
        sender_group_title=row["sender_group_title"],
        sender_group_level=row["sender_group_level"],
        sender_nickname=nickname or None,
        sender_group_card=card if card and card != nickname else None,
    )
    return InboxMessage(
        row["id"],
        key,
        perception,
        row["sender_name"],
        row["name"],
        datetime.fromisoformat(row["timestamp"]),
        "read" if row["is_read"] else "unread",
        row["direction"],
        datetime.fromisoformat(row["received_at"]) if row["received_at"] else None,
        _history_notes(perception, row["image_notes"]) if history_notes else (),
    )


class ExclusionWatermark:
    """Mirror committed exclusions for delivery callbacks that cannot await database reads."""

    def __init__(self, connection: Connection) -> None:
        self._lock = Lock()
        self._revision = self.read(connection)
        self._cleanup = 0
        self._checked = 0
        self.read_cleanup(connection)

    @staticmethod
    def read(connection: Connection) -> int:
        """Read the authoritative cursor in the caller's transaction."""
        return connection.execute(
            "SELECT COALESCE(MAX(rowid), 0) FROM inbox_history_exclusions"
        ).fetchone()[0]

    def read_cleanup(self, connection: Connection) -> int:
        """Scan only new exclusions, including cleanups written through another store."""
        with self._lock:
            checked = self._checked
        latest = self.read(connection)
        if latest > checked:
            cleanup = connection.execute(
                "SELECT COALESCE(MAX(rowid), 0) FROM inbox_history_exclusions "
                "WHERE rowid > ? AND rowid <= ? AND source != 'recalled'",
                (checked, latest),
            ).fetchone()[0]
            with self._lock:
                self._cleanup = max(self._cleanup, cleanup)
                self._checked = max(self._checked, latest)
        with self._lock:
            return self._cleanup

    def committed(self, revision: int, *, cleanup: bool = False) -> None:
        """Writers can return from their transactions in a different order."""
        with self._lock:
            self._revision = max(self._revision, revision)
            if cleanup:
                self._cleanup = max(self._cleanup, revision)

    def current(self, revision: int) -> bool:
        """Reject drafts older than any known commit without opening SQLite."""
        with self._lock:
            return self._revision <= revision

    def working_current(self, revision: int) -> bool:
        """D490 keeps remembered material until an explicit cleanup."""
        with self._lock:
            return self._cleanup <= revision


class InboxQueries:
    """读取会话原件、历史版本和活动计数。"""

    _path: Path
    exclusions: ExclusionWatermark

    def delivered_replies(
        self, conversation: ConversationKey, source_id: str
    ) -> list[InboxMessage]:
        """只返回本账号在本会话里直接回给指定原件的未撤回消息。"""
        if not source_id:
            return []
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND m.direction = 'outgoing'
                    AND m.sender_id = c.account_id AND m.source_message_id = ?
                    ORDER BY m.id""",
                (*conversation.parameters(), source_id),
            ).fetchall()
        return [_message(row) for row in rows]

    def heard_messages(self, since: datetime, through: datetime, limit: int) -> list[InboxMessage]:
        """Return recent heard originals chronologically, using their platform times (D421)."""
        if limit <= 0:
            return []
        with read_only_connection(self._path) as database:
            # Start from at most 1,000 references, regardless of the number of QQ chats.
            rows = database.execute(
                f"""SELECT {_MESSAGE_COLUMNS} FROM inbox_heard h
                CROSS JOIN inbox_messages m ON m.id = h.message_id
                CROSS JOIN inbox_conversations c ON c.id = m.conversation_id
                WHERE c.platform = 'qq' AND m.direction = 'incoming'
                AND m.timestamp BETWEEN ? AND ? ORDER BY m.timestamp DESC, m.id DESC LIMIT ?""",
                (
                    since.astimezone(UTC).isoformat(),
                    through.astimezone(UTC).isoformat(),
                    min(limit, HEARD_LIMIT),
                ),
            ).fetchall()
        return [_message(row) for row in reversed(rows)]

    @staticmethod
    def has_learning_original(
        conversation: ConversationKey,
        identifier: int,
        connection: Connection,
        robot_sender: Callable[[str, str, Connection], bool] | None = None,
    ) -> bool:
        """Check author and text eligibility without returning any global source text."""
        markers = " AND ".join("instr(m.content, ?) = 0" for _ in _SHARED_MARKERS)
        row = connection.execute(
            f"""SELECT m.sender_id FROM inbox_messages m JOIN inbox_conversations c
                    ON c.id = m.conversation_id
                    WHERE {_KEY} AND m.id = ? AND m.direction = 'incoming'
                    AND (c.platform != 'qq' OR (
                        json_array_length(m.components) = 0 AND {markers}
                    ) OR EXISTS (
                        SELECT 1 FROM json_each(m.components)
                        WHERE json_extract(value, '$.kind') = 'text'
                          AND trim(json_extract(value, '$.text'), char(9,10,13,32,12288)) != ''
                    ))""",
            (*conversation.parameters(), identifier, *_SHARED_MARKERS),
        ).fetchone()
        return row is not None and (
            robot_sender is None or not robot_sender(conversation.platform, row[0], connection)
        )

    def private_routes(self, platform: str, recipient_id: str) -> list[ConversationKey]:
        """List only ordinary private routes for the currently bound recipient."""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                "SELECT * FROM inbox_conversations WHERE platform = ? AND kind = 'private' "
                "AND recipient_id = ? AND temporary_group_id = '' AND account_id != ''",
                (platform, recipient_id),
            )
            return [_conversation(row) for row in rows]

    def initiative_contact(
        self,
        key: ConversationKey,
        trust: TrustLevel,
        now: datetime,
        *,
        since: datetime | None = None,
        after_id: int | None = None,
        latest: bool = False,
    ) -> InboxMessage | None:
        """Read one authenticated original on this route, ordered by source time."""
        order = "DESC" if latest else "ASC"
        cutoff = since.isoformat() if since else None
        with read_only_connection(self._path) as database:
            # Sort only source times and IDs within the indexed route. QQ timestamps have
            # second precision. A live watermark also orders ties in receipt time.
            row = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND m.id = (
                    SELECT i.id FROM inbox_messages i WHERE i.conversation_id = c.id
                    AND i.direction = 'incoming' AND i.trust = ? AND i.sender_id != ''
                    AND i.sender_id != c.account_id
                    AND (c.kind = 'group' OR i.sender_id = c.recipient_id)
                    AND i.timestamp <= ? AND COALESCE(i.received_at, i.timestamp) <= ?
                    AND (? IS NULL OR ((i.timestamp >= ? OR i.source_timestamp = ?)
                         AND ((? IS NULL AND COALESCE(i.received_at, i.timestamp) > ?)
                              OR (i.id > ? AND COALESCE(i.received_at, i.timestamp) >= ?))))
                    AND (instr(i.components, '"reaction"') = 0 OR NOT EXISTS (
                         SELECT 1 FROM json_each(i.components)
                         WHERE json_extract(value, '$.kind') = 'reaction'))
                    ORDER BY i.timestamp {order}, i.id {order} LIMIT 1)""",
                (
                    *key.parameters(),
                    trust,
                    now.isoformat(),
                    now.isoformat(),
                    cutoff,
                    cutoff,
                    int(since.timestamp()) if since else None,
                    after_id,
                    cutoff,
                    after_id,
                    cutoff,
                ),
            ).fetchone()
        return _message(row) if row else None

    def get_visible_attachment(
        self, conversation: ConversationKey, identifier: int, position: int
    ) -> AttachmentSnapshot | None:
        """Read the original and note together, including images sent as files."""
        with read_only_connection(self._path) as database:
            row = _find_visible_message(database, conversation, identifier)
        if row is None:
            return None
        perception = _message(row).perception
        if not 0 <= position < len(perception.attachments):
            return None
        attachment = perception.attachments[position]
        return perception, attachment, read_attachment_note(row["image_notes"], position)

    def find_visible_avatar_message(
        self, conversation: ConversationKey, sender_id: str
    ) -> InboxMessage | None:
        """查找当前可见会话中可代表指定成员头像的原件。"""
        if not sender_id:
            return None
        with read_only_connection(self._path) as database:
            row = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND {USER_VISIBLE_INBOX_MESSAGE}
                    AND m.sender_id = ? AND (m.direction IN ('incoming', 'archived')
                        OR (m.direction = 'outgoing' AND m.sender_id = c.account_id))
                    AND m.direction != 'notice' AND m.direction != 'recalled'
                    ORDER BY m.id DESC LIMIT 1""",
                (*conversation.parameters(), sender_id),
            ).fetchone()
        message = _message(row) if row is not None else None
        if message is None or message.perception.sender_id != sender_id:
            return None
        return message

    def find_platform_message(
        self,
        conversation: ConversationKey,
        platform_message_id: str,
        *,
        archived_command: bool = False,
    ) -> InboxMessage | None:
        """按完整会话查入站或确已送达的原件，不推进已读水位。"""
        if not platform_message_id:
            return None
        with read_only_connection(self._path) as database:
            row = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND m.message_id = ?
                    AND (m.direction IN ('incoming', 'outgoing')
                         OR (? AND m.direction = 'archived'))""",
                (*conversation.parameters(), platform_message_id, archived_command),
            ).fetchone()
        return _message(row) if row is not None else None

    def find_platform_messages(
        self, requests: Iterable[tuple[ConversationKey, str]], *, remembered: bool = False
    ) -> dict[tuple[ConversationKey, str], InboxMessage]:
        """按完整会话和平台消息号批读入站与已送达原件。"""
        keys = list(dict.fromkeys((key, number) for key, number in requests if number))
        if not keys:
            return {}
        parameters = [(*key.parameters(), number) for key, number in keys]
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""SELECT requested.key AS position, {_MESSAGE_COLUMNS}
                    FROM json_each(?) AS requested
                    CROSS JOIN inbox_conversations c
                    CROSS JOIN inbox_messages m
                    WHERE c.platform = json_extract(requested.value, '$[0]')
                      AND c.account_id = json_extract(requested.value, '$[1]')
                      AND c.kind = json_extract(requested.value, '$[2]')
                      AND c.recipient_id = json_extract(requested.value, '$[3]')
                      AND c.temporary_group_id = json_extract(requested.value, '$[4]')
                      AND m.conversation_id = c.id
                      AND m.message_id = json_extract(requested.value, '$[5]')
                      AND (m.direction IN ('incoming', 'outgoing')
                           OR (? AND c.platform = 'qq' AND m.direction = 'recalled'))""",
                (json.dumps(parameters), remembered),
            ).fetchall()
        return {keys[row["position"]]: _message(row) for row in rows}

    def history_revision(self, conversation: ConversationKey) -> int:
        """返回指定会话的原件撤回或清理版本。"""
        with read_only_connection(self._path) as database:
            return database.execute(
                "SELECT COALESCE(MAX(rowid),0) FROM inbox_history_exclusions WHERE scope=?",
                (conversation.language_scope_key(),),
            ).fetchone()[0]

    def get_message_by_id(self, identifier: int) -> InboxMessage | None:
        """按收件箱原件编号读取单条消息。"""
        with read_only_connection(self._path) as database:
            return self.read_original(database, identifier)

    @staticmethod
    def read_original(connection: Connection, identifier: int) -> InboxMessage | None:
        """Resolve a stored original even when the channel itself is currently off."""
        row = connection.execute(
            f"{_MESSAGES} WHERE m.id = ? AND m.direction IN ('incoming', 'outgoing')",
            (identifier,),
        ).fetchone()
        return _message(row) if row is not None else None

    def get_messages_by_ids(
        self,
        identifiers: Iterable[int],
        *,
        connection: Connection | None = None,
        include_archived: bool = False,
    ) -> dict[int, InboxMessage]:
        """批量读取指定收件箱原件，忽略不存在或已撤回的编号。"""
        ids = tuple(dict.fromkeys(identifiers))
        if not ids:
            return {}
        if connection is None:
            with read_only_connection(self._path) as database:
                return self.get_messages_by_ids(
                    ids, connection=database, include_archived=include_archived
                )
        rows = connection.execute(
            f"{_MESSAGES} WHERE m.id IN (SELECT value FROM json_each(?)) "
            "AND (m.direction IN ('incoming', 'outgoing') OR (? AND m.direction = 'archived'))",
            (json.dumps(ids), include_archived),
        ).fetchall()
        messages = [_message(row) for row in rows]
        return {message.id: message for message in messages}

    def get_focus_records(self, identifiers: Iterable[int]) -> dict[int, TimelineRecord]:
        """读取精选工作记忆引用的原件视图。"""
        from .inbox_projection import inbox_message_to_record

        return {
            identifier: inbox_message_to_record(message)
            for identifier, message in self.get_messages_by_ids(identifiers).items()
        }

    @staticmethod
    def focus_original_current(connection: Connection, record: TimelineRecord) -> bool:
        """Require a live QQ original in the transaction that first selects it (D490)."""
        from aureus.timeline import ActorType

        from .chat_history import _needs_original, record_route
        from .events import EVENT_REPLY_DELIVERED

        if record.metadata.get("channel") != "qq":
            return True
        key = record_route(record)
        identifier = record.metadata.get("inbox_message_id")
        if record.metadata.get("source_kind") == "inbox" and identifier != record.id:
            return False
        if key is None:
            return identifier is None
        if not _needs_original(record, key):
            return True
        number = record.metadata.get("message_id")
        row = connection.execute(
            f"""SELECT m.id, m.direction, m.sender_id, m.visibility FROM inbox_messages m
                JOIN inbox_conversations c ON c.id = m.conversation_id
                WHERE {_KEY} AND m.message_id = ?""",
            (*key.parameters(), number),
        ).fetchone()
        if row is None:
            # QQ may confirm a send just before saving its outgoing inbox row. Only
            # register the receipt key here. Projection still needs its exact original.
            return (
                record.event_type == EVENT_REPLY_DELIVERED
                and record.actor_type is ActorType.ME
                and identifier is None
                and bool(number)
                and connection.execute(
                    "SELECT 1 FROM inbox_history_exclusions WHERE scope = ? "
                    "AND source IN ('platform', 'recalled') AND source_key = ?",
                    (key.language_scope_key(), number),
                ).fetchone()
                is None
            )
        if row["visibility"] != record.visibility or (
            identifier is not None and row["id"] != identifier
        ):
            return False
        if record.actor_type is ActorType.ME:
            return row["direction"] == "outgoing" and row["sender_id"] == key.account_id
        return row["direction"] == "incoming" and row["sender_id"] == record.actor_id

    def get_remembered_records(self, identifiers: Iterable[int]) -> dict[int, TimelineRecord]:
        """Project existing inbox selections for private working memory only (D490)."""
        from .inbox_projection import inbox_message_to_record

        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE m.id IN (SELECT value FROM json_each(?))
                    AND (m.direction IN ('incoming', 'outgoing')
                         OR (c.platform = 'qq' AND m.direction = 'recalled'))""",
                (json.dumps(list(identifiers)),),
            ).fetchall()
        records = {}
        for row in rows:
            message = _message(row)
            if message.direction == "recalled":
                own = message.perception.sender_id == message.conversation.account_id
                message = replace(message, direction="outgoing" if own else "incoming")
            records[message.id] = inbox_message_to_record(message)
        return records

    def list_viewport_page(
        self, conversation: ConversationKey, *, before_id: int | None = None, limit: int = 25
    ) -> tuple[list[InboxMessage], bool]:
        """按入箱序号读取当前页，结果正序并报告是否仍有更早消息。"""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE {_KEY}
                    AND m.direction IN ('incoming', 'outgoing')
                    AND (? IS NULL OR m.id < ?)
                    ORDER BY m.id DESC LIMIT ?""",
                (*conversation.parameters(), before_id, before_id, limit + 1),
            ).fetchall()
        has_older = len(rows) > limit
        page = [_message(row, history_notes=True) for row in reversed(rows[:limit])]
        return page, has_older

    def count_newer_messages(self, conversation: ConversationKey, *, after_id: int) -> int:
        """统计同一平台会话中目标原件之后的入站和外发消息。"""
        with read_only_connection(self._path) as database:
            return int(
                database.execute(
                    f"""SELECT COUNT(*) FROM inbox_messages m
                    JOIN inbox_conversations c ON c.id = m.conversation_id
                    WHERE {_KEY} AND m.direction IN ('incoming', 'outgoing') AND m.id > ?""",
                    (*conversation.parameters(), after_id),
                ).fetchone()[0]
            )

    def count_recent_messages(
        self, conversation: ConversationKey, *, since: datetime, now: datetime
    ) -> int:
        """按平台发送时间或实际收件时间统计窗口内的会话发言。"""
        with read_only_connection(self._path) as database:
            return int(
                database.execute(
                    f"""SELECT COUNT(*) FROM inbox_messages m
                    JOIN inbox_conversations c ON c.id = m.conversation_id
                    WHERE {_KEY} AND m.direction IN ('incoming', 'outgoing')
                    AND CASE WHEN m.source_timestamp IS NULL
                        THEN COALESCE(m.received_at, m.timestamp) BETWEEN ? AND ?
                        ELSE m.source_timestamp BETWEEN ? AND ? END""",
                    (
                        *conversation.parameters(),
                        since.astimezone(UTC).isoformat(),
                        now.astimezone(UTC).isoformat(),
                        since.timestamp(),
                        now.timestamp(),
                    ),
                ).fetchone()[0]
            )

    def message_high_water(self) -> int:
        """原件清理后仍保持递增的收件箱序号。"""
        with read_only_connection(self._path) as database:
            return database.execute(
                "SELECT high_water FROM inbox_message_sequence WHERE id=1"
            ).fetchone()[0]

    def dialogue_response_id(
        self,
        conversation: ConversationKey,
        sender_id: str,
        visibility: VisibilityScope,
        *,
        after_id: int | None,
        delivered: datetime,
        until: datetime,
    ) -> int | None:
        """Return the first eligible original in receipt order for dialogue feedback."""
        comparison = ">" if after_id is None else ">="
        with read_only_connection(self._path) as database:
            row = database.execute(
                f"""SELECT m.id FROM inbox_messages m JOIN inbox_conversations c
                    ON m.conversation_id = c.id WHERE {_KEY} AND m.id > ?
                    AND m.direction = 'incoming' AND m.sender_id = ? AND m.sender_id != c.account_id
                    AND m.visibility = ? AND m.trust IN (?, ?)
                    AND m.received_at {comparison} ? AND m.received_at <= ?
                    ORDER BY m.received_at, m.id LIMIT 1""",
                (
                    *conversation.parameters(),
                    after_id or 0,
                    sender_id,
                    visibility,
                    TrustLevel.VERIFIED_USER,
                    TrustLevel.VERIFIED_CONTACT,
                    delivered.astimezone(UTC).isoformat(),
                    until.astimezone(UTC).isoformat(),
                ),
            ).fetchone()
            return row[0] if row else None

    def global_history_revision(self) -> int:
        """返回所有会话原件撤回或清理的最大序号。"""
        with read_only_connection(self._path) as database:
            return ExclusionWatermark.read(database)

    def working_memory_revision(self) -> int:
        """Return the latest cleanup across conversations, excluding QQ withdrawals."""
        with read_only_connection(self._path) as database:
            return self.exclusions.read_cleanup(database)
