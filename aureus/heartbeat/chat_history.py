"""从只追加的时间线和同会话原件投影聊天历史，不把草稿当作发言。"""

import json
from collections.abc import Callable

from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
    EVENT_MESSAGE,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
    EVENT_SESSION_NOTE_CHANGED,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.reply_records import (
    INTERNAL_REPLY_RECORD,
    RECONCILED_REPLY,
    REPLY_DELIVERY_EVENTS,
    REPLY_SETTLEMENT_EVENTS,
    unsettled_reply_parts,
)
from aureus.people import PeopleDirectory
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

CHAT_EVENTS = (EVENT_MESSAGE, *REPLY_DELIVERY_EVENTS)


def record_route(record: TimelineRecord) -> ConversationKey | None:
    """从消息元数据还原完整会话地址，无法定位时不猜。"""
    metadata = record.metadata
    if not all(
        isinstance(metadata.get(field), str) and metadata[field]
        for field in ("channel", "account_id", "message_type", "recipient_id")
    ):
        return None
    return ConversationKey(
        metadata["channel"],
        metadata["account_id"],
        metadata["message_type"],
        metadata["recipient_id"],
        metadata.get("temporary_group_id"),
    )


class ChatHistory:
    """组合时间线回执和收件箱当前可见的原件，供器官和工作记忆阅读。"""

    def __init__(
        self,
        timeline: TimelineDatabase,
        store: InboxStore | None,
        allows: Callable[[ConversationKey], bool],
        people: PeopleDirectory | None = None,
    ) -> None:
        self.timeline, self.store, self.allows = timeline, store, allows
        self.people = people

    def global_revision(self) -> int | None:
        """返回所有会话的原件版本，无原件库时没有版本。"""
        return self.store.global_history_revision() if self.store is not None else None

    @staticmethod
    def _excerpt(row: InboxMessage) -> str:
        who = (
            "你"
            if row.direction == "outgoing"
            else f"{row.sender_name}（账号 {row.perception.sender_id}）"
        )
        return json.dumps({"作者": who, "原话": row.perception.content[:400]}, ensure_ascii=False)

    def reaction_target(self, record: TimelineRecord) -> InboxMessage | None:
        """反应指向同会话仍可见的己方消息；收据撤回后不再呈现。"""
        key = record_route(record)
        if key is None or self.store is None or not self.allows(key):
            return None
        target = self.store.find_platform_message(key, record.metadata.get("quoted_message_id", ""))
        if (
            target is not None
            and target.direction == "outgoing"
            and target.perception.sender_id == key.account_id
            and target.perception.visibility is record.visibility
        ):
            return target
        return None

    def references(self, record: TimelineRecord, known: set[int]) -> TimelineRecord:
        """在读取时附上仍可见的原作者、原话和不重复的邻句。"""
        if record.metadata.get("qq_social_notice") == "reaction":
            target = self.reaction_target(record)
            if target is not None:
                reference = "表情回应的原件：" + self._excerpt(target)
                return record.model_copy(
                    update={
                        "metadata": {
                            **record.metadata,
                            "chat_references": [reference],
                        }
                    }
                )
            return record
        key = record_route(record)
        store = self.store
        if (
            key is None
            or store is None
            or not self.allows(key)
            or not record.metadata.get("inbox_message_id")
        ):
            return record
        source = store.find_platform_message(key, record.metadata.get("message_id", ""))
        if (
            source is None
            or source.id != record.metadata["inbox_message_id"]
            or source.perception.visibility is not record.visibility
        ):
            return record
        quote = source.perception.quoted_message_id
        references = []
        original = store.find_platform_message(key, quote) if quote else None
        if (
            original is not None
            and original.perception.visibility is record.visibility
            and original.perception.trust is not TrustLevel.UNVERIFIED
        ):
            references.append("引用原件（并非本条发言者）：" + self._excerpt(original))
        if source.perception.mentioned or (
            original is not None
            and original.direction == "outgoing"
            and original.perception.sender_id == key.account_id
        ):
            references.extend(
                "此前邻句（仅作背景，不是回复候选）：" + self._excerpt(row)
                for row in store.nearby_before(source, 3)
                if row.id not in known and row != original
            )
        if not references:
            return record
        return record.model_copy(
            update={"metadata": {**record.metadata, "chat_references": references}}
        )

    def inbox_page(
        self, key: ConversationKey, before_id: int | None, limit: int
    ) -> tuple[list[TimelineRecord], bool]:
        """读取一页稳定排序的聊天原件，并按当前权限补充引用和媒体说明。"""
        if self.store is None or not self.allows(key):
            return [], False
        rows, has_older = self.store.list_viewport_page(key, before_id=before_id, limit=limit)
        known = {row.id for row in rows}
        senders = {row.perception.sender_id for row in rows if row.direction == "incoming"}
        people = (
            {sender: self.people.find(key.platform, sender) for sender in senders}
            if self.people is not None
            else {}
        )
        records = []
        for row in rows:
            person = people.get(row.perception.sender_id) if row.direction == "incoming" else None
            record = self.references(inbox_message_to_record(row, person=person), known)
            if row.media_notes:
                record = record.model_copy(
                    update={"content": "\n".join((record.content, *row.media_notes))}
                )
            records.append(record)
        return records, has_older

    async def project(self, record: TimelineRecord) -> TimelineRecord | None:
        """把成功段投影为发言，未确认段仅提示状态，撤回的原件不可见。"""
        if record.event_type in (EVENT_INNER_MONOLOGUE, EVENT_SESSION_NOTE_CHANGED):
            return None
        if record.event_type not in CHAT_EVENTS:
            return record
        meta = record.metadata
        key = record_route(record)
        if key is not None and key.platform == "qq" and not self.allows(key):
            return None
        if meta.get("qq_social_notice") == "reaction" and self.reaction_target(record) is None:
            return None
        if meta.get(INTERNAL_REPLY_RECORD):
            if meta.get("nontext_reply"):
                return None
            settled = await self.timeline.async_query(
                TimelineQuery(
                    event_types=REPLY_SETTLEMENT_EVENTS,
                    since_id=record.id,
                    metadata={"reply_id": record.id},
                    limit=-1,
                )
            )
            pending = unsettled_reply_parts(record, settled)
            if not pending:
                return None
            count = len(pending - {None})
            parts = [f"{count} 段回复"] if count else []
            if None in pending:
                parts.append("一份表情")
            return self._status(
                record, f"另有 {'和'.join(parts)}待确认，不能当作已发，也不必重复补发。"
            )
        if record.event_type == EVENT_REPLY_DELIVERY_FAILED:
            if meta.get(RECONCILED_REPLY):
                return self._status(record, record.content)
            return self._status(record, "一段回复没有获确认，不能当作已发。")
        outgoing = record.event_type == EVENT_REPLY_DELIVERED
        if (
            self.store is not None
            and key is not None
            and key.platform == "qq"
            and (outgoing or "inbox_message_id" in meta)
        ):
            original = self.store.find_platform_message(key, meta.get("message_id", ""))
            if not self.allows(key):
                return None
            if original is None or original.perception.visibility is not record.visibility:
                return None
            if outgoing and (
                original.direction != "outgoing" or original.perception.sender_id != key.account_id
            ):
                return None
            if not outgoing and (
                original.direction != "incoming" or original.id != meta.get("inbox_message_id")
            ):
                return None
        return record.model_copy(update={"event_type": EVENT_MESSAGE}) if outgoing else record

    async def pending(
        self, key: ConversationKey, visibility: VisibilityScope, limit: int
    ) -> list[TimelineRecord]:
        """未结清草稿只投影状态，不挤占工作记忆压缩和学习的经历数。"""
        drafts = await self.timeline.async_query(
            TimelineQuery(
                event_type=EVENT_MESSAGE,
                visibility=visibility,
                latest=True,
                limit=limit,
                metadata={
                    INTERNAL_REPLY_RECORD: True,
                    "channel": key.platform,
                    "account_id": key.account_id,
                    "message_type": key.kind,
                    "recipient_id": key.recipient_id,
                    "temporary_group_id": key.temporary_group_id,
                },
            )
        )
        return [status for draft in drafts if (status := await self.project(draft)) is not None]

    @staticmethod
    def _status(record: TimelineRecord, text: str) -> TimelineRecord:
        route = {
            key: record.metadata[key]
            for key in (
                "channel",
                "account_id",
                "recipient_id",
                "message_type",
                "temporary_group_id",
            )
            if key in record.metadata
        }
        return record.model_copy(
            update={
                "event_type": EVENT_MESSAGE,
                "actor_type": ActorType.SYSTEM,
                "content": text,
                "metadata": {**route, "delivery_status": True},
            }
        )
