"""回合和后台图像的记录及快照（D312）。"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from aureus.common.sqlite import WriteGateTimeoutError
from aureus.heartbeat.conversation import (
    _ReplyJob,
    _Thought,
)
from aureus.heartbeat.events import (
    EVENT_BACKGROUND_IMAGES,
    EVENT_PLANNING_INTERRUPTED,
    EVENT_REPLY_DECLINED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.heartbeat_lifecycle import (
    _Phase,
)
from aureus.heartbeat.inbox_media import describe_ordinary_image
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import (
    MediaReference,
    Perception,
)
from aureus.heartbeat.planning import (
    Plan,
)
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.round_trace import BackgroundImageTrace
from aureus.hormones import (
    HormoneEffects,
)
from aureus.organs import ModelPreference
from aureus.timeline import (
    ActorType,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.image_recognition import RecognitionTicket
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


@dataclass
class ImageObserver:
    """Only the foreground observer follows navigation. Worker grants are independent."""

    key: ConversationKey
    ticket: RecognitionTicket | None = None

    def detach(self) -> None:
        """Release the foreground listener without invalidating an authorized write."""
        if self.ticket is not None:
            self.ticket.detach()


def _allows_background_images(self: Heartbeat, key: ConversationKey) -> bool:
    history = self._conversation.platform_history
    return (
        history is not None
        and key.platform in self._sinks
        and history.permits(key)
        and self._session_enabled(key)
        and not self._stop_requested
        and not self._maintenance_paused
        and not self._halt_status.halted
    )


async def _read_background_image(
    self: Heartbeat, source: Perception, attachment: MediaReference
) -> tuple[bytes, str] | None:
    read = self._conversation.inbox_media.read
    if read is None or not self._allows_background_images(ConversationKey.from_perception(source)):
        return None
    return await read(source, attachment)


async def _describe_background_image(
    self: Heartbeat,
    _source: Perception,
    _attachment: MediaReference,
    data: bytes,
    mime: str,
    preference: ModelPreference,
    current: Callable[[], Awaitable[bool]],
) -> str:
    # A valid joiner can still submit the same input after the original subscriber leaves.
    return await describe_ordinary_image(
        self._call_organ,
        data,
        mime,
        preference,
        image_max_side=self._conversation.vision.image_max_side,
        image_compression_threshold_mb=self._conversation.vision.image_compression_threshold_mb,
        current=current,
    )


async def _index_background_image(
    self: Heartbeat, source: Perception, attachment: MediaReference, data: bytes
) -> None:
    index = self._conversation.inbox_media.index_image
    if index is not None and "image_embedding" in self._available_organs:
        await index(source, attachment, data)


def _cancel_background_images(
    self: Heartbeat,
    key: ConversationKey | None = None,
    *,
    navigation: bool = False,
) -> None:
    """Invalidate any unsubmitted callback before handling the cause of interruption."""
    observer = self._background_image_observer
    if observer and (key is None or observer.key == key):
        self._background_image_observer = None
        observer.detach()
    worker = self._background_image_worker
    if worker is None or (navigation and self._conversation.vision.continue_recognition_on_switch):
        return
    if key is None:
        self._background_images.clear()
        worker.cancel()
    else:
        _drop_live_images(self, lambda route: route == key)
        worker.cancel_scope(key)


def _drop_live_images(self: Heartbeat, revoked: Callable[[ConversationKey], bool]) -> None:
    # Hide work at revocation. Its final trace still waits for any in-flight provider receipt.
    for identity, trace in tuple(self._background_images.items()):
        if revoked(trace.conversation):
            del self._background_images[identity]


def _revoke_background_images(self: Heartbeat, allows: Callable[[ConversationKey], bool]) -> None:
    observer = self._background_image_observer
    if observer and not allows(observer.key):
        self._background_image_observer = None
        observer.detach()
    if self._background_image_worker is not None:
        _drop_live_images(self, lambda key: not allows(key))
        self._background_image_worker.cancel_disallowed(allows)


async def _wait_for_background_images(self: Heartbeat) -> None:
    if self._background_image_worker is not None:
        await self._background_image_worker.wait()


def _schedule_background_images(
    self: Heartbeat, job: _ReplyJob, round_id: int
) -> Callable[[], RecognitionTicket | None] | None:
    """Start after media lookup, or after reply thinking when only one permit exists."""
    worker = self._background_image_worker
    key = job.residence.conversation if job.residence is not None else job.history_route
    previous = self._background_image_observer
    if previous:
        if previous.key != key:
            self._cancel_background_images(previous.key, navigation=True)
        else:
            previous.detach()
            self._background_image_observer = None
    media = self._conversation.inbox_media
    if (
        worker is None
        or key is None
        or media.read is None
        or not self._allows_background_images(key)
    ):
        return None
    describe = self._conversation.vision.background_descriptions and "vlm" in self._available_organs
    index = media.index_image is not None and "image_embedding" in self._available_organs
    if not (describe or index or job.deferred_images is not None):
        return None
    observer = ImageObserver(key)
    self._background_image_observer = observer
    current = self._navigation.window_check()

    def start() -> RecognitionTicket | None:
        if (
            self._background_image_observer is not observer
            or observer.ticket is not None
            or not current()
            or not self._allows_background_images(key)
            or not (describe or index or job.deferred_images)
        ):
            return None
        deferred = job.deferred_images
        ticket = worker.start(
            key,
            job.history_visibility,
            round_id,
            job.image_history if describe or index else (),
            job.messages if describe or index else (),
            job.media_sources,
            vlm_enabled=describe,
            deferred=tuple(deferred or ()),
            declined_count=deferred.declined_count if deferred else 0,
        )
        if deferred is not None:
            deferred.clear()
        observer.ticket = ticket
        if job.round_trace is not None and (not ticket.done.is_set() or ticket.outcomes):
            job.round_trace.image_submission_sequence = ticket.sequence
        return ticket

    return start


def _round_metadata(thought: _Thought) -> dict[str, Any]:
    trace = thought.round_trace
    metadata: dict[str, Any] = dict(reply_sources(heard.record for heard in thought.replying_to))
    if trace and trace.record_ids:
        metadata["in_reply_to"] = list(trace.record_ids)
    if trace and trace.inbox_record_ids:
        metadata["in_reply_to_inbox_ids"] = list(trace.inbox_record_ids)
    if trace is not None:
        metadata["round_id"] = trace.id
        if trace.image_submission_sequence:
            metadata["image_submission_sequence"] = trace.image_submission_sequence
        if trace.forced_by_must_reply:
            metadata["forced_by_must_reply"] = True
        if (timing := trace.timing) is not None:
            metadata["stage_timings"] = timing.metadata()
            metadata.update(timing.image_snapshot())
            calls = [item for item in timing.calls_snapshot() if item["status"] != "running"]
            if calls:
                metadata["organ_calls"] = calls
            if tools := timing.tools_snapshot():
                metadata["planner_tools"] = tools
            if (total := timing.total_first_token_ms()) is not None:
                metadata["total_first_token_ms"] = total
            if (total := timing.total_end_to_end_ms()) is not None:
                metadata["total_end_to_end_ms"] = total
    return metadata


def live_round_snapshot(
    self: Heartbeat, conversation: ConversationKey | None = None
) -> dict[str, Any] | None:
    """返回当前对话轮次的耗时和已验证建议，不暴露提示词或工具参数。"""
    thought = self._thought
    trace = thought.round_trace if thought is not None else None
    if thought is None or trace is None or trace.timing is None:
        return None
    route = self._thought_conversation(thought)
    if conversation is not None and route != conversation:
        return None
    timing = trace.timing
    return {
        "id": trace.id,
        **(
            {"image_submission_sequence": trace.image_submission_sequence}
            if trace.image_submission_sequence
            else {}
        ),
        "started_at": trace.started_at.isoformat() if trace.started_at else None,
        "conversation": asdict(route) if route is not None else None,
        "calls": timing.calls_snapshot(),
        "tools": timing.tools_snapshot(),
        **timing.image_snapshot(),
        "suggestion": asdict(trace.suggestion) if trace.suggestion is not None else None,
        "stage_timings": timing.metadata(),
        "total_first_token_ms": timing.total_first_token_ms(),
        "total_end_to_end_ms": timing.total_end_to_end_ms(),
    }


def _record_background_images(self: Heartbeat, image_trace: BackgroundImageTrace) -> None:
    """同步交接安全快照；只有终态沿用启动轮次独立追加（D185）。"""
    if self._phase is _Phase.STOPPED or (
        not image_trace.image_count and image_trace.reason_code != "capacity"
    ):
        return
    identity = (
        image_trace.conversation,
        image_trace.origin_round_id,
        image_trace.submission_sequence,
    )
    if image_trace.status == "running":
        self._background_images[identity] = image_trace
    else:
        self._background_images.pop(identity, None)
        self._defer_record(lambda: _append_background_image_trace(self, image_trace))


async def _append_background_image_trace(self: Heartbeat, trace: BackgroundImageTrace) -> None:
    """后台观测记录写入失败只记日志，不中止前台回复（D185）。"""
    route = trace.conversation
    try:
        await self._timeline.async_append(
            EVENT_BACKGROUND_IMAGES,
            "后台图片描述（并行）",
            ActorType.ME,
            visibility=trace.visibility,
            metadata={
                "round_id": trace.origin_round_id,
                "channel": route.platform,
                "account_id": route.account_id,
                "message_type": route.kind,
                "recipient_id": route.recipient_id,
                "temporary_group_id": route.temporary_group_id,
                "background_images": trace.snapshot(),
            },
        )
    except (sqlite3.Error, WriteGateTimeoutError):
        logger.exception("后台图片轨迹写入失败（轮次 %s）", trace.origin_round_id)


def live_background_image_snapshot(
    self: Heartbeat, conversation: ConversationKey | None = None
) -> dict[str, Any] | None:
    """只返回当前运行中且会话匹配的后台描述状态。"""
    # A late update to an older worker must never become another window's activity.
    active = (
        trace
        for trace in reversed(self._background_images.values())
        if conversation is None or trace.conversation == conversation
    )
    trace = max(active, key=lambda item: item.submission_sequence, default=None)
    return trace.snapshot() if trace else None


def _record_interrupted_round(
    self: Heartbeat, thought: _Thought, reason: str, *, reason_code: str | None = None
) -> None:
    trace = thought.round_trace
    if trace is None:
        return
    self._invalidate_judgments(round_trace=trace)
    target = thought.replying_to[-1].perception
    metadata = self._round_metadata(thought)
    actions = [action.to_metadata() for action in trace.actions]
    # Maintenance and bounded shutdown can snapshot the interruption before cancellation
    # unwinds. Only the snapshot belongs to us. The dispatcher still owns the live trace.
    tools = metadata.get("planner_tools")
    if (
        not thought.task.done()
        and thought.task.cancelling()
        and tools
        and tools[-1]["status"] == "requested"
    ):
        tools[-1]["status"] = "cancelled"
        actions.append({"action": tools[-1]["action"], "status": "cancelled"})
    self._defer_timeline(
        EVENT_PLANNING_INTERRUPTED,
        reason,
        visibility=target.visibility,
        metadata={
            **metadata,
            "channel": target.channel,
            "actions": actions,
            **trace.attention_metadata(),
            **({"reason": reason_code} if reason_code is not None else {}),
        },
    )


async def _record_round_delivery_block(self: Heartbeat, thought: _Thought, reason: str) -> None:
    target = thought.replying_to[-1].perception
    await self._timeline.async_append(
        EVENT_REPLY_DELIVERY_FAILED,
        reason,
        ActorType.SYSTEM,
        visibility=target.visibility,
        metadata={**self._round_metadata(thought), "channel": target.channel},
    )


async def _record_declined(
    self: Heartbeat,
    thought: _Thought,
    plan: Plan,
    effects: HormoneEffects | None,
) -> None:
    """规划器明确决定不回复：只在时间线记录，不向会话发送消息（D103）。"""
    reason = plan.reason or "觉得不需要回应"
    metadata: dict[str, Any] = {
        **self._round_metadata(thought),
        "plan": plan.to_metadata(),
        "strategy": thought.strategy.to_metadata(),
    }
    if effects is not None:
        # 写明当时的怒气，回头查「为什么没回」时分得清是冷处理还是别的原因（D69 第 3 条）。
        metadata["hormones"] = effects.to_metadata()
    await self._timeline.async_append(
        event_type=EVENT_REPLY_DECLINED,
        content=f"看了刚收到的消息，决定不回复：{reason}",
        actor_type=ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata=metadata,
    )


def _defer_record(self: Heartbeat, write: Callable[[], Awaitable[None]]) -> None:
    """通道回执和同步权限回调只交接落库；由心跳记录并报告写入失败。"""
    self._deferred_records.append(write)
    self._wake.set()


def _defer_timeline(
    self: Heartbeat,
    event: str,
    content: str,
    *,
    visibility: VisibilityScope,
    metadata: dict[str, Any],
) -> None:
    async def write() -> None:
        await self._timeline.async_append(
            event, content, ActorType.ME, visibility=visibility, metadata=metadata
        )

    self._defer_record(write)


async def _flush_deferred_records(self: Heartbeat) -> None:
    while self._deferred_records:
        await self._deferred_records.popleft()()


async def flush_channel_records(self: Heartbeat) -> None:
    """保存已交回的通道结果，不开始新的一拍。"""
    async with self._beat_lock:
        await self._flush_deferred_records()
