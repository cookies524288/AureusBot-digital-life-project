"""组合平台原件和兼容的历史来源，不从记忆索引取正文。"""

from dataclasses import asdict
from typing import Any

from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.media_context import MediaPart
from aureus.memory import HistoricalMemory
from aureus.timeline import TimelineRecord
from aureus.timeline.platform_history import LegacyPlatformHistory

LEGACY_SCAN_SIZE = 100
# 一次请求最多扫这么多批旧记录；超出时返回继续游标，避免超大历史把请求拖住（D121）。
LEGACY_SCAN_BATCHES = 20

# Only public rendering fields. Forward tickets, nested records and media slots stay local.
_COMPONENT_FIELDS = (
    "kind",
    "position",
    "text",
    "attachment_index",
    "target_account_id",
    "target_name",
    "target_message_id",
    "all_members",
    "poke_type",
    "action",
    "suffix",
    "emoji_id",
    "count",
    "attachment_indices",
    "forward_preview",
)


def inbox_message(
    message: InboxMessage, *, include_attachment_ids: bool = True, parts: tuple[MediaPart, ...] = ()
) -> dict[str, Any]:
    """返回有规范回址的收发原件。"""
    perception = message.perception
    notice = message.direction == "notice"
    direction = message.direction
    if direction in {"notice", "archived"}:
        from_self = perception.sender_id == message.conversation.account_id
        direction = "outgoing" if from_self else "incoming"
    identifier = perception.route.message_id if perception.route and not notice else None
    result: dict[str, Any] = {
        "id": message.id,
        "source": "inbox",
        "platform": message.conversation.platform,
        "conversation": asdict(message.conversation),
        "sender_id": perception.sender_id or None,
        "sender_name": message.sender_name or None,
        "sender_group_title": perception.sender_group_title,
        "sender_group_level": perception.sender_group_level,
        "direction": direction,
        "event_type": "poke_notice" if notice else "message",
        "platform_message_id": identifier,
        "visibility": perception.visibility,
        "quoted_message_id": perception.quoted_message_id,
        "mentioned": perception.mentioned,
        "components": [
            {key: getattr(item, key) for key in _COMPONENT_FIELDS} for item in perception.components
        ],
        "attachments": [
            {
                "kind": item.kind,
                "is_emoji": item.is_emoji,
                **(
                    {"file_id": item.file_id}
                    if include_attachment_ids and direction == "incoming"
                    else {}
                ),
            }
            for item in perception.attachments
        ],
        "timestamp": message.timestamp,
        "content": perception.content,
    }
    if message.direction == "outgoing" and parts:
        result["sent_media"] = [
            {
                "position": part.position,
                "kind": part.kind,
                "description": part.text,
                "origin": part.origin,
                "availability": part.availability,
            }
            for part in parts
            if part.sent and part.row_id == message.id
        ]
    return result


def timeline_message(record: TimelineRecord) -> dict[str, Any]:
    """保留旧入站记录中的事实，不恢复未保存的附件。"""
    metadata = record.metadata
    return {
        "id": record.id,
        "source": "timeline",
        "platform": metadata.get("channel"),
        "sender_id": record.actor_id,
        "sender_name": metadata.get("sender_name"),
        "direction": "incoming",
        "platform_message_id": metadata.get("message_id"),
        "visibility": record.visibility,
        "quoted_message_id": metadata.get("quoted_message_id"),
        "mentioned": metadata.get("mentioned") is True,
        "components": [],
        "attachments": [],
        "timestamp": record.timestamp,
        "content": record.content,
    }


def imported_message(record: HistoricalMemory) -> dict[str, Any]:
    """保留导入原始定位，不把原表主键等同平台消息号。"""
    return {
        "id": record.entry_id,
        "source": "imported",
        "platform": None,
        "source_reference": record.source.encode(),
        "sender_name": record.actor_label,
        "sender_id": None,
        "platform_message_id": None,
        "visibility": None,
        "attachments": [],
        "components": [],
        "timestamp": record.recorded_at,
        "received_at": record.received_at,
        "content": record.text,
    }


def timeline_page(
    store: InboxStore,
    history: LegacyPlatformHistory,
    key: ConversationKey,
    *,
    before_id: int | None,
    limit: int,
    skip: int = 0,
) -> tuple[list[TimelineRecord], int | None]:
    """跨过已有规范原件的旧记录，再对剩余记录翻页。

    返回这一页读到的记录和继续游标。游标只在扫满 LEGACY_SCAN_BATCHES 批、
    还没凑够 limit 时给出：调用方可以从这个时间线 id 之前接着读（D121）。
    """
    rows: list[TimelineRecord] = []
    scope = (key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id)
    for _ in range(LEGACY_SCAN_BATCHES):
        remaining = limit - len(rows)
        batch_size = max(remaining, min(skip + remaining, LEGACY_SCAN_SIZE))
        page = history.page(scope, before_id=before_id, limit=batch_size, received_only=True)
        identifiers = [row.metadata.get("message_id") for row in page]
        canonical = store.summary_queries.existing_message_ids(
            key, (value for value in identifiers if isinstance(value, str) and value)
        )
        excluded = store.summary_queries.excluded_timeline_ids(key, (row.id for row in page))
        unique = [
            row
            for row, value in zip(page, identifiers, strict=True)
            if row.id not in excluded and (not isinstance(value, str) or value not in canonical)
        ]
        rows.extend(unique[skip : skip + remaining])
        skip = max(0, skip - len(unique))
        if len(page) < batch_size:
            return rows, None
        before_id = page[-1].id
        if len(rows) >= limit:
            return rows, None
    return rows, before_id
