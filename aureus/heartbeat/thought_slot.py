"""心跳唯一思考槽的任务启动、更新与收集（D390）。"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from aureus.heartbeat.conversation_round import _Thought, _ThoughtResult
from aureus.heartbeat.reply_strategy import ReplyStrategy

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _Heard, _InitiativeJob, _PlannerRun, _RoundTrace
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.planner_continuation import PlannerContinuation
    from aureus.timeline import TimelineRecord


def start[Result: _ThoughtResult](
    host: Heartbeat,
    work: Coroutine[Any, Any, Result],
    *,
    name: str,
    strategy: ReplyStrategy,
    replying_to: Sequence[_Heard] = (),
    initiative: _InitiativeJob | None = None,
    exploration: TimelineRecord | None = None,
    planner_run: _PlannerRun | None = None,
    round_trace: _RoundTrace | None = None,
    navigation_opened: bool = False,
    start_background_images: Callable[[], None] | None = None,
    on_done: Callable[[asyncio.Task[Result]], None] | None = None,
) -> None:
    """旧任务完成后仍占槽，直到心跳收集结果。专属回调替代默认唤醒，须自行唤醒一次。"""
    if host.is_thinking:
        work.close()
        raise RuntimeError(f"思考槽已占用，不能启动 {name}")
    task = asyncio.create_task(work, name=name)
    task.add_done_callback(host._on_thought_done if on_done is None else on_done)
    host._thought = _Thought(
        task,
        replying_to,
        strategy,
        initiative=initiative,
        exploration=exploration,
        planner_run=planner_run,
        round_trace=round_trace,
        navigation_opened=navigation_opened,
        start_background_images=start_background_images,
    )


def _matching(host: Heartbeat, expected: _Thought | None) -> _Thought | None:
    """同一任务的冻结快照可能已更新，用任务身份找最新版本。"""
    current = host._thought
    if current is not None and expected is not None and current.task is expected.task:
        return current
    return None


def take_finished(host: Heartbeat, expected: _Thought | None) -> _Thought | None:
    """只取走已完成的原任务，先释放槽，再由调用方分派结果。"""
    current = _matching(host, expected)
    if current is None or not current.task.done():
        return None
    host._thought = None
    return current


def take_for_abandonment(host: Heartbeat, expected: _Thought | None) -> _Thought | None:
    """关机二段超时后按身份取出最新快照，不重复收束已转维护的任务。"""
    current = _matching(host, expected)
    if current is None or host._maintenance_task is current.task:
        return None
    host._thought = None
    return current


def transfer_to_maintenance(host: Heartbeat, expected: _Thought | None) -> _Thought | None:
    """将最新快照的任务同步交给维护生命周期。"""
    current = _matching(host, expected)
    if current is None:
        return None
    host._thought = None
    host._maintenance_task = current.task
    return current


def take_maintenance_task(host: Heartbeat, expected: asyncio.Task[Any]) -> bool:
    """仅清理由维护持有的同一任务，并观察已完成异常。"""
    if host._maintenance_task is not expected or not expected.done():
        return False
    if not expected.cancelled():
        expected.exception()
    host._maintenance_task = None
    return True


def on_maintenance_task_done(host: Heartbeat, task: asyncio.Task[Any]) -> None:
    """维护任务迟于有界关机等待完成时清理身份匹配的所有权。"""
    if task is host._maintenance_task:
        take_maintenance_task(host, task)
    elif not task.cancelled():
        task.exception()


def cancel_maintenance_task(host: Heartbeat, expected: asyncio.Task[Any]) -> bool:
    """只取消仍由维护持有且尚无取消请求的任务。"""
    if host._maintenance_task is not expected or expected.done():
        return False
    if expected.cancelling():
        return False
    return expected.cancel()


def cancel(host: Heartbeat, expected: _Thought, reason: str | None = None) -> bool:
    """只请求取消槽内的原任务，不触碰已移交维护的任务。"""
    current = _matching(host, expected)
    return current is not None and current.task.cancel(reason)


def set_lobby_continuation(
    host: Heartbeat, expected: _Thought, continuation: PlannerContinuation | None
) -> None:
    """将大厅规划续接到它启动的行动。"""
    current = _matching(host, expected)
    if current is not None:
        host._thought = replace(current, lobby_action_continuation=continuation)


def mark_inbox_discarded(
    host: Heartbeat, expected: _Thought, reason: str, *, preserve_batch: bool
) -> bool:
    """仅首次标记成功时，调用方才需作废判断并取消任务。"""
    current = _matching(host, expected)
    if current is None or current.inbox_discard_reason is not None:
        return False
    host._thought = replace(
        current, inbox_discard_reason=reason, preserve_inbox_batch=preserve_batch
    )
    return True


def cancel_requeue(host: Heartbeat, expected: _Thought) -> None:
    """A later clear can retire a batch previously preserved for a handoff."""
    current = _matching(host, expected)
    if current is not None and current.preserve_inbox_batch:
        host._thought = replace(current, preserve_inbox_batch=False)
