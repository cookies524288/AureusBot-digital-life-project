"""身份更新、急停与维护门控（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat import language_runner, thought_slot
from aureus.heartbeat.events import (
    EVENT_EMERGENCY_RESUME,
    EVENT_EMERGENCY_STOP,
    EVENT_IDENTITY_CHANGED,
)
from aureus.heartbeat.heartbeat_lifecycle import (
    _cancel_focus_tasks,
    _Phase,
    _stop_focus_tasks,
)
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, LOBBY_TASK
from aureus.heartbeat.subagent_callbacks import (
    CALLBACK_TASK,
    cancel_subagents,
    discard_subagent_callbacks,
)
from aureus.identity import (
    IdentityEditError,
    IdentityEditResult,
)
from aureus.timeline import (
    ActorType,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


async def apply_identity_edit(
    self: Heartbeat, persist: Callable[[], IdentityEditResult], *, via: str
) -> IdentityEditResult:
    """在共享拍锁内串行写身份文件、版本和生效身份（D241）。"""
    async with self._beat_lock:
        if self._phase is not _Phase.RUNNING or self._stop_requested:
            raise IdentityEditError("心跳已经关闭，设定没有修改。")

        async def commit() -> IdentityEditResult:
            result = await asyncio.to_thread(persist)
            user = result.identity.user
            if self._people is not None and user != self._identity.user:
                accounts = [(account.platform, account.id) for account in user.accounts]
                await asyncio.to_thread(self._people.ensure_user, user.name, accounts)
            self._identity = result.identity
            if not result.changed_layers:
                return result
            names = "、".join(layer.describe() for layer in result.changed_layers)
            self._live_identity_changes = list(result.changed_layers)
            await self._timeline.async_append(
                event_type=EVENT_IDENTITY_CHANGED,
                content=f"用户修改了我的设定：{names}。",
                actor_type=ActorType.USER,
                visibility=VisibilityScope.PRIVATE,
                metadata={
                    "layers": [layer.value for layer in result.changed_layers],
                    "up_to_version_id": result.up_to_version_id,
                    "via": via,
                },
            )
            if self._config.focus_working_memory_enabled:
                await self._focus_memory.record_activity(
                    "state", "用户修改了我的设定", scope_label=None, now=self._clock.now()
                )
            logger.info("用户通过 %s 修改了设定：%s", via, names)
            return result

        task = asyncio.create_task(commit(), name="aureus-identity-edit")
        return await wait_for_cleanup(task)


def halt(self: Heartbeat, reason: str = "") -> bool:
    """设急停，并叫醒心跳尽快跳一拍。

    Returns:
        这次新设的返回 True；本来就在急停中返回 False。

    Raises:
        OSError: 标记文件写不进去，急停没有生效。
    """
    engaged = self._emergency_stop.engage(reason)
    if engaged:
        _cancel_focus_tasks(self)
        self._navigation.rest()
        discard_subagent_callbacks(self)
        if self._subagent_manager is not None:
            self._subagent_manager.cancel_running(reason or "急停")
        self._initiative_handoff_generation += 1
        self._cancel_language_maintenance()
        self._cancel_emoji_label()
        # 先停推送，再清理：取消分段时写的记录也不该推给网页。
        self.live_events.pause()
        self._sticker_followups.clear()
        self._cancel_social_tasks()
        self._cancel_random_actions()
        self._reply_outbox.clear()
        self._index_lifecycle.cancel()
    self._wake.set()
    return engaged


def resume(self: Heartbeat) -> bool:
    """解除急停，并叫醒心跳尽快跳一拍。

    Returns:
        这次解除的返回 True；本来就不在急停中返回 False。

    Raises:
        OSError: 标记文件删不掉，急停还在。
    """
    released = self._emergency_stop.release()
    if released:
        self._index_lifecycle.reset_cooldown()
        if not self._stop_requested and not self._maintenance_paused:
            self.live_events.resume()
    self._wake.set()
    return released


def set_maintenance_paused(self: Heartbeat, paused: bool) -> None:
    """在同一进程内关停活动，保留网页控制和平台收件。"""
    if paused == self._maintenance_paused:
        return
    self._maintenance_paused = paused
    # 先停推送，再取消进行中的回复：取消时写的记录也不该推给网页。
    self._update_live_pause()
    if paused:
        _cancel_focus_tasks(self)
        self._navigation.rest()
        discard_subagent_callbacks(self)
        if self._subagent_manager is not None:
            self._subagent_manager.cancel_running("维护暂停，取消后台子代理任务")
        self._initiative_handoff_generation += 1
        self._conversation.heuristic_prefetch.cancel_all()
        self._cancel_background_images()
        self._cancel_language_maintenance()
        self._cancel_emoji_label()
        self._index_lifecycle.cancel()
        self._inbox_followups.clear()
        self._sticker_followups.clear()
        self._cancel_social_tasks()
        self._cancel_random_actions()
        self._reply_outbox.clear()
        if self._platform_inbox is not None:
            self._interrupt_inbox(self._platform_inbox, "维护暂停时取消本批回复，未投递。")
    else:
        self._index_lifecycle.reset_cooldown()
    if paused and self._thought is not None:
        thought = thought_slot.transfer_to_maintenance(self, self._thought)
        if thought is None:
            self._wake.set()
            return
        if thought.round_trace:
            thought.round_trace.cancel_sticker()
        is_language_learning = thought.task.get_name() == language_runner.TASK_NAME
        if is_language_learning or thought.task.get_name() in (
            CALLBACK_TASK,
            ENTERED_TASK,
            LOBBY_TASK,
        ):
            thought_slot.cancel_maintenance_task(self, thought.task)
        else:
            self._record_interrupted_round(
                thought, thought.inbox_discard_reason or "维护暂停时取消本轮回复，未投递。"
            )
            if thought.inbox_discard_reason is None:
                thought_slot.cancel_maintenance_task(self, thought.task)
                self._requeue_reply(thought)
    self._wake.set()


async def _watch_emergency_stop(self: Heartbeat) -> None:
    """读急停状态：变了就记进时间线；急停中就取消进行中的器官调用（D54）。"""
    status = self._emergency_stop.status()
    previous = self._halt_status
    self._halt_status = status
    self._update_live_pause()
    if status.halted:
        self._index_lifecycle.cancel()
        await _stop_focus_tasks(self)
        self._navigation.rest()
        await cancel_subagents(self, "急停")
        self._conversation.heuristic_prefetch.cancel_all()
        self._cancel_background_images()
        self._cancel_language_maintenance()
        self._cancel_emoji_label()
        self._sticker_followups.clear()
        self._cancel_social_tasks()
        self._reply_outbox.clear()
        if self._platform_inbox is not None:
            self._interrupt_inbox(self._platform_inbox, "急停时取消本批回复，未投递。")
        self._invalidate_all_judgments()
    thought = self._thought
    if (
        status.halted
        and thought is not None
        and not thought.task.done()
        and thought.inbox_discard_reason is None
    ):
        thought_slot.cancel(self, thought)
    if status.halted != previous.halted:
        if not status.halted:
            self._index_lifecycle.reset_cooldown()
        await self._flush_deferred_records()
        await self._timeline.async_append(
            event_type=EVENT_EMERGENCY_STOP if status.halted else EVENT_EMERGENCY_RESUME,
            content=f"急停生效：{status.reason}" if status.halted else "急停解除",
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={
                "reason": status.reason,
                "since": status.since.isoformat() if status.since else "",
            },
        )
        logger.warning("急停%s", f"生效：{status.reason}" if status.halted else "解除")
