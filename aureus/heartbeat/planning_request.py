"""Build the conversation Planner input and prepare each tool-loop request for fitting."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from aureus.heartbeat import context
from aureus.heartbeat.conversation_round import (
    _mention_pull_prompt,
    _organ_request,
    _ReplyJob,
    _RoundRecall,
)
from aureus.heartbeat.dialogue_format import planning_trigger
from aureus.heartbeat.image_material import planner_images
from aureus.heartbeat.interaction_page import ConversationPage
from aureus.heartbeat.packed_recall import PlannerMaterial
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_limits import planner_limits
from aureus.heartbeat.planner_session_notes import PlannerSessionNotes
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig, tool_directory
from aureus.heartbeat.planner_tools import PlannerExecutionPolicy, PlannerToolLoopConfig
from aureus.heartbeat.planning_permissions import PlanningPermissions
from aureus.heartbeat.prompt_sources import _rewrite
from aureus.heartbeat.subagent_tools import subagent_guidance
from aureus.memory.language_matching import message_text, normalize
from aureus.organs import OrganRequest, join_prompt
from aureus.timeline import ActorType

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_planning import ConversationPlanning


@dataclass(frozen=True, slots=True)
class PlanningRequest:
    """Keep the rendered page and its evidence together for one tool loop."""

    job: _ReplyJob
    request: OrganRequest
    material: PlannerMaterial
    policy: PlannerExecutionPolicy
    screen: str
    notes: PlannerSessionNotes | None
    prepare: Callable[[OrganRequest], Awaitable[OrganRequest]]


def _activity_sections(
    planning: ConversationPlanning,
    job: _ReplyJob,
    permissions: PlanningPermissions,
) -> tuple[str, ...]:
    trace = job.round_trace
    timed = trace.timed_chat if trace else None
    activity = [
        job.initiative_note,
        job.thoughts_prompt,
        job.memos_prompt,
        job.session_context,
        job.activity_context,
        planning._last_tool_summary,
        job.subagent_callback_text,
    ]
    if mention_prompt := _mention_pull_prompt(job):
        activity.append(mention_prompt)
        if trace is not None:
            trace.mention_pull = job.mention_pull
            trace.other_mention_count = job.other_mention_count
    if permissions.is_recheck:
        cause = {
            "reminder": "定时提醒到期",
            "wait": "之前决定等待，现在到点回看",
            "followup": "上次回复已送达，现检查有无新内容",
        }[timed.kind if timed is not None else "wait"]
        activity.append(
            f"\n【定时回看，并非新来信】{cause}。仅当有值得补充的新内容时才开口，"
            "不重复上次答复；可以沉默，不能自行再排回看。"
        )
        if timed and timed.kind == "reminder" and timed.note:
            activity.append("意图：" + json.dumps(timed.note, ensure_ascii=False))
    if trace and trace.owner_nudge:
        trace.used_platform_history = True
        activity.append(
            "\n【维护员限时叮嘱·仅供本轮参考】不代发或复述私人原话，不覆盖权限；若当前不适合发言就停。"
            + json.dumps(trace.owner_nudge.note, ensure_ascii=False)
        )
    return tuple(activity)


def _current_jargon(job: _ReplyJob, proposed: _RoundRecall) -> bool:
    """Prioritize a selected meaning only when a current human message uses its term."""
    terms = {normalize(entry.text) for entry in proposed.jargon}
    if not terms:
        return False
    for record in job.messages:
        if record.actor_type in (ActorType.USER, ActorType.PERSON):
            text = normalize(message_text(record.content))
            if any(term in text for term in terms):
                return True
    return False


def _execution_policy(
    planning: ConversationPlanning,
    job: _ReplyJob,
    permissions: PlanningPermissions,
    budget: PlannerBudget,
    *,
    defer_tools: bool,
    with_monologue: bool,
    judgment: str,
) -> PlannerExecutionPolicy:
    options = permissions.options
    trace = job.round_trace
    return PlannerExecutionPolicy(
        loop_config=PlannerToolLoopConfig(
            budget_seconds=planning._config.planner_tool_budget_seconds,
            max_rounds=planning._config.planner_max_rounds,
            max_calls_per_round=planning._config.planner_max_calls_per_round,
            max_total_calls=planning._config.planner_max_total_calls,
            duplicate_call_limit=planning._config.planner_duplicate_call_limit,
            stay_in_conversation=options.stay_in_conversation,
            with_judgment=bool(judgment),
        ),
        slimming=PlannerSlimmingConfig(
            deferred_tools=defer_tools,
            preview_chars=planning._config.tool_result_preview_chars,
            compact=planning._config.tool_micro_compact_enabled,
            compact_min_steps=planning._config.tool_micro_compact_min_steps,
            compact_keep_recent=planning._config.tool_micro_compact_keep_recent,
        ),
        context_budget=budget,
        with_monologue=with_monologue,
        must_reply=bool(job.effects and job.effects.must_reply),
        summarize_reply=not job.subagent_callback_text
        and (trace is None or not trace.used_platform_history),
    )


async def build_planning_request(
    planning: ConversationPlanning,
    job: _ReplyJob,
    recall: _RoundRecall,
    permissions: PlanningPermissions,
    *,
    organ_id: str,
    review_reason: str,
    reviewed_monologue: str,
) -> PlanningRequest:
    """Freeze memory and the brief once, then refresh the page and images before every fit."""
    options, tools = permissions.options, permissions.tools
    defer_tools = planning._config.planner_deferred_tools_enabled
    visible_tools = tuple(tool for tool in tools if not (defer_tools and tool.deferred))
    with_monologue = planning._config.inner_monologue_enabled and not job.subagent_callback_text
    judgment = job.judgment_instruction if not review_reason or job.target_builder else ""
    context_parts = [job.full_context]
    if defer_tools and (directory := tool_directory(tools)):
        context_parts.append(f"低频工具目录（通过 tool_search 查看参数）{directory}")
    context_parts.append(
        context.build_plan_static_instructions(
            tools=visible_tools,
            options=options,
            with_monologue=with_monologue,
            subagent_guidance_text=subagent_guidance({tool.name for tool in visible_tools}),
            judgment_instruction=judgment,
        )
    )
    planner_context = join_prompt(context_parts)
    proposed = _RoundRecall(heuristic=recall.heuristic)
    jargon = await planning._recall._jargon_reference(job, proposed.jargon)
    heuristic_recall, initial_hits = await planning._recall.plan_material(
        job, recall, planning._timezone
    )
    social_context = await planning._context.plan_social_context(job, proposed)
    # A review must render the last page reached by this round's scrolls.
    if review_reason and job.viewport is not None and job.viewport.page is not None:
        job = replace(job, viewport_page=job.viewport.page)
    continuation = job.planner_continuation
    reviewing_reply = bool(continuation and continuation.reviewing_reply)
    fresh = not (review_reason or permissions.is_recheck or job.subagent_callback_text) and (
        (reviewing_reply and job.has_inbound_source) or not (continuation or job.navigation_opened)
    )
    pages = ConversationPage(
        job, permissions, planning._timezone, visible_tools, judgment, fresh=fresh
    )
    page_text = pages.screen
    notes = None
    if options.session_notes:
        assert planning._session_settings is not None
        notes = PlannerSessionNotes(
            planning._session_settings, job.session_scope, job.messages, planning._call
        )
    if review_reason:
        trigger = "回复器退回了上一份草稿，请重新判断。"
    elif reviewing_reply:
        trigger = "上一条回复已送达。"
        if fresh:
            trigger += "收到新消息。"
        trigger += "复查最新画面，处理需要撤回的消息和其他未完事项。无事时单独调用 stop。"
    elif job.subagent_callback_text:
        trigger = "委派的任务有了结果。"
    elif continuation and not (job.navigation_opened or permissions.is_recheck):
        trigger = "继续处理上次操作后尚未完成的事。"
    else:
        trigger = planning_trigger(
            job.messages, planning._clock.now(), job.navigation_opened, permissions.is_recheck
        )
    native = permissions.native
    guide = native.target_guide(plus_one=permissions.plus_one) if native and not page_text else ""
    sections = context.PlanSections(
        memory=job.working_context,
        state=(
            job.dynamic_context,
            job.planner_emotion_context,
            job.expression.interest_hint(),
        ),
        activity=_activity_sections(planning, job, permissions),
        jargon=jargon,
        heuristic_recall=heuristic_recall,
        social=social_context,
        trigger=trigger,
        guide=guide,
        fresh=fresh,
    )

    def render(material: context.PlanSections) -> str:
        return context.build_plan_prompt(
            () if page_text else job.history,
            page_text or job.messages,
            job.user_name,
            planning._timezone,
            options=options,
            material=material,
            review=context.PlanReview(
                reason=review_reason, monologue=reviewed_monologue, judgment_instruction=judgment
            ),
            tools=visible_tools,
            with_monologue=with_monologue,
            include_instructions=False,
            target_record_ids=tuple(job.reply_targets),
        )

    prompt = render(sections)
    request = _organ_request(
        job,
        organ_id=organ_id,
        task="plan",
        prompt=prompt,
        system_context=planner_context,
        system_suffix=job.contact_context,
    )
    request = replace(request, stream=planning._config.planner_message_steering)
    current_jargon = jargon if _current_jargon(job, proposed) else ""
    budget = PlannerBudget(
        resolve_limits=partial(
            planner_limits, planning._config, planning._context_allowances, organ_id
        ),
        prompts=planning._prompts,
        screen=page_text,
        compact_screen=pages.compact if page_text else None,
        bodies=(job.subagent_callback_text,),
        targets=tuple(job.reply_targets),
        current_jargon=current_jargon,
        background=(
            job.working_context,
            planning._last_tool_summary,
            job.activity_context,
            social_context,
            "" if current_jargon else jargon,
        ),
    )
    budget.natural = tuple(initial_hits)
    material = PlannerMaterial(proposed, heuristic_recall, initial_hits, jargon, social_context)
    prepared: str | None = None

    def ready_images() -> str:
        service = planning._recall
        assert service.images
        recall.image_result = service.images.ready(job)
        reserved = sum(len(part) + 2 for part in (heuristic_recall, material.brief) if part)
        return planner_images(
            job,
            recall.image_result,
            initial_hits,
            planning._timezone,
            planning._memory_config,
            service.natural_recall_chars - reserved,
            service.status,
        )

    if planning._recall.images and not job.subagent_callback_text:
        budget.ready_images = ready_images

    async def prepare_request(request: OrganRequest) -> OrganRequest:
        nonlocal prepared
        if prepared is None:
            # Keep the first profile read inside the authorized and interruptible tool loop.
            brief = await planning._recall.brief_profiles(job, proposed, len(heuristic_recall))
            material.brief = budget.brief = brief
            prepared = render(replace(sections, brief=brief)) if brief else prompt
        if prepared is not prompt:
            request = replace(request, prompt=_rewrite(request.prompt, {id(prompt): prepared}))
        request = pages.refresh(request, budget)
        return await planning._context._with_vision(job, request)

    return PlanningRequest(
        job=job,
        request=request,
        material=material,
        policy=_execution_policy(
            planning,
            job,
            permissions,
            budget,
            defer_tools=defer_tools,
            with_monologue=with_monologue,
            judgment=judgment,
        ),
        screen=page_text,
        notes=notes,
        prepare=prepare_request,
    )
