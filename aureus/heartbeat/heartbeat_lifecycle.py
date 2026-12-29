"""心跳启动、运行及关闭时的任务收尾（D312）。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from enum import Enum, auto
from functools import partial
from typing import TYPE_CHECKING

from aureus.attention.working_memory import TASK as WORKING_MEMORY_TASK
from aureus.common.async_cleanup import finish_after, wait_for_cleanup
from aureus.heartbeat import language_runner, thought_slot
from aureus.heartbeat.boredom_drive import MEMORY_TASK
from aureus.heartbeat.conversation import (
    _Thought,
    _ThoughtOutcome,
)
from aureus.heartbeat.downtime import Downtime, assess_downtime
from aureus.heartbeat.events import (
    EVENT_HORMONE_TRIGGERED,
    EVENT_IDENTITY_CHANGED,
    EVENT_MOOD_CAUTION_CHANGED,
    EVENT_ORGAN_CALL_ABANDONED,
    EVENT_SHUT_DOWN,
    EVENT_WOKE_UP,
)
from aureus.heartbeat.heartbeat_idle_tasks import initiative_route_allowed
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, LOBBY_TASK
from aureus.heartbeat.idle_memory import EPISODE_TASK
from aureus.heartbeat.inbox_attention import (
    SELECTION_TASK,
)
from aureus.heartbeat.inbox_contact import InitiativeContacts, restore_last_user_contact
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.perception import (
    MessageKind,
)
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.reply_records import (
    reconcile_incomplete_replies,
)
from aureus.heartbeat.subagent_callbacks import CALLBACK_TASK, cancel_subagents
from aureus.timeline import (
    ActorType,
    TimelineQuery,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


# 写进关闭记录的原因。
SHUTDOWN_REQUESTED = "按要求关闭"


SHUTDOWN_INTERRUPTED = "被中断（比如按了 Ctrl+C）"


SHUTDOWN_AFTER_ERROR = "心跳出错后关闭"


# 取消进行中的器官调用后，最多再等它这么多秒。正常情况下取消会立刻生效；
# 万一器官代码吞掉了取消，也不能让关闭流程永远卡住。
_CANCEL_WAIT_SECONDS = 5.0


type _HormoneHistory = tuple[list[Mapping[str, object]], bool]


class _Phase(Enum):
    NOT_STARTED = auto()
    RUNNING = auto()
    STOPPING = auto()
    STOPPED = auto()


async def run(
    self: Heartbeat, *, finalize: bool = True, on_started: Callable[[], None] | None = None
) -> None:
    """Restore the heartbeat and run until a stop is requested.

    Call on_started once before the first beat unless a stop is already pending.
    Set finalize=False when channels must close before final shutdown.
    """
    now, downtime = _begin_wake(self)
    cutoff = now - timedelta(minutes=self._config.incomplete_reply_grace_minutes)
    await wait_for_cleanup(
        asyncio.create_task(asyncio.to_thread(reconcile_incomplete_replies, self._timeline, cutoff))
    )
    history = await self._timeline.async_read(_read_hormone_history, self, now)
    contacts = _restore_state(self, now, history)
    if contacts is not None:
        self._last_user_contact, self._last_user_contact_at = await self._timeline.async_read(
            restore_last_user_contact, self._timeline, contacts, now
        )
    await self._initiative.restore_async(self._clock.now(), contacts)
    if self._memory_consolidator is not None:
        await self._timeline.async_read(self._memory_consolidator.restore)
    if self._language_maintenance is not None:
        await asyncio.to_thread(self._language_maintenance.restore)
    await self._timeline.async_read(self._reflection.restore)
    _finish_wake(self, now, downtime)
    reason = SHUTDOWN_REQUESTED
    async with finish_after(lambda: self.shut_down(reason, finalize=finalize)):
        try:
            if on_started is not None and not self._stop_requested:
                on_started()
            while not self._stop_requested:
                beat = asyncio.create_task(self.beat(), name="aureus-beat")
                try:
                    await asyncio.shield(beat)
                except asyncio.CancelledError:
                    self.request_stop()
                    if not beat.cancelled():
                        async with finish_after(lambda beat=beat: wait_for_cleanup(beat)):
                            raise
                    raise
                if not self._stop_requested:
                    await self._wait_for_next_beat()
        except (asyncio.CancelledError, KeyboardInterrupt):
            reason = SHUTDOWN_INTERRUPTED
            raise
        except Exception:
            reason = SHUTDOWN_AFTER_ERROR
            logger.exception("心跳出错，开始关闭")
            raise


def request_stop(self: Heartbeat) -> None:
    """请心跳停下来：跳完当前这一拍就开始关闭。"""
    if self._stop_requested:
        return
    self._stop_requested = True
    self._conversation.heuristic_prefetch.cancel_all()
    self._cancel_background_images()
    self._cancel_language_maintenance()
    self._cancel_emoji_label()
    self.live_events.pause()
    self._cancel_language_task()
    self._index_lifecycle.cancel()
    self._image_lifecycle.cancel()
    if self._platform_inbox is not None:
        self._interrupt_inbox(self._platform_inbox, "关闭时取消本批回复，未投递。")
    self._sticker_followups.clear()
    self._cancel_social_tasks()
    self._cancel_random_actions()
    self._reply_outbox.clear()
    self._wake.set()


def wake_up(self: Heartbeat) -> Downtime:
    """醒来：算出停了多久，记进时间线。

    Returns:
        停机情况。

    Raises:
        RuntimeError: 已经醒来过了。
    """
    now, downtime = _begin_wake(self)
    reconcile_incomplete_replies(
        self._timeline, now - timedelta(minutes=self._config.incomplete_reply_grace_minutes)
    )
    contacts = _restore_state(self, now, _read_hormone_history(self, now))
    if contacts is not None:
        self._last_user_contact, self._last_user_contact_at = restore_last_user_contact(
            self._timeline, contacts, now
        )
    self._initiative.restore(self._clock.now(), contacts)
    if self._memory_consolidator is not None:
        self._memory_consolidator.restore()
    if self._language_maintenance is not None:
        self._language_maintenance.restore()
    self._reflection.restore()
    return _finish_wake(self, now, downtime)


def _begin_wake(self: Heartbeat) -> tuple[datetime, Downtime]:
    if self._phase is not _Phase.NOT_STARTED:
        raise RuntimeError("心跳已经醒来过了，一个心跳对象只能运行一次")
    now = self._clock.now()
    latest = self._timeline.query(TimelineQuery(limit=1, latest=True))
    downtime = assess_downtime(latest[0] if latest else None, now)
    if self._working_memory is not None:
        self._working_memory.restore()
    self._timeline.append(
        event_type=EVENT_WOKE_UP,
        content=f"醒来了。{downtime.describe(self._timezone)}",
        actor_type=ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata=downtime.to_metadata(),
    )
    # 写在 woke_up 之后：停机时长看的是醒来前的最后一条记录，不能被这条挡住。
    return now, downtime


def _restore_state(
    self: Heartbeat, now: datetime, history: _HormoneHistory
) -> InitiativeContacts | None:
    _record_identity_changes(self)
    _restore_hormones(self, now, history)
    self._conversation.restore_monologue(now)
    self._boredom_stimulation.restore()
    if self._people is not None:
        return InitiativeContacts(
            self._people,
            self._platform_inbox.store if self._platform_inbox is not None else None,
            lambda key: initiative_route_allowed(self, key),
        )
    return None


def _finish_wake(self: Heartbeat, now: datetime, downtime: Downtime) -> Downtime:
    if self._platform_inbox is not None:
        self._platform_inbox.restore()
    elif self._people_attention is not None:
        self._people_attention.restore()
    self._nightly.restore(now)
    self._downtime = downtime
    # D57 applies to recent experiences and rolling summaries as well as the wake notice.
    self._conversation.chat_history.include_downtime = self._downtime_for_context() is not None
    self._phase = _Phase.RUNNING
    logger.info("心跳醒来：%s", downtime.describe(self._timezone))
    return downtime


def _read_hormone_history(self: Heartbeat, now: datetime) -> _HormoneHistory:
    """Read the union of the active recovery windows, in append order (D439)."""
    windows = [state.lookback() for state in (self._hormones, self._mood) if state is not None]
    if not windows:
        return [], False
    records = self._timeline.query(
        TimelineQuery(event_type=EVENT_HORMONE_TRIGGERED, since_time=now - max(windows), limit=-1)
    )
    cautious = False
    if self._mood is not None:
        latest = self._timeline.query(
            TimelineQuery(
                event_type=EVENT_MOOD_CAUTION_CHANGED,
                actor_type=ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                latest=True,
                limit=1,
            )
        )
        cautious = bool(latest) and latest[0].metadata.get("cautious") is True
    return [record.metadata for record in records], cautious


def _restore_hormones(self: Heartbeat, now: datetime, history: _HormoneHistory) -> None:
    """Apply the historical evidence on the heartbeat thread."""
    metadata, cautious = history
    if self._hormones is not None:
        restored = self._hormones.restore(metadata, now)
        if restored:
            logger.info("还原了 %s 条还没消退的激素触发", restored)
    if self._mood is not None:
        # 心情的半衰期比激素长得多，同一批记录里激素已经消退的，心情还记着（D73 第 3 条）。
        self._mood.restore(metadata, now, cautious=cautious)


def _record_identity_changes(self: Heartbeat) -> None:
    """醒来时：用户在 identity.toml 里改过设定的话，记一条「用户修改了我的设定」（D62）。

    从上一条这种记录写下的版本号之后找新的用户修改，所以每次修改只记一次；
    上次改完没来得及记就停了机，这次醒来也会补上。
    """
    if self._identity_history is None:
        return
    changes = self._identity_history.user_changes_after(_announced_version(self))
    if not changes:
        return
    layers = list(dict.fromkeys(change.layer for change in changes))
    names = "、".join(layer.describe() for layer in layers)
    self._timeline.append(
        event_type=EVENT_IDENTITY_CHANGED,
        content=f"用户修改了我的设定：{names}。",
        actor_type=ActorType.USER,
        visibility=VisibilityScope.PRIVATE,
        metadata={
            "layers": [layer.value for layer in layers],
            "version_ids": [change.id for change in changes],
            "up_to_version_id": changes[-1].id,
        },
    )
    self._identity_changes = layers
    logger.info("用户修改了设定：%s", names)


def _announced_version(self: Heartbeat) -> int:
    """上一条「用户修改了我的设定」记到了哪个版本；没有、或者读不懂时是 0。

    读不懂时从头找：最多把以前的修改再说一遍，不会漏掉。
    """
    latest = self._timeline.query(
        TimelineQuery(event_type=EVENT_IDENTITY_CHANGED, limit=1, latest=True)
    )
    if not latest:
        return 0
    value = latest[0].metadata.get("up_to_version_id")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    logger.warning("上一条设定修改记录里的版本号读不懂，从头找用户的修改")
    return 0


async def shut_down(
    self: Heartbeat, reason: str = SHUTDOWN_REQUESTED, *, finalize: bool = True
) -> None:
    """停止新工作并收尾；通道仍在运行时，把最后留痕交给组装层。

    Args:
        self: 协调运行状态的心跳。
        reason: 为什么关闭，写进关闭记录。
        finalize: 是否在这里排空最后的回执并写关闭记录。
    """
    if self._phase is _Phase.RUNNING:
        self.request_stop()
    async with self._beat_lock:
        await wait_for_cleanup(
            asyncio.create_task(_finish_shutdown(self, reason, finalize), name="aureus-shutdown")
        )


async def _finish_shutdown(self: Heartbeat, reason: str, finalize: bool) -> None:
    """持有拍锁收尾，等待方取消时仍排空已收到的消息。"""
    async with finish_after(partial(_finalize_shutdown, self) if finalize else None):
        await _shut_down(self, reason)


async def _shut_down(self: Heartbeat, reason: str) -> None:
    if self._phase is _Phase.NOT_STARTED:
        # 没醒来过就没有什么可收尾的；也不写关闭记录，免得下次醒来误以为运行过。
        self._phase = _Phase.STOPPED
        return
    if self._phase is not _Phase.RUNNING:
        return
    self._phase = _Phase.STOPPING
    self._cancel_background_images()
    self._navigation.motives.close()
    await _stop_focus_tasks(self)
    await cancel_subagents(self, "关机")
    image_worker = self._background_image_worker
    recall = self._conversation.expression_recall
    maintenance = self._emoji_maintenance
    language_maintenance = self._language_maintenance
    async with (
        finish_after(self._social_observer.finish if self._social_observer else None),
        finish_after(recall.close if recall is not None else None),
        finish_after(image_worker.wait if image_worker is not None else None),
        finish_after(lambda: self._index_lifecycle.close(_CANCEL_WAIT_SECONDS)),
        finish_after(lambda: self._image_lifecycle.close(_CANCEL_WAIT_SECONDS)),
        finish_after(maintenance.wait if maintenance is not None else None),
        finish_after(language_maintenance.wait if language_maintenance is not None else None),
        finish_after(self._collect_finished_judgments),
    ):
        await self._settle_thought_before_shutdown()
    if self._pending_social:
        await asyncio.gather(*self._pending_social.values(), return_exceptions=True)
    await self._sticker_followups.wait()
    await self._take_in_perceptions()
    self._shutdown_reason = reason


async def finalize_shutdown(self: Heartbeat) -> None:
    """通道退出后落最后的回执和关闭记录；不开始新工作。"""
    async with self._beat_lock:
        await wait_for_cleanup(
            asyncio.create_task(_finalize_shutdown(self), name="aureus-finalize-shutdown")
        )


async def _finalize_shutdown(self: Heartbeat) -> None:
    if self._phase is not _Phase.STOPPING:
        return
    try:
        await self._flush_deferred_records()
        if (reason := self._shutdown_reason) is not None:
            await self._timeline.async_append(
                event_type=EVENT_SHUT_DOWN,
                content=f"关闭：{reason}。",
                actor_type=ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata={"reason": reason, "unanswered_messages": len(self._unanswered)},
            )
            logger.info("心跳已关闭：%s", reason)
    finally:
        self._phase = _Phase.STOPPED


async def _wait_for_next_beat(self: Heartbeat) -> None:
    """等到有事（新感知、想法有结果、要求停下）或者到了定时拍。"""
    with contextlib.suppress(TimeoutError):
        timeout = None if self._maintenance_paused else await self.seconds_until_next_beat()
        if timeout is not None and self._typo_due:
            due = min(deadline for deadline, _ in self._typo_due)
            timeout = min(timeout, max(0.0, (due - self._clock.now()).total_seconds()))
        if timeout is not None and self._has_language_organ():
            due = self._language_due_at()
            now = self._clock.now()
            if due is not None and due > now:
                timeout = min(timeout, (due - now).total_seconds())
        await asyncio.wait_for(self._wake.wait(), timeout=timeout)
    # 先清掉再跳：清掉之后才来的事会重新叫醒；之前来的事，接下来这一拍都会处理。
    self._wake.clear()


async def _settle_thought_before_shutdown(self: Heartbeat) -> None:
    """关闭前：等进行中的想法最多 shutdown_grace_seconds 秒，等不到就取消（D41 第 6 条）。"""
    thought = self._thought
    task = thought.task if thought is not None else self._maintenance_task
    if task is None:
        return
    if not task.done() and (thought is not None or not task.cancelling()):
        logger.info("等进行中的器官调用结束，最多 %s 秒", self._config.shutdown_grace_seconds)
        await asyncio.wait({task}, timeout=self._config.shutdown_grace_seconds)
    if not task.done():
        if self._maintenance_task is task:
            thought_slot.cancel_maintenance_task(self, task)
        elif thought is None or not thought_slot.cancel(self, thought):
            return
        await asyncio.wait({task}, timeout=_CANCEL_WAIT_SECONDS)
        if not task.done():
            self._conversation.planning.close_tool_activity()
    if self._maintenance_task is task:
        if not thought_slot.take_maintenance_task(self, task):
            task.add_done_callback(
                lambda completed: thought_slot.on_maintenance_task_done(self, completed)
            )
            logger.warning("维护任务取消后 %s 秒还没停下，不再等它", _CANCEL_WAIT_SECONDS)
        return
    if thought is None or self._thought is None or self._thought.task is not task:
        return
    if not task.done():
        logger.warning("器官调用取消后 %s 秒还没停下，不再等它", _CANCEL_WAIT_SECONDS)
    elif not task.cancelled():
        await self._collect_finished_thought()
        return
    latest = thought_slot.take_for_abandonment(self, thought)
    if latest is None:
        return
    await self._record_abandoned(latest, halted=False)


def _cancel_focus_tasks(self: Heartbeat) -> set[asyncio.Task[None]]:
    """通知页面审阅和摘要压缩取消。"""
    tasks = set(self._focus_tasks)
    for task in tasks:
        if not task.done() and not task.cancelling():
            task.cancel()
    return tasks


async def _stop_focus_tasks(self: Heartbeat) -> None:
    """关闭前短暂等待 focus 完成落库，超时再取消。"""
    tasks = {task for task in self._focus_tasks if not task.done()}
    pending: set[asyncio.Task[None]] = tasks
    if tasks and self._config.shutdown_grace_seconds > 0:
        grace = min(self._config.shutdown_grace_seconds, _CANCEL_WAIT_SECONDS)
        _, pending = await asyncio.wait(tasks, timeout=grace)
        self._focus_tasks.difference_update(task for task in tasks if task.done())
    if pending:
        for task in pending:
            if not task.done() and not task.cancelling():
                task.cancel()
        _, still_pending = await asyncio.wait(pending, timeout=_CANCEL_WAIT_SECONDS)
        self._focus_tasks.difference_update(task for task in pending if task.done())
        if still_pending:
            logger.warning("focus 任务取消后仍未停止：%s 项", len(still_pending))


def is_background_thought(thought: _Thought) -> bool:
    """识别取消后无需写入时间线的后台工作（D352）。"""
    return thought.exploration is not None or thought.task.get_name() in (
        SELECTION_TASK,
        LOBBY_TASK,
        ENTERED_TASK,
        "aureus-diary",
        REFLECTION_TASK,
        "aureus-persona-review",
        language_runner.TASK_NAME,
        "aureus-memory-consolidation",
        PROFILE_REFRESH_TASK,
        EPISODE_TASK,
        WORKING_MEMORY_TASK,
        "aureus-qzone-visit",
        "aureus-associative-thought",
        MEMORY_TASK,
    )


async def _record_abandoned(self: Heartbeat, thought: _Thought, *, halted: bool) -> None:
    """记下被取消的想法：网关没机会记账，这次可能用掉的 token 不在账本里（0.8 已知缺口）。

    Args:
        self: 协调运行状态的心跳。
        thought: 被取消的想法。
        halted: 是因为急停取消的；否则是关闭时等不到。
    """
    self._invalidate_judgments(round_trace=thought.round_trace)
    if thought.inbox_discard_reason is not None:
        self._record_interrupted_round(thought, thought.inbox_discard_reason)
        return
    if thought.task.get_name() == CALLBACK_TASK or is_background_thought(thought):
        return
    if thought.initiative is not None:
        await self._collect_initiative(
            thought, _ThoughtOutcome(notice="急停时取消" if halted else "关闭时取消")
        )
        return
    cause = "急停时" if halted else "关闭时等不到进行中的器官调用，只好"
    self._record_interrupted_round(thought, "急停或关闭时取消，未投递。")
    await self._flush_deferred_records()
    await self._timeline.async_append(
        event_type=EVENT_ORGAN_CALL_ABANDONED,
        content=f"{cause}取消了进行中的器官调用；这次可能已经用掉的 token 没有记进账本。",
        actor_type=ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={
            "organ_id": self._config.reply_organ,
            **self._round_metadata(thought),
        },
    )
    self._deliver(
        thought.replying_to[-1].perception,
        "急停中，这条消息已经记下，没有回复。" if halted else "正在关闭，这条消息来不及回复了。",
        MessageKind.NOTICE,
    )


async def beat(self: Heartbeat) -> None:
    """以互斥方式执行一拍心跳。"""
    async with self._beat_lock:
        if self._phase is not _Phase.RUNNING:
            raise RuntimeError("心跳没有在运行，不能跳")
        await self._beat()


def on_thought_done(self: Heartbeat, _task: asyncio.Task[object]) -> None:
    """唤醒下一拍收取后台想法结果。"""
    self._wake.set()
