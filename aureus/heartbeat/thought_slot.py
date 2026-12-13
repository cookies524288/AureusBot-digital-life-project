"""心跳唯一思考槽的任务启动与发布（D390）。"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

from aureus.heartbeat.conversation_round import _Thought, _ThoughtOutcome
from aureus.heartbeat.reply_strategy import ReplyStrategy

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


def start(
    host: Heartbeat,
    work: Coroutine[Any, Any, _ThoughtOutcome],
    *,
    name: str,
    strategy: ReplyStrategy,
) -> None:
    """启动尚未执行的协程；旧任务完成后仍占槽，直到心跳收集结果。"""
    if host.is_thinking:
        work.close()
        raise RuntimeError(f"思考槽已占用，不能启动 {name}")
    task = asyncio.create_task(work, name=name)
    task.add_done_callback(host._on_thought_done)
    host._thought = _Thought(task, (), strategy)
