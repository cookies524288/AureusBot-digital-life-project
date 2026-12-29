"""从只追加的时间线和同会话原件投影聊天历史，不把草稿当作发言。"""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from sqlite3 import Connection

from aureus.agenda import FindingStore
from aureus.common.prompt_text import PromptRuns
from aureus.common.qq_names import qq_sender_label
from aureus.common.web_identity import WEB_CHANNEL_NAME
from aureus.heartbeat.events import (
    EVENT_EXPLORATION_RESULT,
    EVENT_EXPLORATION_STARTED,
    EVENT_INNER_MONOLOGUE,
    EVENT_MESSAGE,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
    EVENT_SESSION_NOTE_CHANGED,
    EVENT_WOKE_UP,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record, sender_fields
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.media_context import (
    MediaContext,
    MediaPage,
    MediaPart,
    MediaWitness,
    media_slots,
    media_witnesses,
    project_media_record,
    render_media,
    with_media_slots,
    with_witnesses,
)
from aureus.heartbeat.perception import Perception, TrustLevel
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
type _Originals = dict[tuple[ConversationKey, str], InboxMessage]
_LOCAL_CHANNELS = (WEB_CHANNEL_NAME, "terminal")


def clear_chat_window(
    connection: Connection, source: Perception, *, before_id: int | None, limit: int
) -> frozenset[int]:
    """Return the hidden originals for the checkpoint in the same write transaction."""
    if source.channel == "qq" and before_id is not None:
        return InboxStore.archive_chat_window(
            connection, ConversationKey.from_perception(source), before_id, limit
        )
    if source.channel in _LOCAL_CHANNELS and before_id is None:
        return TimelineDatabase.local_chat_window(connection, source.channel, limit)
    raise ValueError("无效的聊天记录清除来源或边界")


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


def _needs_original(record: TimelineRecord, key: ConversationKey) -> bool:
    return (
        key.platform == "qq"
        and not record.metadata.get(INTERNAL_REPLY_RECORD)
        and record.event_type != EVENT_REPLY_DELIVERY_FAILED
        and (record.event_type == EVENT_REPLY_DELIVERED or "inbox_message_id" in record.metadata)
    )


def _is_reaction_target(
    record: TimelineRecord, key: ConversationKey, target: InboxMessage | None
) -> bool:
    return (
        target is not None
        and target.direction == "outgoing"
        and target.perception.sender_id == key.account_id
        and target.perception.visibility is record.visibility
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
        self.media = MediaContext(store, None, allows) if store else None
        self.findings: FindingStore | None = None
        self.include_downtime = True

    def global_revision(self) -> int | None:
        """Return the cross-chat cleanup cursor for ordinary working memory."""
        return self.store.working_memory_revision() if self.store is not None else None

    @staticmethod
    def _excerpt(
        row: InboxMessage,
        parts: Sequence[MediaPart] = (),
        witnesses: set[MediaWitness] | None = None,
    ) -> PromptRuns:
        who = (
            "你"
            if row.direction == "outgoing"
            else qq_sender_label(
                row.bot_sender_name,
                row.perception.sender_group_card,
                account=row.perception.sender_id,
            )
        )
        view = render_media(row, parts, purpose="live")
        if witnesses is not None:
            witnesses.update(view.visible(0, 400))
        # Account for JSON escaping in both fields before binding a quoted preview.
        prefix = json.dumps({"作者": who, "原话": ""}, ensure_ascii=False)[:-2]
        body = PromptRuns(view.text, view.dialogue_slots(row, row.id)).clipped(0, 400)

        def escaped(value: str) -> str:
            return json.dumps(value, ensure_ascii=False)[1:-1]

        slots = []
        for slot in body.slots:
            start = len(prefix) + len(escaped(body[: slot.start]))
            end = start + len(escaped(body[slot.start : slot.end]))
            slots.append(replace(slot, start=start, end=end, preview=True))
        return PromptRuns(prefix + escaped(body) + '"}', slots)

    def reaction_target(self, record: TimelineRecord) -> InboxMessage | None:
        """反应指向同会话仍可见的己方消息；收据撤回后不再呈现。"""
        key = record_route(record)
        if key is None or self.store is None or not self.allows(key):
            return None
        target = self.store.find_platform_message(key, record.metadata.get("quoted_message_id", ""))
        return target if _is_reaction_target(record, key, target) else None

    def references(self, record: TimelineRecord, known: set[int]) -> TimelineRecord:
        """Resolve a single record using the same authorization as a full page."""
        return self.referenced_records((record,), known)[0]

    def referenced_records(
        self, records: Sequence[TimelineRecord], known: set[int]
    ) -> list[TimelineRecord]:
        """Read authorized quotes and their media by page, omitting duplicate scenes."""
        if not self.store:
            return list(records)
        sources = self.store.find_platform_messages(
            (key, record.metadata.get("message_id", ""))
            for record in records
            if record.metadata.get("inbox_message_id")
            and (key := record_route(record))
            and self.allows(key)
        )
        targets = self.store.find_platform_messages(
            (key, quote)
            for record in records
            if (key := record_route(record))
            and self.allows(key)
            and (quote := self._target_id(record, key, sources))
        )
        references = [self._references(record, known, sources, targets) for record in records]
        extra = {row.id: row for items in references for _, row in items if row.id not in known}
        page = self.media.resolve(tuple(extra.values()), purpose="live") if self.media else {}
        return [
            self._attach(record, items, page)
            for record, items in zip(records, references, strict=True)
        ]

    @staticmethod
    def _target_id(record: TimelineRecord, key: ConversationKey, sources: _Originals) -> str | None:
        meta = record.metadata
        if meta.get("qq_social_notice") == "reaction":
            return meta.get("quoted_message_id")
        source = sources.get((key, meta.get("message_id", "")))
        if source and source.id == meta.get("inbox_message_id"):
            return source.perception.quoted_message_id
        return None

    def _references(
        self, record: TimelineRecord, known: set[int], sources: _Originals, targets: _Originals
    ) -> list[tuple[str, InboxMessage]]:
        key = record_route(record)
        if not key or not self.store or not self.allows(key):
            return []
        meta = record.metadata
        quote = self._target_id(record, key, sources)
        original = targets.get((key, quote)) if quote else None
        if meta.get("qq_social_notice") == "reaction":
            if original and _is_reaction_target(record, key, original):
                return [("表情回应的原件：", original)]
            return []
        source = sources.get((key, meta.get("message_id", "")))
        if (
            source is None
            or source.id != meta.get("inbox_message_id")
            or source.perception.visibility is not record.visibility
        ):
            return []
        references = []
        if (
            original is not None
            and original.perception.visibility is record.visibility
            and original.perception.trust is not TrustLevel.UNVERIFIED
        ):
            references.append(("引用原件（并非本条发言者）：", original))
        if source.perception.mentioned or (
            original is not None
            and original.direction == "outgoing"
            and original.perception.sender_id == key.account_id
        ):
            for row in self.store.nearby_before(source, 3):
                if row.id not in known and row != original:
                    references.append(("此前邻句（仅作背景，不是回复候选）：", row))
        return references

    def _attach(
        self, record: TimelineRecord, items: list[tuple[str, InboxMessage]], page: MediaPage
    ) -> TimelineRecord:
        if not items and "chat_references" not in record.metadata:
            return record
        meta = dict(record.metadata)
        previous = set(meta.pop("chat_reference_ids", ()))
        meta.pop("chat_references", None)
        witnesses = {w for w in media_witnesses(record) if w.row_id not in previous}
        references: list[PromptRuns] = []
        if items:
            references = [
                PromptRuns.combine((prefix, self._excerpt(row, page.get(row.id, ()), witnesses)))
                for prefix, row in items
            ]
            meta["chat_references"] = [str(line) for line in references]
            meta["chat_reference_ids"] = [row.id for _, row in items]
        record = with_media_slots(
            record, media_slots(record), references=tuple(line.slots for line in references)
        )
        return with_witnesses(record.model_copy(update={"metadata": meta}), witnesses)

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
        page = self.media.resolve(rows, purpose="live") if self.media else {}
        records = []
        for row in rows:
            person = people.get(row.perception.sender_id) if row.direction == "incoming" else None
            record = inbox_message_to_record(row, person=person)
            records.append(project_media_record(record, row, page.get(row.id, ())))
        return self.referenced_records(records, known), has_older

    async def project(self, record: TimelineRecord) -> TimelineRecord | None:
        """把成功段投影为发言，未确认段仅提示状态，撤回的原件不可见。"""
        projected = await self.project_many((record,))
        return projected[0] if projected else None

    async def project_many(self, records: Sequence[TimelineRecord]) -> list[TimelineRecord]:
        """在读线程一次取齐允许的原件，回到核心循环按输入顺序复核权限。"""
        return await self.project_focus(records, public=True)

    def _finding_projections(self, results: Sequence[TimelineRecord]) -> dict[int, TimelineRecord]:
        """Join the exact owner-approved findings without copying them into receipt storage."""
        assert self.findings is not None
        findings = self.findings.get_many(row.metadata["finding_id"] for row in results)
        starts = {
            row.id: row
            for row in self.timeline.get_many(row.metadata["started_id"] for row in results)
        }
        projected = {}
        for row in results:
            data = row.metadata
            started = starts.get(data["started_id"])
            finding = findings.get(data["finding_id"])
            if (
                not started
                or started.event_type != EVENT_EXPLORATION_STARTED
                or started.actor_type != ActorType.ME
                or started.id >= row.id
                or not finding
                or not (
                    started.metadata.get("interest_id")
                    == data.get("interest_id")
                    == finding.interest_id
                )
                or not (
                    started.metadata.get("open_loop_id")
                    == data.get("open_loop_id")
                    == finding.open_loop_id
                )
            ):
                continue
            text = f"探索「{started.metadata['query']}」的收获（外部资料）：{finding.text}"
            receipt = {**data["action_memory"], "text": text}
            projected[row.id] = row.model_copy(
                update={"metadata": {**data, "action_memory": receipt}}
            )
        return projected

    async def project_focus(
        self,
        records: Sequence[TimelineRecord],
        public: bool,
        cleared: frozenset[int] = frozenset(),
        *,
        include_media: bool = True,
    ) -> list[TimelineRecord]:
        """Only previously selected private working memory can retain a withdrawn original."""
        results = [
            row
            for row in records
            if row.event_type == EVENT_EXPLORATION_RESULT
            and row.metadata.get("action_memory")
            and row.metadata.get("outcome") == "found"
        ]
        if results and self.findings is not None:
            projected_findings = await self.timeline.async_read(self._finding_projections, results)
            records = [projected_findings.get(row.id, row) for row in records]
        first_local = min(
            (
                row.id
                for row in records
                if row.event_type in CHAT_EVENTS and row.metadata.get("channel") in _LOCAL_CHANNELS
            ),
            default=None,
        )
        hidden = (
            await self.timeline.async_read(self.timeline.cleared_chat_ids, first_local)
            if first_local is not None
            else frozenset()
        )
        requests: list[tuple[ConversationKey, str]] = []
        candidates: list[tuple[TimelineRecord, ConversationKey | None]] = []
        for record in records:
            if record.id in hidden and record.metadata.get("channel") in _LOCAL_CHANNELS:
                continue
            key = record_route(record) if record.event_type in CHAT_EVENTS else None
            if key is not None:
                reaction = record.metadata.get("qq_social_notice") == "reaction"
                if (key.platform == "qq" or reaction) and not self.allows(key):
                    continue
                if reaction:
                    requests.append((key, record.metadata.get("quoted_message_id", "")))
                if _needs_original(record, key):
                    requests.append((key, record.metadata.get("message_id", "")))
            candidates.append((record, key))
        originals: _Originals = {}
        if self.store is not None and requests:
            if public:
                originals = await self.timeline.async_read(
                    self.store.find_platform_messages, requests
                )
            else:
                originals = await self.timeline.async_read(
                    self.store.find_platform_messages, requests, remembered=True
                )
                if cleared:
                    originals = {
                        key: row for key, row in originals.items() if row.id not in cleared
                    }
        page: MediaPage = {}
        if include_media and self.media and originals:
            page = await self.timeline.async_read(
                self.media.resolve, tuple(originals.values()), purpose="live"
            )
        return [
            projected
            for record, key in candidates
            if (projected := await self._project(record, key, originals, page)) is not None
        ]

    async def _project(
        self,
        record: TimelineRecord,
        key: ConversationKey | None,
        originals: _Originals,
        page: MediaPage,
    ) -> TimelineRecord | None:
        if record.event_type in (EVENT_INNER_MONOLOGUE, EVENT_SESSION_NOTE_CHANGED):
            return None
        if record.event_type == EVENT_WOKE_UP and not self.include_downtime:
            return None
        if record.event_type not in CHAT_EVENTS:
            return record
        meta = record.metadata
        reaction = meta.get("qq_social_notice") == "reaction"
        if key is not None and (key.platform == "qq" or reaction) and not self.allows(key):
            return None
        if reaction:
            if key is None:
                return None
            target = originals.get((key, meta.get("quoted_message_id", "")))
            if not _is_reaction_target(record, key, target):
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
        if self.store is not None and key is not None and _needs_original(record, key):
            original = originals.get((key, meta.get("message_id", "")))
            if original is None or original.perception.visibility is not record.visibility:
                return None
            if outgoing and (
                original.direction not in ("outgoing", "recalled")
                or original.perception.sender_id != key.account_id
            ):
                return None
            if outgoing:
                record = project_media_record(record, original, page.get(original.id, ()))
                return record.model_copy(
                    update={
                        "event_type": EVENT_MESSAGE,
                        "metadata": {**record.metadata, "verified_inbox_id": original.id},
                    }
                )
            if original.direction not in ("incoming", "recalled") or original.id != meta.get(
                "inbox_message_id"
            ):
                return None
            # Rehydrate older records only from their own verified original.
            if (
                not record.actor_id
                or original.perception.sender_id != record.actor_id
                or original.perception.trust is TrustLevel.UNVERIFIED
            ):
                return None if original.direction == "recalled" else record
            metadata = dict(meta)
            if meta.get("source_kind") != "inbox":
                metadata["verified_inbox_id"] = original.id
            metadata.pop("sender_group_card", None)
            metadata.update(sender_fields(original.perception, original.bot_sender_name))
            if original.conversation_name:
                metadata["conversation_name"] = original.conversation_name
            record = record.model_copy(update={"metadata": metadata})
            return project_media_record(record, original, page.get(original.id, ()))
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
