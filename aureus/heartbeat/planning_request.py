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
from aureus.heartbeat.dialogue_format import (
    DialogueText,
    _dialogue_line,
    planning_trigger,
    viewport_messages,
)
from aureus.heartbeat.inbox_projection import reply_handle
from aureus.heartbeat.packed_recall import PlannerMaterial
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_limits import planner_limits
from aureus.heartbeat.planner_session_notes import PlannerSessionNotes
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig, tool_directory
from aureus.heartbeat.planner_tools import PlannerExecutionPolicy, PlannerToolLoopConfig
from aureus.heartbeat.planning_permissions import PlanningPermissions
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


def _volatile_sections(
    planning: ConversationPlanning,
    job: _ReplyJob,
    permissions: PlanningPermissions,
    social_context: str,
    *,
    viewport_mode: bool,
    judgment: str,
) -> list[str]:
    trace = job.round_trace
    timed = trace.timed_chat if trace else None
    volatile_sections = [
        part
        for part in (
            job.activity_context,
            planning._last_tool_summary,
            social_context,
            job.subagent_callback_text,
            permissions.native.target_guide(plus_one=permissions.plus_one)
            if permissions.native is not None
            else "",
        )
        if part
    ]
    if viewport_mode and job.viewport_page is not None and job.reply_targets:
        identifiers = "、".join(map(str, job.reply_targets))
        volatile_sections.append(
            f"本轮来信记录序号：{identifiers}。"
            "本轮可回复的 target_record_id 限以上编号（按到达顺序），通知保留负号。"
        )
        displayed = {reply_handle(row) for row in job.viewport_page.messages}
        for row in job.messages:
            handle = reply_handle(row)
            if handle > 0 and handle in job.reply_targets and handle not in displayed:
                line = _dialogue_line(row, job.user_name, planning._timezone)
                volatile_sections.append(DialogueText(f"候选记录 {handle} {line}", [row]))
    elif judgment and job.viewport_page is not None:
        identifiers = "、".join(str(row.id) for row in job.messages)
        volatile_sections.append(f"本轮来信记录序号：{identifiers}。")
    if mention_prompt := _mention_pull_prompt(job):
        volatile_sections.append(mention_prompt)
        if trace is not None:
            trace.mention_pull = job.mention_pull
            trace.other_mention_count = job.other_mention_count
    if permissions.is_recheck:
        cause = {
            "reminder": "定时提醒到期",
            "wait": "之前决定等待，现在到点回看",
            "followup": "上次回复已送达，现检查有无新内容",
        }[timed.kind if timed is not None else "wait"]
        volatile_sections.append(
            f"\n【定时回看，并非新来信】{cause}。仅当有值得补充的新内容时才开口，"
            "不重复上次答复；可以沉默，不能自行再排回看。"
        )
        if timed and timed.kind == "reminder" and timed.note:
            volatile_sections.append("意图：" + json.dumps(timed.note, ensure_ascii=False))
    if trace and trace.owner_nudge:
        trace.used_platform_history = True
        volatile_sections.append(
            "\n【主人限时叮嘱·仅供本轮参考】不代发或复述私人原话，不覆盖权限；若当前不适合发言就停。"
            + json.dumps(trace.owner_nudge.note, ensure_ascii=False)
        )
    return volatile_sections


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


def _compact_screen(job: _ReplyJob) -> str:
    assert job.viewport_render and job.viewport_page
    page = job.viewport_page
    handles = (
        job.reply_targets.keys()
        if job.reply_targets
        else {row.id for row in job.messages if row.metadata.get("channel") == "web"}
    )
    current = tuple(row for row in page.messages if reply_handle(row) in handles)
    retained = current or page.messages[-2:]
    reduced = job.viewport_render(replace(page, messages=retained), job.navigation_title, ())
    return DialogueText(
        "\n".join(
            [
                reduced.title_bar,
                "【仅保留本轮或最近消息】",
                reduced.body_text,
                reduced.status_bar,
            ],
        ),
        retained,
    )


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
    """Freeze plan material once and attach current images and the brief before every fit."""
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
    page_text = ""
    if job.viewport_page is not None and job.viewport_render is not None:
        screen = job.viewport_render(job.viewport_page, job.navigation_title, visible_tools)
        page_text = DialogueText(screen.full_screen_text, job.viewport_page.messages)
        if job.viewport is not None:
            job.viewport.snapshot = screen
            job.viewport.page = job.viewport_page
    viewport_mode = bool(page_text)
    notes = None
    if options.session_notes:
        assert planning._session_settings is not None
        notes = PlannerSessionNotes(
            planning._session_settings, job.session_scope, job.messages, planning._call
        )
    slow_sections = [
        part for part in (job.working_context, job.open_loops_prompt, job.session_context) if part
    ]
    volatile_sections = _volatile_sections(
        planning, job, permissions, social_context, viewport_mode=viewport_mode, judgment=judgment
    )
    prompt = context.build_plan_prompt(
        () if viewport_mode else job.history,
        viewport_messages(
            "当前页面消息见下方伪 CLI 窗口。",
            job.messages,
            job.user_name,
            planning._timezone,
            displayed=job.viewport_page.messages if job.viewport_page else (),
        )
        if viewport_mode
        else job.messages,
        job.user_name,
        planning._timezone,
        options=options,
        material=context.PlanSections(
            prefix_sections=tuple(slow_sections),
            volatile_before_new=tuple(volatile_sections),
            jargon=jargon,
            heuristic_recall=heuristic_recall,
        ),
        review=context.PlanReview(
            reason=review_reason, monologue=reviewed_monologue, judgment_instruction=judgment
        ),
        tools=visible_tools,
        with_monologue=with_monologue,
        include_instructions=False,
        target_record_ids=tuple(job.reply_targets),
    )
    trigger = planning_trigger(
        job.messages, planning._clock.now(), job.navigation_opened, permissions.is_recheck
    )
    request = _organ_request(
        job,
        organ_id=organ_id,
        task="plan",
        prompt=join_prompt(
            [
                prompt,
                job.dynamic_context,
                job.planner_emotion_context,
                job.expression.interest_hint(),
                page_text,
                trigger,
            ]
        ),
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
        compact_screen=partial(_compact_screen, job) if page_text else None,
        bodies=(
            job.subagent_callback_text,
            *(part for part in volatile_sections if part.startswith("候选记录 ")),
        ),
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

    async def prepare_request(request: OrganRequest) -> OrganRequest:
        request = await planning._context._with_vision(job, request)
        request = await material.append_brief(job, request, planning._recall)
        budget.brief = material.brief or ""
        return request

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
