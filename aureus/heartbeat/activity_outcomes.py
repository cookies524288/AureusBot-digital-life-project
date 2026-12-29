"""Settle completed non-reply activities under the beat lock (D390)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, assert_never

from aureus.attention import SummaryOutcome
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat import language_runner
from aureus.heartbeat.conversation_round import _Thought, _ThoughtOutcome
from aureus.heartbeat.diary_runner import DiaryOutcome
from aureus.heartbeat.exploration_runner import ExplorationOutcome
from aureus.heartbeat.idle_memory import EPISODE_TASK
from aureus.heartbeat.inbox_attention import InboxSelection
from aureus.heartbeat.live import RESOURCE_MEMORY, TOPIC_CONSOLE, TOPIC_RESOURCES, LiveEvent
from aureus.heartbeat.memory_consolidation import ConsolidationOutcome
from aureus.heartbeat.nightly_reflection import NightlyReflection
from aureus.heartbeat.persona_growth_runner import PersonaReviewOutcome
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.safety import ACTION_CALL_ORGAN

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


async def collect_activity(host: Heartbeat, thought: _Thought) -> _ThoughtOutcome | None:
    """Route a claimed result to its live owner, returning only conversation-shaped results.

    Heartbeat owns the active stores and event hub. Select the owner only after claiming the
    task, so a failed task raises here and never reaches a second finisher.
    """
    kind = thought.task.get_name()
    if kind == language_runner.TASK_NAME:
        # The language learner's done callback owns its batch and observes its error.
        return None
    outcome = thought.task.result()
    if kind == EPISODE_TASK:
        if outcome:
            host.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_MEMORY}))
        return None
    if kind == PROFILE_REFRESH_TASK:
        if outcome:
            host.live_events.publish(LiveEvent(TOPIC_CONSOLE, {"section": "people"}))
        return None
    assert outcome is not None and not isinstance(outcome, (bool, Plan))
    if isinstance(outcome, _ThoughtOutcome):
        return outcome
    if isinstance(outcome, InboxSelection):
        await _collect_selection(host, outcome)
    elif isinstance(outcome, SummaryOutcome):
        assert host._working_memory is not None
        await host._working_memory.finish(outcome, host._clock.now())
    elif isinstance(outcome, ConsolidationOutcome):
        assert host._memory_consolidator is not None
        host._memory_consolidator.finish(outcome, host._clock.now())
        if outcome.completed or outcome.scope is not None:
            host.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_MEMORY}))
    elif isinstance(outcome, PersonaReviewOutcome):
        await wait_for_cleanup(
            asyncio.create_task(host._finish_persona_review(outcome), name="aureus-persona-finish")
        )
    elif isinstance(outcome, DiaryOutcome):
        await host._nightly.finish_diary(outcome)
    elif isinstance(outcome, NightlyReflection):
        await host._reflection.finish(outcome)
    elif isinstance(outcome, ExplorationOutcome):
        await _collect_exploration(host, thought, outcome)
    else:
        assert_never(outcome)
    return None


async def _collect_selection(host: Heartbeat, outcome: InboxSelection) -> None:
    """Heartbeat owns arrivals and the perception queue that can preempt this pending read."""
    inbox = host._platform_inbox
    bound_arrivals = host._bound_arrivals
    if (
        inbox is None
        or not host._navigation._can_browse()
        or outcome.conversation is None
        or outcome.conversation.platform not in host._sinks
        or host._unanswered
        or not host.allows_emoji_delivery()
        or not host._permissions.check(ACTION_CALL_ORGAN).allowed
    ):
        return
    await inbox.read_selection(
        outcome,
        now=host._clock.now(),
        can_enter=lambda: (
            host._bound_arrivals == bound_arrivals
            and host._navigation._can_browse()
            and host.allows_emoji_delivery()
            and host._permissions.check(ACTION_CALL_ORGAN).allowed
        ),
        on_enter=host._submit_inbox,
    )
    await host._take_in_perceptions(browsing=True, residence=inbox.residence)


async def _collect_exploration(
    host: Heartbeat, thought: _Thought, outcome: ExplorationOutcome
) -> None:
    """Settle the source thought through its host before resuming the live lobby window."""
    assert thought.exploration is not None
    settlement = await wait_for_cleanup(
        asyncio.create_task(
            host._exploration.finish(thought.exploration, outcome), name="aureus-exploration-finish"
        )
    )
    if settlement is None:
        return
    await host._thought_runtime.settle_exploration(host, settlement.open_loop_id, settlement.share)
    if not host._focus_memory.remember_action_outcomes:
        await host._focus_memory.record_activity(
            "action", settlement.text, scope_label=None, now=host._clock.now()
        )
    host._navigation.resume_lobby_action(
        thought.lobby_action_continuation, f"探索结果：{settlement.text}。"
    )
