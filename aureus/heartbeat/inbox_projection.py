"""将平台聊天原件投影为只读时间线视图。"""

from datetime import UTC, datetime
from typing import Literal

from aureus.heartbeat.inbox_store import InboxMessage
from aureus.heartbeat.media_context import with_media_source
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.people import Person
from aureus.timeline import ActorType, TimelineRecord


def _timestamp(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, UTC)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def effective_message_time(record: TimelineRecord) -> datetime:
    """读取平台原始发送时间，缺失时使用实际收件时间。"""
    return (
        _timestamp(record.metadata.get("source_timestamp"))
        or _timestamp(record.metadata.get("received_at"))
        or record.timestamp
    )


def record_source_kind(record: TimelineRecord) -> Literal["timeline", "inbox"]:
    """只依据明确标记识别原件来源，兼容历史时间线编号。"""
    return "inbox" if record.metadata.get("source_kind") == "inbox" else "timeline"


def reply_handle(record: TimelineRecord) -> int:
    """Separate QQ timeline notices from positive inbox IDs in a single reply batch."""
    if (
        record.metadata.get("channel") == "qq"
        and (
            record.metadata.get("qq_social_notice") in ("poke", "reaction")
            or str(record.metadata.get("message_id")).startswith("poke:")
        )
        and record_source_kind(record) == "timeline"
        and record.id > 0
    ):
        return -record.id
    return record.id


def sender_fields(perception: Perception, primary: str) -> dict[str, str]:
    """Keep a distinct local card separate from the single name used for evidence."""
    fields = {"sender_name": primary}
    card = perception.sender_group_card
    if (
        perception.channel == "qq"
        and perception.route is not None
        and perception.route.kind == "group"
        and card
        and card != primary
    ):
        fields["sender_group_card"] = card
    return fields


def inbox_message_to_record(
    message: InboxMessage,
    *,
    person: Person | None = None,
    browsing: bool = False,
    boredom: bool = False,
) -> TimelineRecord:
    """将收件箱消息变成内存视图，不写入 timeline。"""
    perception = message.perception
    route = perception.route
    timestamp = _timestamp(perception.source_timestamp) or message.received_at or message.timestamp
    metadata: dict[str, object] = {
        "source_kind": "inbox",
        "inbox_message_id": message.id,
        "source_timestamp": perception.source_timestamp,
        "received_at": message.received_at.isoformat() if message.received_at else None,
        "channel": message.conversation.platform,
        "message_id": route.message_id if route else "",
        "account_id": message.conversation.account_id,
        "recipient_id": message.conversation.recipient_id,
        "message_type": message.conversation.kind,
        "temporary_group_id": message.conversation.temporary_group_id,
        **sender_fields(perception, message.bot_sender_name),
        "trust": perception.trust.value,
        "mentioned": perception.mentioned,
        "quoted_message_id": perception.quoted_message_id,
        "source_message_id": perception.source_message_id,
        "browsing": browsing,
        "boredom": boredom,
    }
    if message.conversation_name:
        metadata["conversation_name"] = message.conversation_name
    if message.direction == "incoming" and any(
        component.kind == "reaction" for component in perception.components
    ):
        metadata["qq_social_notice"] = "reaction"
    if browsing:
        metadata["inbox_browsed"] = True
        if boredom:
            metadata["boredom_navigation"] = True
    if person is not None:
        metadata["person_id"] = person.id
        metadata["person_name"] = person.name
    record = TimelineRecord(
        id=message.id,
        timestamp=timestamp,
        actor_type=(
            ActorType.ME
            if message.direction == "outgoing"
            else ActorType.USER
            if perception.trust is TrustLevel.VERIFIED_USER
            else ActorType.PERSON
        ),
        actor_id="" if message.direction == "outgoing" else perception.sender_id,
        event_type="message",
        content=(
            f"{perception.content}〔收件箱编号 {message.id}〕"
            if any(part.kind == "forward" for part in perception.components)
            else perception.content
        ),
        visibility=perception.visibility,
        metadata=metadata,
    )
    return with_media_source(record, perception)
