"""Read timeline pages, incremental updates and selected source records (D84)."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import OnErrorOmit, TypeAdapter

from aureus.common import Clock
from aureus.common.clock import ensure_aware
from aureus.heartbeat import EVENT_REPLY_REFERENCE, recent_dialogue
from aureus.heartbeat.events import (
    EVENT_BACKGROUND_IMAGES,
    EVENT_INNER_MONOLOGUE,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

from .api_contracts import InboxConversationKeyResponse
from .core_bridge import Bridge, SameLoopBridge
from .heartbeat_view import HeartbeatView, conversation_filter, snapshot_conversation
from .live_round_contracts import LiveMediaAttempt, LiveRoundBackground, public_image_recall
from .recall_feedback_api import feedback_available
from .timeline_contracts import TimelineOriginal, TimelinePage

DEFAULT_HOURS = 24
MAX_HOURS = 720
DEFAULT_LIMIT = 100
MAX_LIMIT = 300
_TIMELINE_DEFAULT_EXCLUDED_TYPES = (
    "cognitive_state",
    "hormone_triggered",
    "mood_caution_changed",
    "boredom_triggered",
    "boredom_relieved",
)
type ConversationMetadata = dict[str, str | None]


def _conversation_records(
    timeline: TimelineDatabase,
    query: TimelineQuery,
    conversation: ConversationMetadata,
) -> Sequence[TimelineRecord]:
    """只取这个会话的记录，并按轮次补上判断、规划、投递等没有会话字段的事件（D123）。"""
    fields = {key: value for key, value in conversation.items() if value is not None}
    anchors = timeline.query(query.model_copy(update={"metadata": {**query.metadata, **fields}}))
    anchors = [row for row in anchors if _matches_conversation(row, conversation)]
    if not anchors:
        return anchors
    # 轮次编号等于这一批第一条来信的记录序号；判断等事件只带 round_id，不带会话字段。
    round_ids = {record.id for record in anchors}
    for record in anchors:
        round_id = record.metadata.get("round_id")
        if isinstance(round_id, int) and not isinstance(round_id, bool) and round_id > 0:
            round_ids.add(round_id)
    related = timeline.query(query.model_copy(update={"metadata": {}, "limit": MAX_LIMIT}))
    merged = {record.id: record for record in anchors}
    for record in related:
        round_id = record.metadata.get("round_id")
        if (
            type(round_id) is int
            and round_id in round_ids
            and record.metadata.get("recipient_id") is None
        ):
            merged[record.id] = record
    records = sorted(merged.values(), key=lambda record: record.id)
    return records[-query.limit :]


def _matches_conversation(record: TimelineRecord, conversation: ConversationMetadata) -> bool:
    return all(record.metadata.get(key) == value for key, value in conversation.items())


def _conversation_delta(
    timeline: TimelineDatabase,
    records: Sequence[TimelineRecord],
    conversation: ConversationMetadata,
) -> Sequence[TimelineRecord]:
    """后续判断可能只带旧轮次编号，核对真正的开批原件，不串同号的临时会话。"""
    anchors: dict[int, TimelineRecord | None] = {}
    selected: list[TimelineRecord] = []
    for record in records:
        if _matches_conversation(record, conversation):
            selected.append(record)
            continue
        round_id = record.metadata.get("round_id")
        if record.metadata.get("recipient_id") is not None or type(round_id) is not int:
            continue
        if round_id not in anchors:
            anchors[round_id] = timeline.get(round_id)
        anchor = anchors[round_id]
        if anchor is not None and _matches_conversation(anchor, conversation):
            selected.append(record)
    return selected


@dataclass(frozen=True)
class _ReplyMonologue:
    """授权判断使用最终规划的目标会话键，正文只来自关联的私有记录。"""

    plan_id: int
    content: str
    conversation: ConversationKey | None

    def allowed(
        self, requested: ConversationKey | None, allows: Callable[[ConversationKey], bool] | None
    ) -> bool:
        if self.conversation is None:
            return requested is None
        return (
            (requested is None or requested == self.conversation)
            and allows is not None
            and allows(self.conversation)
        )


def _read_timeline_page(
    timeline: TimelineDatabase,
    query: TimelineQuery,
    conversation: ConversationMetadata | None,
    recall_feedback_enabled: bool,
    include_reply_monologues: bool,
) -> tuple[Sequence[TimelineRecord], list[dict[str, Any]], int, bool, list[_ReplyMonologue]]:
    """快照在读前取游标；之后写入的记录要么已经出现在快照里，要么能在下一页读到。"""
    if query.latest:
        cursor = timeline.get_latest_id()
        records = (
            timeline.query(query)
            if conversation is None
            else _conversation_records(timeline, query, conversation)
        )
        has_more = False
    else:
        page = timeline.query(query.model_copy(update={"limit": query.limit + 1}))
        scanned = page[: query.limit]
        cursor = scanned[-1].id if scanned else query.since_id
        has_more = len(page) > query.limit
        records = _conversation_delta(timeline, scanned, conversation) if conversation else scanned
    items = [_timeline_item(row, timeline, recall_feedback_enabled) for row in records]
    monologues = _reply_monologues(timeline, records) if include_reply_monologues else []
    return records, items, cursor, has_more, monologues


def _reply_monologues(
    timeline: TimelineDatabase, records: Sequence[TimelineRecord]
) -> list[_ReplyMonologue]:
    result: list[_ReplyMonologue] = []
    for plan in records:
        if plan.event_type != EVENT_REPLY_REFERENCE or plan.actor_type is not ActorType.ME:
            continue
        round_id = plan.metadata.get("round_id")
        monologue_id = plan.metadata.get("reply_monologue_event_id")
        if type(round_id) is not int or type(monologue_id) is not int:
            continue
        if not 0 < round_id < monologue_id < plan.id:
            continue
        record = timeline.get(monologue_id)
        if (
            record is None
            or record.event_type != EVENT_INNER_MONOLOGUE
            or record.actor_type is not ActorType.ME
            or record.visibility is not VisibilityScope.PRIVATE
            or record.metadata.get("turn_id") != str(round_id)
            or record.metadata.get("action_kind") != "reply"
        ):
            continue
        # 定时回看的轮次编号属于回看事件，实际会话由规划保存的目标路由确定。
        metadata = plan.metadata
        key = None
        if metadata.get("channel") == "qq" or "recipient_id" in metadata:
            key = snapshot_conversation(
                {
                    "conversation": {
                        "platform": metadata.get("channel"),
                        "account_id": metadata.get("account_id"),
                        "kind": metadata.get("message_type"),
                        "recipient_id": metadata.get("recipient_id"),
                        "temporary_group_id": metadata.get("temporary_group_id"),
                    }
                }
            )
            if key is None:
                continue
        result.append(_ReplyMonologue(plan.id, record.content, key))
    return result


_PUBLIC_ATTEMPTS = TypeAdapter(list[OnErrorOmit[LiveMediaAttempt]])


def _public_call(call: Any) -> Any:
    """Preserve older call records. Only project complete, known media observations."""
    if not isinstance(call, dict) or "media_attempts" not in call:
        return call
    public = dict(call)
    attempts = public.pop("media_attempts")
    if isinstance(attempts, list):
        public["media_attempts"] = _PUBLIC_ATTEMPTS.validate_python(attempts, strict=True)
    return public


def _timeline_item(
    record: TimelineRecord,
    timeline: TimelineDatabase,
    recall_feedback_enabled: bool,
) -> dict[str, Any]:
    metadata = {
        key: value
        for key, value in record.metadata.items()
        if key not in {"round_id", "recall_feedback_refs"}
    }
    if isinstance(calls := metadata.get("organ_calls"), list):
        metadata["organ_calls"] = [_public_call(call) for call in calls]
    if "image_recall" in metadata and (recall := public_image_recall(metadata.pop("image_recall"))):
        metadata["image_recall"] = recall
    if record.event_type == EVENT_BACKGROUND_IMAGES:
        # Historical records can also contain terminal states and omit newer counters.
        trace = metadata.get("background_images")
        if isinstance(trace, dict):
            public = {
                key: trace[key] for key in LiveRoundBackground.__annotations__ if key in trace
            }
            route = public.get("conversation")
            if isinstance(route, dict):
                public["conversation"] = {
                    key: route[key]
                    for key in InboxConversationKeyResponse.model_fields
                    if key in route
                }
            metadata["background_images"] = public
    item: dict[str, Any] = {
        "id": record.id,
        "time": record.timestamp.isoformat(),
        "actor": record.actor_type.value,
        "actor_id": record.actor_id,
        "event_type": record.event_type,
        "content": record.content,
        "visibility": record.visibility.value,
        "channel": str(metadata.get("channel", "")),
        "metadata": metadata,
    }
    round_id = record.metadata.get("round_id")
    if isinstance(round_id, int) and not isinstance(round_id, bool) and round_id > 0:
        item["round_id"] = round_id
    if not recall_feedback_enabled:
        return item
    if record.event_type == EVENT_REPLY_DELIVERED:
        reply_id = metadata.get("reply_id")
        if isinstance(reply_id, int) and isinstance(metadata.get("segment"), int):
            reply = timeline.get(reply_id)
            if (
                reply is not None
                and reply.visibility is record.visibility
                and feedback_available(timeline, reply)
            ):
                item["recall_feedback_reply_id"] = reply_id
    elif feedback_available(timeline, record):
        item["recall_feedback_available"] = True
    return item


# Resolve bound methods inside the bridge callback on the core loop (D203).
async def _read_timeline_core(
    focus: Callable[[], Awaitable[tuple[int, int | None] | None]],
    context_message_limit: Callable[[], int],
    summaries: Callable[[], Awaitable[dict[str, str]]],
    background_snapshot: Callable[[ConversationKey | None], dict[str, Any] | None],
    conversation: ConversationKey | None,
) -> tuple[int, int | None, bool, dict[str, str], ConversationKey | None]:
    """在核心循环的同一次回调里读取时间线需要的核心状态（D203、3.135）。"""
    working_memory_focus = await focus()
    message_limit, boundary_id = (
        (context_message_limit(), None) if working_memory_focus is None else working_memory_focus
    )
    summary = await summaries()
    background_key = (
        snapshot_conversation(background_snapshot(conversation))
        if conversation is not None
        else None
    )
    return (
        message_limit,
        boundary_id,
        working_memory_focus is not None,
        summary,
        background_key,
    )


def _timeline_item_allowed(
    item: dict[str, Any],
    requested: ConversationKey | None,
    allows: Callable[[ConversationKey], bool] | None,
) -> bool:
    if item["event_type"] != EVENT_BACKGROUND_IMAGES:
        return True
    trace = item["metadata"].get("background_images")
    conversation = snapshot_conversation(trace if isinstance(trace, dict) else None)
    return (
        conversation is not None
        and allows is not None
        and (requested is None or requested == conversation)
        and allows(conversation)
    )


def register_timeline_routes(
    app: FastAPI,
    *,
    timeline: TimelineDatabase,
    heartbeat: HeartbeatView,
    clock: Clock,
    visibility: VisibilityScope,
    require_ready: Callable[..., Awaitable[str]],
    recall_feedback_enabled: bool = False,
    allows_conversation: Callable[[ConversationKey], bool] | None = None,
    bridge: Bridge | None = None,
) -> None:
    """Register timeline paging with the current session's visibility and access checks."""
    bridge = bridge if bridge is not None else SameLoopBridge()

    @app.get("/api/timeline", response_model=TimelinePage | TimelineOriginal)
    async def view_timeline(
        _token: Annotated[str, Depends(require_ready)],
        hours: str = str(DEFAULT_HOURS),
        before_id: str | None = None,
        since_id: str | None = None,
        limit: str = str(DEFAULT_LIMIT),
        types: str = "",
        conversation: str | None = None,
        include_reply_monologues: bool = False,
        memory_record_id: int | None = None,
    ) -> dict[str, Any]:
        if memory_record_id is not None:
            if not 0 < memory_record_id < 2**63 or any(
                (before_id, since_id, types, conversation, include_reply_monologues)
            ):
                raise HTTPException(422, detail="请单独指定记忆来源编号。")
            original = await bridge.call(
                lambda: heartbeat.selected_timeline_record(memory_record_id),
                name="heartbeat.selected_timeline_record",
            )
            if original is None or INTERNAL_REPLY_RECORD in original.metadata:
                raise HTTPException(404, detail="这条原件已不可用。")
            item = _timeline_item(original, timeline, False)
            if not _timeline_item_allowed(item, None, allows_conversation):
                raise HTTPException(404, detail="这条原件已不可用。")
            return {"record": item}
        try:
            bounded_hours = min(max(int(hours), 1), MAX_HOURS)
            bounded_limit = min(max(int(limit), 1), MAX_LIMIT)
            before = None if before_id is None else int(before_id)
            after = None if since_id is None else int(since_id)
        except ValueError:
            raise HTTPException(422, detail="时间范围、条数和翻页序号要用整数。") from None
        if (after is not None and after < 0) or (before is not None and after is not None):
            raise HTTPException(422, detail="不能同时指定两个方向的游标，追新序号不能为负数。")
        since = ensure_aware(clock.now()) - timedelta(hours=bounded_hours)
        event_types = tuple({item.strip() for item in types.split(",") if item.strip()})
        # 调用详情通过规划索引取最终独白，独白原件不占该页的时间线配额。
        excluded = (
            (INTERNAL_REPLY_RECORD, "turn_id")
            if include_reply_monologues
            else (INTERNAL_REPLY_RECORD,)
        )
        query = TimelineQuery(
            since_time=since,
            before_id=before if before is not None and before > 0 else None,
            since_id=after if after is not None else 0,
            latest=after is None,
            limit=bounded_limit,
            event_types=event_types,
            exclude_event_types=() if event_types else _TIMELINE_DEFAULT_EXCLUDED_TYPES,
            without_metadata=excluded,
        )
        key = conversation_filter(conversation) if conversation is not None else None
        if key is not None and (allows_conversation is None or not allows_conversation(key)):
            raise HTTPException(404, detail="会话不可用。")
        scope = (
            {
                "channel": key.platform,
                "account_id": key.account_id,
                "message_type": key.kind,
                "recipient_id": key.recipient_id,
                "temporary_group_id": key.temporary_group_id,
            }
            if key is not None
            else None
        )
        records, items, cursor, has_more, monologues = await timeline.async_read(
            _read_timeline_page,
            timeline,
            query,
            scope,
            recall_feedback_enabled,
            include_reply_monologues,
        )

        message_limit, boundary_id, working_memory, summary, background_key = await bridge.call(
            lambda: _read_timeline_core(
                heartbeat.working_memory_focus,
                heartbeat.context_message_limit,
                heartbeat.working_memory_summaries,
                heartbeat.live_background_image_snapshot,
                key,
            ),
            name="timeline.read_core",
        )
        if not working_memory:
            context = await timeline.async_read(
                recent_dialogue, timeline, visibility=visibility, limit=message_limit
            )
            boundary_id = context[0].id if context else None
        if key is not None and (allows_conversation is None or not allows_conversation(key)):
            raise HTTPException(404, detail="会话不可用。")
        items = [
            item
            for item in items
            if not (include_reply_monologues and item["event_type"] == EVENT_INNER_MONOLOGUE)
            and _timeline_item_allowed(item, key, allows_conversation)
        ]
        return {
            "summary": summary,
            "window_start": since.isoformat(),
            "records": items,
            "next_before_id": (
                records[0].id if after is None and len(records) == bounded_limit else None
            ),
            "since_id": cursor,
            "has_more": has_more,
            **(
                {
                    "reply_monologues": [
                        {"plan_id": item.plan_id, "content": item.content}
                        for item in monologues
                        if item.allowed(key, allows_conversation)
                    ]
                }
                if include_reply_monologues
                else {}
            ),
            **(
                {"background_images_running": True}
                if key is not None and background_key == key
                else {}
            ),
            "context": {
                "message_limit": message_limit,
                "boundary_id": boundary_id,
                **({"working_memory": True} if working_memory else {}),
            },
        }
