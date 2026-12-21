"""把后台任务结论交回原会话的 Planner（D339）。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from aureus.heartbeat import thought_slot
from aureus.heartbeat.conversation import _Heard
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_manager import (
    SubagentManager,
    SubagentsSnapshot,
    SubagentTaskRecord,
    current_task_results,
)
from aureus.safety import ACTION_CALL_ORGAN
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

CALLBACK_TASK = "aureus-subagent-callback"


def build_subagent_manager(self: Heartbeat) -> SubagentManager | None:
    """开启后台模式时为当前核心创建管理器。"""
    config = self._config
    if not (config.planner_subagent_enabled and config.planner_subagent_async_enabled):
        return None
    return SubagentManager(
        self._clock,
        config.planner_subagent_max_concurrent_per_session,
        lambda target: allows_subagent(self, target),
        lambda record: queue_subagent_callback(self, record),
    )


async def cancel_subagents(self: Heartbeat, reason: str) -> None:
    """清空尚未交还的结果并等待在途任务释放资源。"""
    discard_subagent_callbacks(self)
    if self._subagent_manager is not None:
        await self._subagent_manager.cancel_all(reason)


def discard_subagent_callbacks(self: Heartbeat) -> None:
    """丢弃排队的结果，并停止正在处理回调的 Planner。"""
    self._subagent_callbacks.clear()
    thought = self._thought
    if thought is not None and thought.task.get_name() == CALLBACK_TASK:
        thought_slot.cancel(self, thought)


def allows_subagent(self: Heartbeat, destination: Perception) -> bool:
    """核对全局和原会话是否仍允许后台工作。"""
    scope = social_scope(destination)
    return (
        not self._stop_requested
        and not self._halt_status.halted
        and not self._maintenance_paused
        and self._permissions.check(ACTION_CALL_ORGAN).allowed
        and destination.channel in self._sinks
        and (destination.route is None or self._platform_route_allowed(scope))
        and (
            destination.route is None
            or self._platform_inbox is None
            or self._platform_inbox.allows(scope)
        )
        and self._session_enabled(scope)
    )


def queue_subagent_callback(self: Heartbeat, record: SubagentTaskRecord) -> None:
    """向心跳交还结果并请求下一拍。"""
    self._subagent_callbacks.append(record)
    self._wake.set()


def subagents_snapshot(self: Heartbeat) -> SubagentsSnapshot | None:
    """供总览读取的脱敏投影。"""
    return self._subagent_manager.snapshot() if self._subagent_manager is not None else None


def foreground_busy(self: Heartbeat, generation: int) -> bool:
    """A pending turn or a live conversation wait still owns the foreground."""
    navigation = self._navigation
    return bool(
        self._thought
        or generation != navigation.window_generation
        or self._pending
        or self._unanswered
        or self._inbox_followups
        or self._priority_inbox_pending
        or navigation.pending_entry
        or (
            navigation.conversation_wait
            and navigation.current
            and navigation.current.key == navigation.conversation_wait[1].entry.key
            and navigation.allows(navigation.current.key)
        )
    )


async def maybe_start_subagent_callback(self: Heartbeat) -> None:
    """主思考槽空闲时，合并同一会话待处理的完成事件。"""
    if self._thought is not None:
        return
    queued = self._subagent_callbacks
    while queued and not allows_subagent(self, queued[0].destination):
        queued.popleft()
    if not queued:
        return
    first = queued[0]
    generation = self._navigation.window_generation
    if foreground_busy(self, generation) or self._reply_outbox.has_pending(first.destination):
        return
    candidates = tuple(
        item
        for item in queued
        if item.session_scope == first.session_scope
        and item.conversation_key == first.conversation_key
        and item.unsolicited == first.unsolicited
        and item.purpose == first.purpose
    )
    callbacks = await current_task_results(candidates, self._conversation.recall)
    if first not in queued:
        return
    for candidate in candidates:
        if candidate not in callbacks:
            queued.remove(candidate)
    if not callbacks or foreground_busy(self, generation):
        return
    first = callbacks[0]
    target = replace(first.destination, attachments=(), components=(), quoted_message_id=None)
    record = TimelineRecord(
        id=0,
        timestamp=self._clock.now(),
        event_type="subagent_callback",
        actor_type=ActorType.SYSTEM,
        visibility=VisibilityScope.PRIVATE,
        content="后台子代理已返回。",
        metadata={
            "is_subagent_callback": True,
            **(
                {"unsolicited_callback": True, "person_id": first.person_id}
                if first.unsolicited
                else {}
            ),
        },
    )
    internal = [_Heard(target, record, target.trust is TrustLevel.VERIFIED_USER)]
    changes = tuple(self._live_identity_changes)
    job = await self._reply_job(internal)
    # A topic can close during preparation. Keep independent siblings separate
    # until the last await before assembling their summaries.
    if len(callbacks) > 1 and any(
        batch.topics for item in callbacks if item.sources for batch in item.sources.recall
    ):
        candidates = callbacks
        callbacks = await current_task_results(candidates, self._conversation.recall)
        if first not in queued:
            return
        for candidate in candidates:
            if candidate not in callbacks:
                queued.remove(candidate)
    elif first not in queued:
        return
    if (
        not callbacks
        or callbacks[0].destination != first.destination
        or (first.unsolicited and callbacks[0].person_id != first.person_id)
        or foreground_busy(self, job.window_generation or generation)
        or self._reply_outbox.has_pending(target)
    ):
        if job.window_generation is not None:
            self._navigation.leave_idle_conversation(
                key=social_scope(target), window_generation=job.window_generation
            )
        return
    summaries = []
    for callback in callbacks:
        finished_at = callback.finished_at or callback.created_at
        elapsed = max(0.0, (finished_at - callback.created_at).total_seconds())
        label = {"completed": "已完成", "failed": "失败", "timeout": "超时"}[callback.status]
        summaries.append(
            f"[后台子代理任务 {callback.task_id} {label}（耗时 {elapsed:.1f}s）] "
            f"结论：{callback.result_summary}",
        )
    job = replace(
        job,
        effects=None,
        target_candidates=(),
        subagent_callback_text="\n".join(summaries),
        subagent_sources=tuple(item.sources for item in callbacks if item.sources is not None),
        subagent_destination=target,
        callback_purpose=first.purpose,
    )
    for callback in callbacks:
        queued.remove(callback)
    if not allows_subagent(self, target):
        return
    if changes == tuple(self._live_identity_changes):
        self._live_identity_changes.clear()
    thought_slot.start(
        self,
        self._conversation._think(job),
        name=CALLBACK_TASK,
        strategy=job.strategy,
        replying_to=internal,
    )
