"""按回合类型采用结果及安排后续工作（D312）。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from aureus.attention import (
    SummaryOutcome,
)
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat import (
    exploration_runner,
    heartbeat_flow,
    language_runner,
    thought_slot,
)
from aureus.heartbeat import persona_growth_runner as growth
from aureus.heartbeat.associative_thoughts import TASK as ASSOCIATION_TASK
from aureus.heartbeat.conversation import (
    _person_id_of,
    _Thought,
    _ThoughtOutcome,
)
from aureus.heartbeat.conversation_round import (
    _is_proactive_entry,
    _RoundTrace,
    _SummaryRecallChangedError,
)
from aureus.heartbeat.delivery_options import ReplyDeliveryOptions
from aureus.heartbeat.diary_runner import DiaryOutcome
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
)
from aureus.heartbeat.heartbeat_delivery import note_motive_delivery
from aureus.heartbeat.heartbeat_idle_tasks import authorize_contact
from aureus.heartbeat.heartbeat_inbox import release_after_recheck
from aureus.heartbeat.heartbeat_lifecycle import (
    _Phase,
)
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, LOBBY_TASK
from aureus.heartbeat.heartbeat_routing import (
    _platform_key,
)
from aureus.heartbeat.inbox_attention import (
    InboxSelection,
)
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.live import (
    RESOURCE_MEMORY,
    TOPIC_CONSOLE,
    TOPIC_RESOURCES,
    LiveEvent,
)
from aureus.heartbeat.memory_consolidation import ConsolidationOutcome
from aureus.heartbeat.nightly_reflection import NightlyReflection
from aureus.heartbeat.perception import (
    MessageKind,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.planning import (
    Plan,
    robot_reason,
)
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.reply_outbox import (
    EmojiReplyPart,
    PartReceipt,
    ReceiptTail,
    valid_reply_parts,
)
from aureus.heartbeat.reply_records import (
    INTERNAL_REPLY_RECORD,
    PLANNED_REPLY_EMOJI,
    DeliveryStamp,
)
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_callbacks import CALLBACK_TASK, allows_subagent
from aureus.heartbeat.typo_generator import TypoPlan
from aureus.hormones import (
    RetaliationMode,
)
from aureus.safety import (
    ACTION_CALL_ORGAN,
    ACTION_REPLY_TO_USER,
)
from aureus.timeline import (
    ActorType,
    TimelineRecord,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


async def _collect_finished_thought(self: Heartbeat) -> None:
    """对结果：想法有结果了，把它说的话记进时间线、发回通道；失败就发系统通知。"""
    expected = self._thought
    if expected is None or not expected.task.done():
        return
    # Clear, inbox revocation and maintenance must still own a finished task during this read.
    task = expected.task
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
            await self._conversation.recall.require_continuation(None, outcome.selected_recall)
        except Exception as error:
            # Language checks chain read failures through the same source-change signal.
            if not isinstance(error, _SummaryRecallChangedError) or error.__cause__ is not None:
                self._discard_inbox_thought(expected, "记忆来源核验失败，本轮未投递。")
                await _take_and_collect(self, expected)
                raise
            self._discard_inbox_thought(expected, "记忆来源已变化，本轮未投递。")
    await _take_and_collect(self, expected)


async def _take_and_collect(self: Heartbeat, expected: _Thought) -> None:
    thought = thought_slot.take_finished(self, expected)
    if thought is None:
        return
    try:
        await self._collect_outcome(thought)
    finally:
        if thought.round_trace:
            thought.round_trace.cancel_sticker()


async def _collect_outcome(self: Heartbeat, thought: _Thought) -> None:
    trace = thought.round_trace
    timed = trace.timed_chat if trace else None
    release_recheck = (
        partial(release_after_recheck, self, timed.target, trace.recheck_window_generation)
        if timed and trace and trace.recheck_window_generation is not None
        else None
    )

    def rest_navigation() -> None:
        if release_recheck:
            self._defer_record(release_recheck)
        elif thought.navigation_opened:
            self._navigation.rest()
        else:
            self._navigation.leave_idle_conversation()

    kind = thought.task.get_name()
    callback = kind == CALLBACK_TASK
    entered = kind == ENTERED_TASK
    if kind == LOBBY_TASK:
        plan = None
        if not thought.task.cancelled():
            result = thought.task.result()
            if thought.inbox_discard_reason is None:
                plan = result
        if (
            isinstance(plan, Plan)
            and plan.continuation
            and not self._conversation.context.working_current(plan.continuation.working_revision)
        ):
            plan = None
        self._navigation.motives.decided(
            accepted=isinstance(plan, Plan),
            waiting=isinstance(plan, Plan) and bool(plan.wait_seconds),
        )
        if isinstance(plan, Plan) and plan.navigation is not None:
            await self._navigation.apply(plan.navigation, plan.continuation)
        elif isinstance(plan, Plan) and plan.lobby_action is not None:
            self._navigation.pending_lobby_action = plan.lobby_action
            self._navigation.continuation = plan.continuation
        elif isinstance(plan, Plan) and plan.wait_seconds:
            self._navigation.wait(plan.wait_seconds)
        else:
            self._navigation.rest()
        return
    if callback and (
        thought.task.cancelled() or not allows_subagent(self, thought.replying_to[-1].perception)
    ):
        rest_navigation()
        if not thought.task.cancelled():
            thought.task.exception()
        return
    inbox = self._platform_inbox
    bound_arrivals = self._bound_arrivals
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
            self._clear_planner_restarts(self._thought_conversation(thought))
        reason = thought.inbox_discard_reason or "会话已失去阅读权限，未投递。"
        self._record_interrupted_round(thought, reason)
        if thought.initiative is not None:
            await self._collect_initiative(thought, _ThoughtOutcome(notice=reason))
        if thought.preserve_inbox_batch and not lost_permission and not self._halt_status.halted:
            self._requeue_reply(thought)
        if not thought.task.cancelled():
            thought.task.exception()
        return
    if thought.planner_run is not None and thought.planner_run.restart_requested:
        rest_navigation()
        self._record_interrupted_round(thought, "新消息中断了本次规划，未投递。")
        if not self._halt_status.halted:
            self._requeue_reply(thought)
        if not thought.task.cancelled():
            thought.task.exception()
        return
    if thought.task.cancelled():
        rest_navigation()
        # 先看是不是被取消的：急停取消不该清掉重开上限（D138）。
        await self._record_abandoned(thought, halted=self._halt_status.halted)
        return
    if not callback and (conversation := self._thought_conversation(thought)) is not None:
        self._planner_restarts.pop(conversation, None)
    if thought.task.get_name() == language_runner.TASK_NAME:
        return
    if thought.task.get_name() == PROFILE_REFRESH_TASK:
        if thought.task.result():
            self.live_events.publish(LiveEvent(TOPIC_CONSOLE, {"section": "people"}))
        return
    outcome = thought.task.result()
    assert outcome is not None and not isinstance(outcome, (bool, Plan))
    if (
        inbox is not None
        and inbox.has_suspended
        and thought.replying_to
        and isinstance(outcome, _ThoughtOutcome)
        and outcome.plan is not None
    ):
        outcome = replace(
            outcome,
            plan=replace(outcome.plan, wait_seconds=0, followup_seconds=0, continuation=None),
        )
    if isinstance(outcome, _ThoughtOutcome) and outcome.plan and outcome.plan.navigation:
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
        isinstance(outcome, _ThoughtOutcome)
        and outcome.declined
        and thought.round_trace is not None
        and not thought.round_trace.planner_dispatched
        and thought.replying_to
        and thought.replying_to[-1].record.event_type == EVENT_MESSAGE
        and not callback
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
            self._record_interrupted_round(thought, "规划前部分来信已失效。")
            if remaining:
                self._requeue_reply(replace(thought, replying_to=remaining))
            return
    if isinstance(outcome, _ThoughtOutcome) and outcome.timed_out:
        rest_navigation()
        self._record_interrupted_round(thought, "思考超时，本轮未完成。", reason_code="deadline")
        return
    if isinstance(outcome, InboxSelection):
        if (
            inbox is not None
            and self._navigation._can_browse()
            and outcome.conversation is not None
            and outcome.conversation.platform in self._sinks
            and not self._unanswered
            and self.allows_emoji_delivery()
            and self._permissions.check(ACTION_CALL_ORGAN).allowed
        ):
            await inbox.read_selection(
                outcome,
                now=self._clock.now(),
                can_enter=lambda: (
                    self._bound_arrivals == bound_arrivals
                    and self._navigation._can_browse()
                    and self.allows_emoji_delivery()
                    and self._permissions.check(ACTION_CALL_ORGAN).allowed
                ),
                on_enter=self._submit_inbox,
            )
            await self._take_in_perceptions(browsing=True, residence=inbox.residence)
        return
    if isinstance(outcome, SummaryOutcome):
        assert self._working_memory is not None
        await self._working_memory.finish(outcome, self._clock.now())
        return
    if isinstance(outcome, ConsolidationOutcome):
        assert self._memory_consolidator is not None
        self._memory_consolidator.finish(outcome, self._clock.now())
        if outcome.completed:
            self.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_MEMORY}))
        return
    if isinstance(outcome, growth.PersonaReviewOutcome):
        await wait_for_cleanup(
            asyncio.create_task(self._finish_persona_review(outcome), name="aureus-persona-finish")
        )
        return
    if isinstance(outcome, DiaryOutcome):
        await self._nightly.finish_diary(outcome)
        return
    if isinstance(outcome, NightlyReflection):
        await self._reflection.finish(outcome)
        return
    if isinstance(outcome, exploration_runner.ExplorationOutcome):
        settlement = await wait_for_cleanup(
            asyncio.create_task(
                self._exploration.finish(
                    cast(TimelineRecord, thought.exploration),
                    outcome,
                ),
                name="aureus-exploration-finish",
            )
        )
        if settlement is None:
            return
        await self._open_loop_runtime.settle_exploration(self, *settlement)
        await self._focus_memory.record_activity(
            "action",
            f"探索结果：{outcome.outcome.value}",
            scope_label=None,
            now=self._clock.now(),
        )
        self._navigation.resume_lobby_action(
            thought.lobby_action_continuation, f"探索结果：{outcome.outcome.value}。"
        )
        return
    if thought.task.get_name() == "aureus-qzone-visit":
        self._navigation.resume_lobby_action(thought.lobby_action_continuation, "空间访问已结束。")
        return
    if thought.task.get_name() in ("aureus-boredom-reminisce", ASSOCIATION_TASK):
        return
    if thought.initiative is not None:
        await self._collect_initiative(thought, outcome)
        return
    selected = thought.replying_to[-1]
    if outcome.target_record_id is not None:
        candidate = next(
            (heard for heard in thought.replying_to if heard.handle == outcome.target_record_id),
            None,
        )
        if candidate is None:
            rest_navigation()
            self._record_interrupted_round(thought, "回复目标不在本批，未投递。")
            return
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
            return
    target, target_key = selected.perception, _platform_key(selected)
    if not self._conversation.source_available(selected) or not self._conversation.history_current(
        thought.round_trace
    ):
        rest_navigation()
        self._record_interrupted_round(thought, "回复原件已不可用，未投递。")
        return
    if target_key is not None and inbox is not None and not inbox.allows(target_key):
        rest_navigation()
        self._clear_planner_restarts(target_key)
        self._record_interrupted_round(thought, "会话已失去阅读权限，未投递。")
        return
    retention = self.history_retention
    if trace and not self._chat_round_current(trace, selected):
        rest_navigation()
        self._record_interrupted_round(thought, "回看已被新来信替代或叮嘱已失效，不投递。")
        return
    unsolicited = (
        _is_proactive_entry(selected.record)
        or bool(timed and timed.unsolicited)
        or selected.record.metadata.get("unsolicited_callback") is True
    )
    if thought.start_background_images is not None:
        thought.start_background_images()
    used_platform_history = trace is not None and trace.used_platform_history
    if used_platform_history:
        plan = outcome.plan
        if plan is not None:
            outcome = replace(outcome, plan=replace(plan, reason=""))
    if trace is not None and retention is not None and not self._halt_status.halted:
        preview, history = trace.cleanup_preview, self._conversation.platform_history
        if preview is not None and history is not None and history.permits(preview.scope.key):
            retention.publish(preview)
    person_id = _person_id_of(selected.record)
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
    await self._flush_deferred_records()
    if callback and not allows_subagent(self, target):
        rest_navigation()
        return
    if kind != CALLBACK_TASK:
        await self._record_reply_reference(thought, outcome.reference_plan, target)
    if outcome.declined:
        waiting = bool(
            kind != CALLBACK_TASK
            and outcome.plan
            and outcome.plan.wait_seconds
            and self.allows_emoji_delivery()
            and await _wait_in_conversation(self, target, outcome.plan.wait_seconds, trace)
        )
        if not waiting or self._navigation.conversation_wait is None:
            rest_navigation()
        if outcome.plan is not None and not callback and not waiting:
            if self._hormones is not None and outcome.effects and outcome.effects.may_cold_shoulder:
                self._hormones.note_decline(person_id, self._clock.now())
            await self._record_declined(thought, outcome.plan, outcome.effects)
        return
    if outcome.response is None and outcome.emoji is None and outcome.qq_action is None:
        rest_navigation()
        if (
            outcome.notice
            and not callback
            and not unsolicited
            and not (timed and timed.kind == "reminder")
        ):
            self._deliver(target, outcome.notice, MessageKind.NOTICE)
        return
    segments = outcome.reply_segments
    if not valid_reply_parts(segments, outcome.emoji, outcome.qq_action):
        rest_navigation()
        return
    reply_permission = self._permissions.check(ACTION_REPLY_TO_USER)
    if not reply_permission.allowed:
        rest_navigation()
        # 器官已经返回了，但此刻不允许说话：这句话不进时间线（它没有说出口）。
        logger.warning("回复被权限检查拦下：%s", reply_permission.reason)
        await self._record_round_delivery_block(thought, "回复权限检查未通过，未投递。")
        if (
            not callback
            and not entered
            and not unsolicited
            and not (timed and timed.kind == "reminder")
        ):
            self._deliver(
                target,
                f"{reply_permission.reason}。这条消息已经记下，没有回复。",
                MessageKind.NOTICE,
            )
        return
    permit = None
    uncleared = self._reply_outbox.until_clear(target)
    target_scope = social_scope(target)
    native_contact = trace.native_contact_current if trace else None
    if unsolicited and native_contact is None:
        permit = await authorize_contact(self, target, person_id)
        if permit is None:
            rest_navigation()
            await self._record_round_delivery_block(thought, "主动联系条件未满足，未投递。")
            return
    await self._focus_memory.record_rule_items(
        (selected.record,),
        reason="自己决定回应的原消息",
        scope_label=target_key.recipient_id if target_key else target.channel,
        now=self._clock.now(),
    )
    if trace and trace.pending_empathy and record_source_kind(selected.record) == "inbox":
        # Only the selected original can qualify now. Recheck retention and deduplicate.
        await self._empathy_focus.record(
            trigger
            for trigger in trace.pending_empathy
            if trigger.source_record_id == selected.record.id
        )
    typo_plans: tuple[TypoPlan, ...] = ()
    if (
        self._typos is not None
        and segments
        and target.channel == "qq"
        and target.route is not None
        and outcome.qq_action is None
        and (outcome.plan is None or outcome.plan.reply_mode == "text")
    ):
        typo_plans = tuple(
            self._typos.plan(
                part,
                quote=self._can_quote_reply(target),
                recall=self._conversation.qq_actions_enabled
                and target.route.temporary_group_id is None,
                private=target.route.kind == "private",
            )
            for part in segments
        )
        segments = tuple(part.text for part in typo_plans)
    text = "\n".join(segments)
    round_metadata = {} if callback else self._round_metadata(thought)
    round_metadata.pop("in_reply_to", None)
    round_metadata.pop("in_reply_to_inbox_ids", None)
    metadata: dict[str, Any] = {
        "channel": target.channel,
        **round_metadata,
        INTERNAL_REPLY_RECORD: True,
        "organ_id": outcome.response.organ_id if outcome.response is not None else "planner",
        "strategy": thought.strategy.to_metadata(),
    }
    if outcome.target_record_id is not None and not callback and selected.record.id > 0:
        metadata.update(reply_sources([selected.record]))
    if not segments:
        metadata["nontext_reply"] = True
    elif outcome.emoji is not None:
        metadata[PLANNED_REPLY_EMOJI] = True
    if outcome.qq_action is not None:
        metadata["qq_action"] = outcome.qq_action.kind
    if outcome.plan and outcome.plan.reply_mode in ("repeat", "sticker_duel"):
        metadata["chat_play"] = True
    if len(segments) > 1:
        metadata["reply_segments"] = list(segments)
    if trace and trace.owner_nudge:
        metadata["chat_nudge_id"] = trace.owner_nudge.id
    if (
        trace
        and not trace.is_timed_recheck
        and outcome.plan
        and outcome.plan.followup_seconds
        and not outcome.plan.wait_seconds
    ):
        metadata["followup_seconds"] = outcome.plan.followup_seconds
    if outcome.plan is not None and not used_platform_history and not callback:
        metadata["plan"] = outcome.plan.to_metadata()
    if outcome.recall_keywords:
        metadata["recall_keywords"] = list(outcome.recall_keywords)
        metadata["recall_record_ids"] = list(outcome.recall_record_ids)
    if outcome.recall_source_keys:
        metadata["recall_source_keys"] = list(outcome.recall_source_keys)
    if outcome.recall_feedback_refs:
        metadata["recall_feedback_refs"] = list(outcome.recall_feedback_refs)
    if outcome.effects is not None:
        metadata["hormones"] = outcome.effects.to_metadata()
    if target.trust is TrustLevel.VERIFIED_USER:
        metadata["to_user"] = True
    if self._navigation.boredom and thought.navigation_opened:
        metadata["boredom_navigation"] = True
    if target.route is not None:
        metadata.update(
            account_id=target.route.account_id,
            recipient_id=target.route.recipient_id,
            message_type=target.route.kind,
            temporary_group_id=target.route.temporary_group_id,
        )
    contact_receipt: PartReceipt | None = None
    if permit is not None:
        if timed and timed.kind == "followup":
            metadata["timed_followup"] = True
        contact_details = {
            "initiative_target": permit.target_key,
            "person_id": permit.person_id,
            "reasons": ["自主决定发言"],
        }
        reply_record = await self._initiative.record_message(
            text,
            target.visibility,
            {
                **metadata,
                **contact_details,
            },
        )
        contact_receipt = self._initiative.delivery_receipts(
            reply_record,
            contact_details,
            len(segments)
            + int(outcome.emoji is not None or (outcome.qq_action is not None and not segments)),
            self._defer_record,
        )
    else:
        reply_record = await self._timeline.async_append(
            event_type=EVENT_MESSAGE,
            content=text,
            actor_type=ActorType.ME,
            visibility=target.visibility,
            metadata=metadata,
        )
    acknowledged = False
    graceful_local_delivery = (
        not callback
        and permit is None
        and self._phase is _Phase.STOPPING
        and target_key is None
        and residence is None
    )

    def route_permitted() -> bool:
        return (
            uncleared()
            and (native_contact is None or native_contact())
            and (permit is None or permit.current())
            and (not callback or allows_subagent(self, target))
            and (residence is None or (inbox is not None and inbox.permits(residence)))
            and (target_key is None or inbox is None or inbox.allows(target_key))
            and self.allows_emoji_delivery()
        )

    def check_original() -> bool:
        return (
            self._conversation.source_available(selected)
            and self._conversation.history_current(thought.round_trace)
            and (trace is None or self._chat_round_current(trace, selected, acknowledged))
        )

    def can_deliver() -> bool:
        return route_permitted() and self._session_enabled(target_scope) and check_original()

    receipt: PartReceipt | None = None
    source_ids = [
        identifier
        for heard in thought.replying_to
        if type(identifier := heard.record.metadata.get("inbox_message_id")) is int
    ]
    if (
        segments
        and target_key is not None
        and target_key.platform == "qq"
        and inbox is not None
        and outcome.emoji is None
        and (outcome.emoji_task is not None or outcome.after_text_selection is not None)
        and source_ids
        and len(source_ids) == len(thought.replying_to)
    ):
        receipt = self._register_sticker_followup(
            target_key,
            selected,
            inbox.store,
            max(source_ids),
            reply_record,
            outcome,
            len(segments),
            route_permitted,
            check_original,
        )
        if trace is not None:
            trace.sticker_selection = None
    elif outcome.emoji_task is not None:
        outcome.emoji_task.cancel()

    window_generation = self._navigation.window_generation
    confirmed_segments: set[int] = set()
    continuation = outcome.plan.continuation if outcome.plan is not None else None
    if continuation is not None and not continuation.can_resume(
        self._config.planner_max_rounds, self._config.planner_max_total_calls
    ):
        continuation = None
    nontext_confirmed = outcome.emoji is None and (outcome.qq_action is None or bool(segments))
    # A successful typo recall changes history itself. Recheck the incoming
    # original, not the obsolete page revision, before correcting or resending.
    correction_receipt = self._typo_receipt(
        target,
        typo_plans,
        lambda: (
            route_permitted()
            and self._session_enabled(target_scope)
            and self._conversation.source_available(selected)
        ),
    )
    wait_seconds = outcome.plan.wait_seconds if outcome.plan is not None else 0
    followup_seconds = metadata.get("followup_seconds", 0)
    recheck_planned = (
        kind != CALLBACK_TASK and bool(segments) and bool(wait_seconds or followup_seconds)
    )
    recheck_enqueued = False

    async def schedule_recheck() -> None:
        scheduled = False
        if can_deliver():
            if wait_seconds:
                scheduled = await _wait_in_conversation(
                    self, target, wait_seconds, trace, answered=True
                )
            elif (chat := self._conversation.chat_plugins) is not None:
                scheduled = await chat.recheck("followup", target, followup_seconds)
        if not scheduled:
            self._navigation.leave_idle_conversation(
                key=target_scope, window_generation=window_generation
            )

    def release_idle_after_receipt() -> None:
        if recheck_planned or recheck_enqueued or continuation:
            return
        if release_recheck:
            self._defer_record(release_recheck)
        else:
            self._navigation.leave_idle_conversation(
                key=target_scope, window_generation=window_generation
            )

    def after_receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
        nonlocal acknowledged, continuation, nontext_confirmed
        nonlocal recheck_enqueued, recheck_planned
        tail = None
        if receipt is not None:
            receipt(segment, accepted)
        if not accepted:
            continuation = None
            if segment is not None or not segments:
                recheck_planned = False
            release_idle_after_receipt()
            return None
        self._navigation.hops = 0
        if segment is None:
            # An accompanying sticker cannot stand in for an undelivered text reply.
            first_reply = not segments and not nontext_confirmed
            nontext_confirmed = True
        else:
            first_reply = not confirmed_segments
            confirmed_segments.add(segment)
        if first_reply and not callback and not unsolicited and (not timed or timed.kind == "wait"):
            heartbeat_flow.note_group_reply(self, target_scope, selected)
        if first_reply and self._hormones is not None and outcome.effects is not None:
            retaliated = outcome.effects.retaliation is RetaliationMode.ALLOWED
            self._hormones.note_reply(person_id, self._clock.now(), retaliated=retaliated)
        all_delivered = nontext_confirmed and len(confirmed_segments) == len(segments)
        if continuation is not None and all_delivered:
            current = self._navigation.current
            if (
                current is not None
                and current.key == target_scope
                and can_deliver()
                and self._bound_arrivals == bound_arrivals
                and not self._pending
                and not self._unanswered
                and self._thought is None
                and self._navigation._can_act()
            ):
                self._navigation.continuation = continuation
                self._navigation.pending_entry = EnterPlatformConversation(
                    current, self._config.viewport_page_size
                )
                self._wake.set()
            continuation = None
        if segment is None:
            if (
                isinstance(outcome.emoji, EmojiReplyPart)
                and (emoji_selector := self._conversation.emoji_selector) is not None
            ):
                emoji_selector.record_sent(outcome.emoji.digest)
            if not segments or len(confirmed_segments) == len(segments):
                release_idle_after_receipt()
            return None
        if (
            len(confirmed_segments) == len(segments)
            and outcome.plan is not None
            and (loop_id := outcome.plan.open_loop_id) is not None
        ):
            scope = target_scope.language_scope_key()
            self._defer_record(lambda: self._open_loop_runtime.delivered(self, loop_id, scope))
        if recheck_planned and not recheck_enqueued and len(confirmed_segments) == len(segments):
            recheck_enqueued = True
            self._defer_record(schedule_recheck)
        if callback:
            if len(confirmed_segments) == len(segments):
                release_idle_after_receipt()
            return None
        if not acknowledged:
            acknowledged = True
            tail = self._after_reply_delivery(
                selected,
                outcome.plan,
                person_id,
                reply_record,
                is_timed_followup=bool(
                    trace and trace.timed_chat and trace.timed_chat.kind == "followup"
                ),
            )
        chat = self._conversation.chat_plugins
        nudge_id = metadata.get("chat_nudge_id")
        if chat is not None and target_key is not None and nudge_id:
            nudge_target = target_key
            self._defer_record(lambda: chat.consume_nudge(nudge_target, nudge_id))
        if len(confirmed_segments) == len(segments):
            release_idle_after_receipt()
        return tail

    motive = trace.lobby_motive if trace and contact_receipt is not None else None

    def settle(segment: int | None, accepted: bool) -> ReceiptTail | None:
        contact = contact_receipt(segment, accepted) if contact_receipt is not None else None
        # A sticker can consume the D437 contact but cannot share a text motive.
        first_text = accepted and segment is not None and not acknowledged
        shared = motive if first_text and motive and motive.target == target_scope else None
        reply = after_receipt(segment, accepted)
        if contact is None and shared is None:
            return reply

        async def confirmed(stamp: DeliveryStamp) -> None:
            if contact is not None:
                await contact(stamp)
            if shared is not None:
                note_motive_delivery(self, shared, target, reply_record, stamp)
            if reply is not None:
                await reply(stamp)

        return confirmed

    if metadata.get("boredom_navigation"):
        self._navigation.boredom_reply_id = reply_record.id
    self._deliver_reply(
        target,
        reply_record,
        segments,
        options=ReplyDeliveryOptions(
            emoji=outcome.emoji,
            qq_action=outcome.qq_action,
            quote_source=outcome.quote_source,
            quote_mode=outcome.quote_mode,
            inbox_message_id=outcome.inbox_message_id,
            can_deliver=None if graceful_local_delivery else can_deliver,
            on_receipt=settle,
            on_platform_receipt=correction_receipt,
            timing=trace.timing if trace is not None else None,
        ),
    )


async def _wait_in_conversation(
    self: Heartbeat,
    target: Perception,
    seconds: int,
    trace: _RoundTrace | None,
    *,
    answered: bool = False,
) -> bool:
    if trace is not None and trace.is_timed_recheck:
        return False
    if target.route is None or not target.route.message_id:
        return self._navigation.wait_conversation(social_scope(target), seconds)
    if (chat := self._conversation.chat_plugins) is not None:
        return await chat.recheck("wait", target, seconds, answered=answered)
    return False
