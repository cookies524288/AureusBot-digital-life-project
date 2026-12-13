"""心跳唯一思考槽的任务启动与发布（D390）。"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Sequence
from typing import TYPE_CHECKING, Any

from aureus.heartbeat.conversation_round import _Thought, _ThoughtResult
from aureus.heartbeat.reply_strategy import ReplyStrategy

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _Heard, _InitiativeJob, _PlannerRun, _RoundTrace
    from aureus.heartbeat.main_loop import Heartbeat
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
