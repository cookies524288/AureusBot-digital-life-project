"""Start a lobby turn and execute the chosen action after its thought slot is released."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Protocol

from aureus.common.time_format import format_local_time
from aureus.heartbeat import thought_slot
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.interaction_context import interaction_prompt
from aureus.heartbeat.lobby_motives import record_dispatch
from aureus.heartbeat.memo_runtime import format_memos_prompt
from aureus.heartbeat.navigation_context import lobby_context, lobby_state
from aureus.heartbeat.planner_continuation import PlannerContinuation, RecallEvidence
from aureus.heartbeat.thought_runtime import format_thoughts_prompt

if TYPE_CHECKING:
    from aureus.agenda.thoughts import Thought
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation
    from aureus.heartbeat.inbox_store import ConversationKey
    from aureus.heartbeat.planner_navigation import LobbyAction
    from aureus.heartbeat.qzone_platform import QzonePlatform
    from aureus.heartbeat.thought_runtime import ThoughtRuntime

LOBBY_TASK = "aureus-lobby"


async def start_lobby(navigation: PlannerNavigation, reason: str, now: datetime) -> bool:
    """Return whether the shared slot accepted a turn for this generation.

    The heartbeat owns the live thought and memo runtimes, strategy and slot.
    Recheck the window and incoming work after all asynchronous context reads.
    """
    host = navigation.host
    generation = navigation.window_generation
    strategy = host._current_strategy()
    thoughts = host._thought_runtime
    hint = format_thoughts_prompt(
        await thoughts.scoped_thoughts(None, lobby=True, allows=navigation.allows),
        lobby=True,
        selected=thoughts.selected,
    )
    memos = host._memo_runtime
    memos_hint = format_memos_prompt(await memos.list_memos(), timezone=navigation.timezone)
    soft_hints = await lobby_state(host, now, strategy)
    continuation = navigation.take_continuation() or PlannerContinuation()
    snapshot = await navigation.render_lobby(continuation=continuation)
    reflection = await host._reflection.snapshot()
    system_context, memories, revision = await lobby_context(
        host, now, reflection=reflection, media=navigation.conversation.chat_history.media
    )
    if (
        navigation.has_pending_input(include_priority=True)
        or generation != navigation.window_generation
        or not navigation._can_act()
    ):
        navigation.motives.invalidate()
        navigation.motives.offered = None
        return False
    if continuation.working_revision is None:
        continuation = replace(continuation, working_revision=revision)
    if reflection[0] is not None:
        proof = RecallEvidence("大厅", None, (), reflection_id=reflection[0])
        if proof not in continuation.recall:
            continuation = replace(continuation, recall=(*continuation.recall, proof))
    trace = _RoundTrace(0)

    thought_slot.start(
        host,
        navigation.conversation.planning.plan_lobby(
            interaction_prompt(
                memory=memories,
                state=(f"【当前时间】{format_local_time(now, navigation.timezone)}", *soft_hints),
                activity=(
                    hint,
                    memos_hint,
                    navigation.motives.offered.hint() if navigation.motives.offered else "",
                ),
                page=snapshot.full_screen_text,
                trigger=reason,
                task="查看目录并决定进入会话、等待或休息。",
            ),
            navigation.platforms(),
            strategy,
            partial(navigation.tool, continuation=continuation),
            lambda: generation == navigation.window_generation and navigation._can_act(),
            system_context=system_context,
            memo_operation=lambda operation: memos.operate(operation, navigation._can_act),
            memos_enabled=memos.enabled,
            record_context=record_dispatch(navigation.dispatch.prepare, trace),
            continuation=continuation,
            screen=snapshot.full_screen_text,
            background=(memories, *soft_hints),
        ),
        name=LOBBY_TASK,
        round_trace=trace,
        strategy=strategy,
    )
    return True


class _Visit(Protocol):
    def __call__(self, *, deletion_only: bool = False) -> Awaitable[None]: ...


class _Explore(Protocol):
    def __call__(self, *, thought: Thought | None, topic: str | None) -> Awaitable[None]: ...


async def execute_lobby_action(
    action: LobbyAction,
    *,
    platform: QzonePlatform | None,
    visit: _Visit,
    explore: _Explore,
    thoughts: ThoughtRuntime,
    allows: Callable[[ConversationKey], bool],
    can_act: Callable[[], bool],
) -> str | None:
    """Return a rejection reason only when a selected exploration thought expired."""
    if action.kind == "qzone":
        if platform is not None:
            if platform.config.browse_enabled and platform.config.max_browses_per_day != 0:
                await visit()
            elif await platform.write_available("delete"):
                await visit(deletion_only=True)
        return None

    thought = None
    if action.thought_id is not None:
        rows = await thoughts.scoped_thoughts(None, lobby=True, allows=allows)
        thought = next(
            (row for row in rows if row.id == action.thought_id and row.explorable),
            None,
        )
        if thought is None or not can_act():
            return "探索念头已不可用。"
    await explore(thought=thought, topic=action.topic)
    return None
