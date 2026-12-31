"""Claim and dispatch a finished thought under the beat lock (D390)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from aureus.heartbeat import thought_slot
from aureus.heartbeat.activity_outcomes import collect_activity
from aureus.heartbeat.associative_thoughts import TASK as ASSOCIATION_TASK
from aureus.heartbeat.boredom_drive import MEMORY_TASK
from aureus.heartbeat.conversation_round import (
    _SummaryRecallChangedError,
    _Thought,
    _ThoughtOutcome,
)
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.heartbeat_inbox import release_after_recheck
from aureus.heartbeat.heartbeat_navigation import LOBBY_TASK
from aureus.heartbeat.lobby_motives import lost_window
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.reply_adoption import adopt_reply
from aureus.heartbeat.reply_preparation import deliver_adopted_reply
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_callbacks import CALLBACK_TASK, allows_subagent

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation
    from aureus.heartbeat.main_loop import Heartbeat


async def _collect_finished_thought(self: Heartbeat) -> None:
    """Revalidate selected sources before claiming the latest matching task snapshot."""
    expected = self._thought
    if expected is None or not expected.task.done():
        return
    # Clear, inbox revocation and maintenance must still own a finished task during this read.
    task = expected.task
    take = partial(thought_slot.take_finished, self, expected)
    if (
        expected.replying_to
        and expected.initiative is None
        and expected.inbox_discard_reason is None
        and not task.cancelled()
        and task.exception() is None
        and isinstance(outcome := task.result(), _ThoughtOutcome)
        and outcome.selected_recall is not None
    ):
        try:
            thought = await self._conversation.recall.claim_draft(outcome.selected_recall, take)
        except Exception as error:
            # Language checks chain read failures through the same source-change signal.
            source_change = isinstance(error, _SummaryRecallChangedError)
            reason = str(error) if source_change else "记忆来源核验失败"
            self._discard_inbox_thought(expected, f"{reason}，本轮未投递。")
            await _collect_claimed(self, take())
            if not source_change or error.__cause__ is not None:
                raise
            return
    else:
        thought = take()
    await _collect_claimed(self, thought)


async def _collect_claimed(self: Heartbeat, thought: _Thought | None) -> None:
    if thought is None:
        return
    try:
        await self._collect_outcome(thought)
    finally:
        if thought.round_trace:
            thought.round_trace.cancel_sticker()


async def _collect_lobby(
    thought: _Thought,
    navigation: PlannerNavigation,
    working_current: Callable[[int | None], bool],
) -> None:
    """Apply a valid lobby result after its task has released the slot."""
    result = None if thought.task.cancelled() else thought.task.result()
    plan = result if isinstance(result, Plan) and thought.inbox_discard_reason is None else None
    if plan and plan.continuation and not working_current(plan.continuation.working_revision):
        plan = None
    trace = thought.round_trace
    navigation.motives.decided(
        accepted=plan is not None or bool(trace and trace.planner_dispatched),
        waiting=bool(plan and plan.wait_seconds),
    )
    if plan and plan.navigation is not None:
        await navigation.apply(plan.navigation, plan.continuation)
    elif plan and plan.lobby_action is not None:
        navigation.pending_lobby_action = plan.lobby_action
        navigation.continuation = plan.continuation
    elif plan and plan.wait_seconds:
        navigation.wait(plan.wait_seconds)
    else:
        navigation.rest()


async def _settle_interruption(
    self: Heartbeat, thought: _Thought, rest_navigation: Callable[[], None]
) -> bool:
    """Heartbeat owns the requeue, restart counter and abandonment log for a claimed task."""
    callback = thought.task.get_name() == CALLBACK_TASK
    if callback and (
        thought.task.cancelled() or not allows_subagent(self, thought.replying_to[-1].perception)
    ):
        rest_navigation()
        return True
    inbox = self._platform_inbox
    residence = thought.replying_to[-1].residence if thought.replying_to else None
    target_key = self._thought_conversation(thought)
    route_allowed = inbox is not None and target_key is not None and inbox.allows(target_key)
    lost_permission = residence is not None and (
        inbox is None
        or not route_allowed
        or (not thought.preserve_inbox_batch and not inbox.permits(residence))
    )
    if thought.inbox_discard_reason is not None or lost_permission:
        rest_navigation()
        if lost_permission:
            self._clear_planner_restarts(target_key)
        reason = thought.inbox_discard_reason or "会话已失去阅读权限，未投递。"
        self._record_interrupted_round(thought, reason)
        if thought.initiative is not None:
            await self._collect_initiative(thought, _ThoughtOutcome(notice=reason))
        if thought.preserve_inbox_batch and not lost_permission and not self._halt_status.halted:
            self._requeue_reply(thought)
        return True
    if thought.planner_run is not None and thought.planner_run.restart_requested:
        rest_navigation()
        self._record_interrupted_round(thought, "新消息中断了本次规划，未投递。")
        if not self._halt_status.halted:
            self._requeue_reply(thought, planner_restart=True)
        return True
    if thought.task.cancelled():
        rest_navigation()
        # Cancellation preserves the restart limit during an emergency stop (D138).
        await self._record_abandoned(thought, halted=self._halt_status.halted)
        return True
    if not callback:
        self._clear_planner_restarts(target_key)
    return False


async def _collect_outcome(self: Heartbeat, thought: _Thought) -> None:
    """Dispatch a claimed task against the current foreground window and reply queue."""
    kind = thought.task.get_name()
    if kind == LOBBY_TASK:
        await _collect_lobby(thought, self._navigation, self._conversation.context.working_current)
        return
    trace = thought.round_trace
    timed = trace.timed_chat if trace else None
    release_recheck = (
        partial(release_after_recheck, self, timed.target, trace.recheck_window_generation)
        if timed and trace and trace.recheck_window_generation is not None
        else None
    )

    def rest_navigation() -> None:
        if lost_window(self, trace):
            return
        if release_recheck:
            self._defer_record(release_recheck)
        elif thought.navigation_opened:
            self._navigation.rest()
        else:
            self._navigation.leave_idle_conversation()

    if await _settle_interruption(self, thought, rest_navigation):
        if not thought.task.cancelled():
            thought.task.exception()
        return
    outcome = await collect_activity(self, thought)
    if outcome is None:
        return
    inbox = self._platform_inbox
    bound_arrivals = self._bound_arrivals
    if inbox is not None and inbox.has_suspended and thought.replying_to and outcome.plan:
        plan = outcome.plan
        # 临时交接只复查本窗口的正文，不得借复查切入第三个窗口或另约等待。
        if trace and trace.reviewing_reply and plan.navigation:
            rest_navigation()
            return
        text_reply = plan.reply_mode == "text" and bool(outcome.reply_segments)
        outcome = replace(
            outcome,
            plan=replace(
                plan,
                wait_seconds=0,
                followup_seconds=0,
                continuation=plan.continuation if text_reply else None,
            ),
        )
    if outcome.plan and outcome.plan.navigation:
        if not self._conversation.history_current(thought.round_trace):
            rest_navigation()
            return
        if thought.replying_to:
            target = thought.replying_to[-1].perception
            if self._navigation.allows(social_scope(target)):
                if thought.round_trace is not None:
                    await self._record_reply_reference(thought, outcome.plan, target)
                await self._navigation.apply(outcome.plan.navigation, outcome.plan.continuation)
                return
        rest_navigation()
        return
    if (
        outcome.declined
        and thought.round_trace is not None
        and not thought.round_trace.planner_dispatched
        and thought.replying_to
        and thought.replying_to[-1].record.event_type == EVENT_MESSAGE
        and kind != CALLBACK_TASK
        and not thought.round_trace.is_timed_recheck
        and not self._halt_status.halted
    ):
        # A withdrawal raced preparation. Only the untouched survivors may be planned.
        remaining = await self._conversation.context.available_candidates(thought.replying_to)
        # A withdrawn background row also invalidates a page before dispatch.
        if len(remaining) < len(thought.replying_to) or not self._conversation.history_current(
            thought.round_trace
        ):
            rest_navigation()
            self._record_interrupted_round(
                thought, outcome.source_rejection or "规划前部分来信已失效。"
            )
            if remaining:
                self._requeue_reply(replace(thought, replying_to=remaining))
            return
    if outcome.timed_out:
        rest_navigation()
        self._record_interrupted_round(thought, "思考超时，本轮未完成。", reason_code="deadline")
        return
    if kind == "aureus-qzone-visit":
        self._navigation.resume_lobby_action(thought.lobby_action_continuation, "空间访问已结束。")
        return
    if kind in (MEMORY_TASK, ASSOCIATION_TASK):
        return
    if thought.initiative is not None:
        await self._collect_initiative(thought, outcome)
        return
    adopted = await adopt_reply(self, thought, outcome, rest_navigation)
    if adopted is not None:
        await deliver_adopted_reply(self, adopted, bound_arrivals, rest_navigation, release_recheck)
