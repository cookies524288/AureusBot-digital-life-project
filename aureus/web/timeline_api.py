"""网页时间线和总览：只读核心状态，复用回复上下文查询（D84）。"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Protocol

from fastapi import Depends, FastAPI, HTTPException, Request, Response

from aureus import __version__
from aureus.agenda.memos import MemoStore
from aureus.attention.experience import FocusChangedError
from aureus.common import Clock
from aureus.common.clock import ensure_aware
from aureus.core import CognitiveState
from aureus.heartbeat import EVENT_REPLY_REFERENCE, recent_dialogue
from aureus.heartbeat.events import (
    EVENT_BACKGROUND_IMAGES,
    EVENT_INNER_MONOLOGUE,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.heartbeat_observation import VitalSignsReading
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.pseudo_cli_context import idle_snapshot
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.organs import VisionImage
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.web.api_contracts import (
    LastImpulseSnapshot,
    MemoSummary,
    OverviewResponse,
    PlannerUiState,
    PseudoCliSnapshotResponse,
    SubagentsSnapshot,
    ThoughtSummary,
    VitalSignsSnapshot,
)
from aureus.web.core_bridge import Bridge, SameLoopBridge
from aureus.web.recall_feedback_api import feedback_available
from aureus.web.request_timing import request_stage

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
CORE_OVERVIEW_CACHE_SECONDS = 5
OVERVIEW_THOUGHT_LIMIT = 5
CONVERSATION_FIELDS = ("platform", "account_id", "kind", "recipient_id")
type ConversationMetadata = dict[str, str | None]


@dataclass(frozen=True)
class _OverviewCoreSnapshot:
    """仅允许跨请求短暂缓存的非敏感总览运行状态。"""

    built_at: datetime
    values: dict[str, Any]


class _OverviewCoreSnapshotCache:
    """有界期缓存总览的批准字段，不保存会话或原件信息。"""

    def __init__(self) -> None:
        self._snapshot: _OverviewCoreSnapshot | None = None

    @staticmethod
    def _approved_values(values: dict[str, Any]) -> dict[str, Any]:
        return {
            key: values[key]
            for key in (
                "thinking",
                "energy_level",
                "energy_tier",
                "working_memory_capacity",
            )
        }

    def get(self, now: datetime) -> _OverviewCoreSnapshot | None:
        snapshot = self._snapshot
        age = now - snapshot.built_at if snapshot is not None else None
        if (
            snapshot is None
            or age is None
            or age < timedelta(0)
            or age >= timedelta(seconds=CORE_OVERVIEW_CACHE_SECONDS)
        ):
            return None
        return snapshot

    def publish(self, now: datetime, values: dict[str, Any]) -> _OverviewCoreSnapshot:
        snapshot = _OverviewCoreSnapshot(now, self._approved_values(values))
        self._snapshot = snapshot
        return snapshot


def _conversation_key(value: str) -> ConversationKey:
    """把网页传来的会话键转成时间线 metadata 条件（平台、账号、类型、对方，D123）。"""
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        decoded = None
    return _decode_conversation(decoded)


def _decode_conversation(decoded: object) -> ConversationKey:
    if not isinstance(decoded, dict):
        raise HTTPException(422, detail="会话过滤参数要是包含平台、账号、类型和对方的 JSON 对象。")
    fields: dict[str, str] = {}
    for name in CONVERSATION_FIELDS:
        item = decoded.get(name)
        if not isinstance(item, str) or not item:
            raise HTTPException(422, detail="会话过滤参数缺少平台、账号、类型或对方。")
        fields[name] = item
    temporary_group = decoded.get("temporary_group_id")
    if temporary_group is not None and (
        not isinstance(temporary_group, str) or not temporary_group
    ):
        raise HTTPException(422, detail="临时会话参数必须是非空字符串。")
    return ConversationKey(
        fields["platform"],
        fields["account_id"],
        fields["kind"],
        fields["recipient_id"],
        temporary_group,
    )


def _snapshot_conversation(snapshot: dict[str, Any] | None) -> ConversationKey | None:
    """后台与前台快照使用同一完整会话键。"""
    try:
        return _decode_conversation(snapshot.get("conversation") if snapshot else None)
    except HTTPException:
        return None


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
            key = _snapshot_conversation(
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


# 两个读取函数接收绑定方法而不是心跳对象：属性访问留在 bridge.call 的参数里，
# 核心对象本身不进入网页线程（D203，tests/web/test_no_direct_core_access.py）。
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
        _snapshot_conversation(background_snapshot(conversation))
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


async def _read_overview_core(
    request: Request,
    describe_state: Callable[[], Awaitable[str]],
    read_planner_ui: Callable[[AbstractContextManager[None]], Awaitable[object]] | None,
    read_idle_choices: Callable[[], Awaitable[tuple[list[dict[str, object]], object]]] | None,
    read_live_fields: Callable[[], tuple[ConversationKey | None, bool, dict[str, Any]]],
) -> tuple[ConversationKey | None, bool, dict[str, Any]]:
    """在核心循环读取总览，缓存命中仍更新会话状态（D203、D261）。"""
    with request_stage(request.scope, "state"):
        state_text = await describe_state()
    with request_stage(request.scope, "planner"):
        planner_ui = (
            await read_planner_ui(request_stage(request.scope, "planner_unread"))
            if read_planner_ui is not None
            else None
        )
    with request_stage(request.scope, "live"):
        background_key, paused, fields = read_live_fields()
    fields["state_text"] = state_text
    if planner_ui is not None:
        fields["planner_ui_state"] = PlannerUiState.model_validate(planner_ui)
    with request_stage(request.scope, "idle"):
        thoughts, impulse = (
            await read_idle_choices() if read_idle_choices is not None else ([], None)
        )
    fields["thoughts"] = [
        ThoughtSummary.model_validate(item) for item in thoughts[:OVERVIEW_THOUGHT_LIMIT]
    ]
    fields["last_impulse"] = (
        LastImpulseSnapshot.model_validate(impulse, from_attributes=True)
        if impulse is not None
        else None
    )
    return background_key, paused, fields


def _overview_live_fields(
    state: CognitiveState | None,
    background: dict[str, Any] | None,
    paused: bool,
    signs: VitalSignsReading | None,
    subagents: object,
    cached_fields: dict[str, Any],
) -> tuple[ConversationKey | None, bool, dict[str, Any]]:
    fields = {
        **cached_fields,
        "current_task": state.current_task if state and not paused else "",
        "vital_signs": VitalSignsSnapshot.model_validate(signs).model_dump() if signs else None,
    }
    if paused:
        fields["thinking"] = False
    if "energy_level" not in cached_fields:
        fields.update(
            energy_level=state.energy_level if state else None,
            energy_tier=state.energy_state if state else "",
        )
    if subagents is not None:
        fields["subagents"] = SubagentsSnapshot.model_validate(subagents)
    return _snapshot_conversation(background), paused, fields


class HeartbeatView(Protocol):
    """时间线和总览只读的心跳接口；调用经 CoreBridge 回到核心循环（D203）。"""

    async def async_describe_state(self) -> str:
        """当前状态的文字说明。"""
        ...

    def vital_signs(self) -> VitalSignsReading | None:
        """最近一拍的生命节律读数。"""
        ...

    def context_message_limit(self) -> int:
        """当前回复上下文的条数。"""
        ...

    async def working_memory_summaries(self) -> dict[str, str]:
        """已持久化的注意力滚动摘要。"""
        ...

    def working_memory_capacity(self) -> int | None:
        """当前配置启用的工作记忆容量。"""
        ...

    async def working_memory_focus(self) -> tuple[int, int | None] | None:
        """启用工作记忆时返回容量和全局焦点边界。"""
        ...

    @property
    def cognitive_state(self) -> CognitiveState | None:
        """最近一拍的认知状态。"""
        ...

    @property
    def is_thinking(self) -> bool:
        """是否有进行中的想法。"""
        ...

    def is_replying_to(
        self,
        *,
        conversation: ConversationKey | None = None,
        web_visibility: VisibilityScope | None = None,
    ) -> bool:
        """指定会话是否有进行中的回复。"""
        ...

    def live_round_snapshot(
        self, conversation: ConversationKey | None = None
    ) -> dict[str, Any] | None:
        """读取当前轮次的安全调用快照。"""
        ...

    def live_background_image_snapshot(
        self, conversation: ConversationKey | None = None
    ) -> dict[str, Any] | None:
        """读取匹配会话的后台图片描述快照。"""
        ...

    def pseudo_cli_snapshot(self) -> Any | None:
        """最近一次注入模型的伪 CLI 屏幕快照。"""
        ...

    def pseudo_cli_image(self, image_ref: str) -> VisionImage | None:
        """Look up a submitted image on the authorized core snapshot."""
        ...

    async def selected_timeline_record(self, identifier: int) -> TimelineRecord | None:
        """Return a still-visible, selected timeline source."""
        ...

    async def pseudo_cli_memory_snapshot(self, before: str | None = None) -> dict[str, object]:
        """精选工作记忆、滚动摘要和最近轨迹。"""
        ...


async def _read_pseudo_cli(
    read_snapshot: Callable[[], Any | None],
    read_memory: Callable[[], Awaitable[dict[str, object]]] | None,
) -> tuple[Any | None, dict[str, object]]:
    if read_memory is None:
        return read_snapshot(), {"summary": "", "items": [], "activities": [], "monologues": []}
    memory = await read_memory()
    return read_snapshot(), memory


def register_timeline_routes(
    app: FastAPI,
    *,
    timeline: TimelineDatabase,
    heartbeat: HeartbeatView,
    clock: Clock,
    visibility: VisibilityScope,
    require_ready: Callable[..., Awaitable[str]],
    restart_required: Callable[[], bool] | None = None,
    maintenance_paused: Callable[[], bool] | None = None,
    recall_feedback_enabled: bool = False,
    allows_conversation: Callable[[ConversationKey], bool] | None = None,
    bridge: Bridge | None = None,
    overview_snapshot_cache_enabled: bool = False,
    memos_store: MemoStore | None = None,
) -> None:
    """注册时间线和总览；核心时钟、用户可见范围和登录依赖由组装方传入。"""
    bridge = bridge if bridge is not None else SameLoopBridge()
    overview_cache = _OverviewCoreSnapshotCache()

    @app.get("/api/timeline")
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
        key = _conversation_key(conversation) if conversation is not None else None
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

    @app.get("/api/overview", response_model=OverviewResponse, response_model_exclude_unset=True)
    async def overview(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        with request_stage(request.scope, "timeline"):
            references = await timeline.async_query(
                TimelineQuery(event_type=EVENT_REPLY_REFERENCE, latest=True, limit=1)
            )
        reference = references[0] if references else None

        cached = overview_cache.get(clock.now()) if overview_snapshot_cache_enabled else None
        reused = cached is not None
        with request_stage(request.scope, "core"):
            background_key, paused, snapshot = await bridge.call(
                lambda: _read_overview_core(
                    request,
                    heartbeat.async_describe_state,
                    getattr(heartbeat, "planner_ui_snapshot", None),
                    getattr(heartbeat, "idle_choices_snapshot", None),
                    lambda: _overview_live_fields(
                        heartbeat.cognitive_state,
                        heartbeat.live_background_image_snapshot(None),
                        maintenance_paused() if maintenance_paused else False,
                        heartbeat.vital_signs(),
                        getattr(heartbeat, "subagents_snapshot", lambda: None)(),
                        cached.values
                        if cached is not None
                        else {
                            "thinking": heartbeat.is_thinking,
                            "working_memory_capacity": heartbeat.working_memory_capacity(),
                        },
                    ),
                ),
                name="overview.read_uncached_core" if reused else "overview.read_core",
            )
        if cached is None:
            built_at = clock.now()
            if overview_snapshot_cache_enabled:
                cached = overview_cache.publish(built_at, snapshot)
            else:
                cached = _OverviewCoreSnapshot(built_at, overview_cache._approved_values(snapshot))
        current_fields = {
            "maintenance_paused": paused,
            "restart_required": restart_required() if restart_required else False,
        }
        background_running = (
            background_key is not None
            and allows_conversation is not None
            and allows_conversation(background_key)
        )
        if memos_store is not None:
            memo_rows = (
                await asyncio.to_thread(memos_store.list_memos) if memos_store.enabled else ()
            )
            memos = [
                MemoSummary(
                    id=row.id,
                    content=row.content,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in memo_rows
            ]
            memos_enabled = memos_store.enabled
        else:
            memos = []
            memos_enabled = False
        return {
            "version": __version__,
            **snapshot,
            "memos": memos,
            "memos_enabled": memos_enabled,
            **current_fields,
            "built_at": cached.built_at.isoformat(),
            "stale": reused,
            **({"background_images_running": True} if background_running else {}),
            "reply_reference": (
                {
                    "content": reference.content,
                    "time": reference.timestamp.isoformat(),
                    "visibility": reference.visibility.value,
                    "channel": reference.metadata.get("channel", ""),
                }
                if reference is not None
                else None
            ),
        }

    @app.get(
        "/api/monitor/pseudo-cli",
        response_model=PseudoCliSnapshotResponse,
        response_model_exclude_unset=True,
    )
    async def pseudo_cli(
        _token: Annotated[str, Depends(require_ready)],
        response: Response,
        include_memory: bool = True,
        memory_before: str | None = None,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if memory_before is not None and (
            not include_memory or not re.fullmatch("[0-9a-f]{32}", memory_before)
        ):
            raise HTTPException(422, detail="记忆翻页参数无效。")
        try:
            snapshot, memory = await bridge.call(
                lambda: _read_pseudo_cli(
                    heartbeat.pseudo_cli_snapshot,
                    (lambda: heartbeat.pseudo_cli_memory_snapshot(memory_before))
                    if include_memory
                    else None,
                ),
                name="heartbeat.pseudo_cli_snapshot",
            )
        except FocusChangedError as error:
            raise HTTPException(409, detail="记忆已更新，请从最新一页重新查看。") from error
        snapshot = snapshot or idle_snapshot(clock.now())
        tools = {
            "发声与互动": "communicate",
            "窗口与翻页": "navigation",
            "记忆与助手": "memory",
            "大厅行动": "lobby",
        }
        rendered_tools = {
            label: [
                {"name": item["name"], "brief": item.get("description", item.get("brief", ""))}
                for item in snapshot.tools_by_category.get(key, [])
            ]
            for label, key in tools.items()
        }
        layers = list(snapshot.layers)
        if not layers:
            layers = ["待机"] if snapshot.mode == "idle" else ["大厅"]
            if snapshot.mode == "in_conversation" and snapshot.active_scope:
                layers.append(snapshot.active_scope)
        return {
            "mode": snapshot.mode,
            "page_kind": snapshot.page_kind
            or ("conversation" if snapshot.mode == "in_conversation" else snapshot.mode),
            "updated_at": snapshot.updated_at.isoformat(),
            "active_scope": snapshot.active_scope,
            "page_index": snapshot.page_index,
            "has_older": snapshot.has_older,
            "has_newer": snapshot.has_newer,
            "pending_newer_count": snapshot.pending_newer_count,
            "title_bar": snapshot.title_bar,
            "body_text": snapshot.body_text,
            "status_bar": snapshot.status_bar,
            "full_screen_text": snapshot.full_screen_text,
            "model_context_text": snapshot.model_context_text,
            "request_source": snapshot.request.source if snapshot.request else "",
            "request_started_at": snapshot.request.started_at if snapshot.request else None,
            "request_status": snapshot.request.status if snapshot.request else None,
            "request_images": snapshot.request.images if snapshot.request else [],
            "tools_by_category": rendered_tools if snapshot.mode != "idle" else {},
            "layers": layers,
            "working_memory": memory,
        }

    @app.get(
        "/api/monitor/pseudo-cli/images/{image_ref}",
        response_class=Response,
        responses={200: {"content": {"image/*": {}}}},
    )
    async def pseudo_cli_image(
        _token: Annotated[str, Depends(require_ready)], image_ref: str
    ) -> Response:
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        image = await bridge.run(
            lambda: heartbeat.pseudo_cli_image(image_ref), name="heartbeat.pseudo_cli_image"
        )
        if image is None:
            raise HTTPException(404, detail="该请求的图片已失效。", headers=headers)
        return Response(image.data, media_type=image.mime, headers=headers)

    @app.get("/api/live-round")
    async def live_round(
        _token: Annotated[str, Depends(require_ready)], conversation: str | None = None
    ) -> dict[str, Any]:
        key = _conversation_key(conversation) if conversation is not None else None
        if key is not None and (allows_conversation is None or not allows_conversation(key)):
            raise HTTPException(404, detail="会话不可用。")
        snapshot = await bridge.run(
            lambda: heartbeat.live_round_snapshot(key), name="heartbeat.live_round"
        )
        background = await bridge.run(
            lambda: heartbeat.live_background_image_snapshot(key), name="heartbeat.live_background"
        )
        background_key = _snapshot_conversation(background)
        if (
            background_key is None
            or (key is not None and key != background_key)
            or allows_conversation is None
            or not allows_conversation(background_key)
        ):
            background = None
        if snapshot is None and background is not None:
            snapshot = {
                "id": background["round_id"],
                "started_at": None,
                "conversation": background["conversation"],
                "calls": [],
                "tools": [],
                "suggestion": None,
                "stage_timings": {},
                "total_first_token_ms": None,
                "background_only": True,
            }
        if snapshot is not None:
            snapshot_key = _snapshot_conversation(snapshot)
            if (key is not None and key != snapshot_key) or (
                snapshot.get("conversation") is not None
                and (
                    snapshot_key is None
                    or allows_conversation is None
                    or not allows_conversation(snapshot_key)
                )
            ):
                return {"active": False, "round": None}
            if (
                background is not None
                and snapshot_key == background_key
                and snapshot.get("id") == background.get("round_id")
            ):
                snapshot = {**snapshot, "background_images": background}
        return {"active": snapshot is not None, "round": snapshot}


def _timeline_item_allowed(
    item: dict[str, Any],
    requested: ConversationKey | None,
    allows: Callable[[ConversationKey], bool] | None,
) -> bool:
    if item["event_type"] != EVENT_BACKGROUND_IMAGES:
        return True
    trace = item["metadata"].get("background_images")
    conversation = _snapshot_conversation(trace if isinstance(trace, dict) else None)
    return (
        conversation is not None
        and allows is not None
        and (requested is None or requested == conversation)
        and allows(conversation)
    )
