"""Adopt the selected original and apply the Planner's decision before delivery (D443)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from aureus.heartbeat.conversation_identity import _is_proactive_entry, _person_id_of
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK
from aureus.heartbeat.heartbeat_routing import _platform_key
from aureus.heartbeat.lobby_motives import lost_window
from aureus.heartbeat.perception import MessageKind, TrustLevel
from aureus.heartbeat.planning import robot_reason
from aureus.heartbeat.reply_outbox import valid_reply_parts
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_callbacks import CALLBACK_TASK, allows_subagent
from aureus.safety import ACTION_CALL_ORGAN, ACTION_REPLY_TO_USER

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _Heard, _RoundTrace, _Thought, _ThoughtOutcome
    from aureus.heartbeat.inbox_attention import InboxAttention, InboxResidence
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.perception import Perception

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class AdoptedReply:
    """Keep the adopted target and actual residence across asynchronous delivery checks."""

    thought: _Thought
    outcome: _ThoughtOutcome
    selected: _Heard
    inbox: InboxAttention | None
    residence: InboxResidence | None
    person_id: int | None
    callback: bool
    unsolicited: bool
    used_platform_history: bool


def _select_target(
    self: Heartbeat,
    thought: _Thought,
    outcome: _ThoughtOutcome,
    rest_navigation: Callable[[], None],
) -> _Heard | None:
    """Use the live foreground window and the host's interrupted-round accounting."""
    trace = thought.round_trace
    inbox = self._platform_inbox
    if outcome.source_rejection:
        rest_navigation()
        self._record_interrupted_round(thought, outcome.source_rejection)
        return None
    selected = thought.replying_to[-1]
    if outcome.target_record_id is not None:
        candidate = next(
            (heard for heard in thought.replying_to if heard.handle == outcome.target_record_id),
            None,
        )
        if candidate is None:
            rest_navigation()
            self._record_interrupted_round(thought, "回复目标不在本批，未投递。")
            return None
        selected = candidate
    if len(thought.replying_to) > 1 and _platform_key(selected) is not None:
        failure = outcome.notice
        if not failure and outcome.declined and outcome.plan is None and thought.round_trace:
            failure = next(
                (
                    action.reason
                    for action in reversed(thought.round_trace.actions)
                    if action.action == "planner" and action.status == "failed"
                ),
                "",
            )
        if failure:
            rest_navigation()
            self._record_interrupted_round(thought, failure)
            return None
    if lost_window(self, trace):
        self._record_interrupted_round(thought, "主动联系窗口已切换，未投递。")
        return None
    target_key = _platform_key(selected)
    if not self._conversation.source_available(selected) or not self._conversation.history_current(
        thought.round_trace
    ):
        rest_navigation()
        self._record_interrupted_round(thought, "回复原件已不可用，未投递。")
        return None
    if target_key is not None and inbox is not None and not inbox.allows(target_key):
        rest_navigation()
        self._clear_planner_restarts(target_key)
        self._record_interrupted_round(thought, "会话已失去阅读权限，未投递。")
        return None
    if trace and not self._chat_round_current(trace, selected):
        rest_navigation()
        self._record_interrupted_round(thought, "回看已被新来信替代或叮嘱已失效，不投递。")
        return None
    return selected


async def _apply_plan(
    self: Heartbeat,
    thought: _Thought,
    selected: _Heard,
    outcome: _ThoughtOutcome,
    callback: bool,
    inbox: InboxAttention | None,
) -> InboxResidence | None:
    """Release the host's suspended batches only when applying the plan ends active residence."""
    target, target_key = selected.perception, _platform_key(selected)
    residence = thought.replying_to[-1].residence
    if inbox is not None and outcome.plan is not None and not self._halt_status.halted:
        plan = outcome.plan
        if callback:
            plan = replace(plan, special_contact=None, robot=None)
        if plan.stay_in_conversation and not (
            self._permissions.check(ACTION_CALL_ORGAN).allowed and self.allows_emoji_delivery()
        ):
            plan = replace(plan, stay_in_conversation=None)
        was_active = inbox.active_conversation == target_key and target_key is not None
        await inbox.apply_plan(plan, target, selected.record, now=self._clock.now())
        if inbox.residence is not None and inbox.residence.conversation == target_key:
            residence = inbox.residence
            if was_active and inbox.active_conversation is None:
                self._release_residence_batches(residence)
    elif (
        not callback
        and self._people_attention is not None
        and outcome.plan is not None
        and outcome.plan.robot is not None
        and outcome.plan.robot_target is not None
        and target.trust is not TrustLevel.UNVERIFIED
        and target.route is None
        and not self._halt_status.halted
    ):
        await self._people_attention.set_robot(
            outcome.plan.robot_target,
            outcome.plan.robot,
            by="planner",
            verified=False,
            reason=robot_reason(outcome.plan.reason),
            source_record_id=selected.record.id,
        )
    return residence


async def adopt_reply(
    self: Heartbeat,
    thought: _Thought,
    outcome: _ThoughtOutcome,
    rest_navigation: Callable[[], None],
) -> AdoptedReply | None:
    """Resolve the host's pending records and current permissions before preparing a reply."""
    selected = _select_target(self, thought, outcome, rest_navigation)
    if selected is None:
        return None
    target = selected.perception
    trace = thought.round_trace
    timed = trace.timed_chat if trace else None
    kind = thought.task.get_name()
    callback = kind == CALLBACK_TASK
    inbox = self._platform_inbox
    retention = self.history_retention
    unsolicited = (
        _is_proactive_entry(selected.record)
        or bool(timed and timed.unsolicited)
        or selected.record.metadata.get("unsolicited_callback") is True
    )
    if thought.start_background_images is not None:
        thought.start_background_images()
    used_platform_history = trace is not None and trace.used_platform_history
    if used_platform_history and outcome.plan is not None:
        outcome = replace(outcome, plan=replace(outcome.plan, reason=""))
    if trace is not None and retention is not None and not self._halt_status.halted:
        preview, history = trace.cleanup_preview, self._conversation.platform_history
        if preview is not None and history is not None and history.permits(preview.scope.key):
            retention.publish(preview)
    person_id = _person_id_of(selected.record)
    residence = await _apply_plan(self, thought, selected, outcome, callback, inbox)
    await self._flush_deferred_records()
    if callback and not allows_subagent(self, target):
        rest_navigation()
        return None
    if not callback:
        await self._record_reply_reference(thought, outcome.reference_plan, target)
    if outcome.declined:
        waiting = bool(
            not callback
            and outcome.plan
            and outcome.plan.wait_seconds
            and self.allows_emoji_delivery()
            and await wait_in_conversation(self, target, outcome.plan.wait_seconds, trace)
        )
        if not waiting or self._navigation.conversation_wait is None:
            rest_navigation()
        if (
            outcome.plan is not None
            and not callback
            and not waiting
            and not (trace and trace.reviewing_reply)
        ):
            if self._hormones is not None and outcome.effects and outcome.effects.may_cold_shoulder:
                self._hormones.note_decline(person_id, self._clock.now())
            await self._record_declined(thought, outcome.plan, outcome.effects)
        return None
    if outcome.response is None and outcome.emoji is None and outcome.qq_action is None:
        rest_navigation()
        if (
            outcome.notice
            and not callback
            and not unsolicited
            and not (timed and timed.kind == "reminder")
        ):
            self._deliver(target, outcome.notice, MessageKind.NOTICE)
        return None
    if not valid_reply_parts(outcome.reply_segments, outcome.emoji, outcome.qq_action):
        rest_navigation()
        return None
    reply_permission = self._permissions.check(ACTION_REPLY_TO_USER)
    if not reply_permission.allowed:
        rest_navigation()
        # Denied drafts must never appear as spoken messages.
        logger.warning("回复被权限检查拦下：%s", reply_permission.reason)
        await self._record_round_delivery_block(thought, "回复权限检查未通过，未投递。")
        if (
            not callback
            and kind != ENTERED_TASK
            and not unsolicited
            and not (timed and timed.kind == "reminder")
        ):
            self._deliver(
                target,
                f"{reply_permission.reason}。这条消息已经记下，没有回复。",
                MessageKind.NOTICE,
            )
        return None
    return AdoptedReply(
        thought=thought,
        outcome=outcome,
        selected=selected,
        inbox=inbox,
        residence=residence,
        person_id=person_id,
        callback=callback,
        unsolicited=unsolicited,
        used_platform_history=used_platform_history,
    )


async def wait_in_conversation(
    self: Heartbeat,
    target: Perception,
    seconds: int,
    trace: _RoundTrace | None,
    *,
    answered: bool = False,
    window_generation: int | None = None,
) -> bool:
    """Register a wait with the active navigation window or the host's chat scheduler."""
    if trace is not None and trace.is_timed_recheck:
        return False
    if target.route is None or not target.route.message_id:
        # A deferred local wait owns the original window, even on same-key reentry.
        if (
            window_generation is not None
            and self._navigation.window_generation != window_generation
        ):
            return False
        return self._navigation.wait_conversation(social_scope(target), seconds)
    if (chat := self._conversation.chat_plugins) is not None:
        return await chat.recheck("wait", target, seconds, answered=answered)
    return False
