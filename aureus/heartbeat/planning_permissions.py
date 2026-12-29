"""Resolve initial Planner tools while retaining live authorization checks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from aureus.heartbeat.chat_play import PlusOneTarget
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.planner_reply import reply_motives
from aureus.heartbeat.planner_tool_catalog import (
    PlannerTool,
    PlannerToolOptions,
    navigation_tools,
    planner_tools,
)
from aureus.heartbeat.qq_native_actions import QQNativeConversation
from aureus.timeline import VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_planning import ConversationPlanning


@dataclass(frozen=True, slots=True)
class PlanningPermissions:
    """Keep the initial choices and the checks used when a tool actually runs."""

    options: PlannerToolOptions
    tools: tuple[PlannerTool, ...]
    native: QQNativeConversation | None
    plus_one: PlusOneTarget | None
    source: Perception | None
    writable: bool
    is_recheck: bool
    planning_current: Callable[[], bool]
    still_authorized: Callable[[], bool]

    @property
    def history_enabled(self) -> bool:
        """Check whether the catalog exposes a platform history reader."""
        return self.options.platform_history or self.options.merged_forward

    def foreground_authorized(self) -> bool:
        """Require a platform grant only for a plan with history or chat tools."""
        if self.history_enabled or self.options.chat_operations:
            return self.still_authorized()
        return self.planning_current()


def _native_conversation(
    planning: ConversationPlanning,
    job: _ReplyJob,
    source_for_native: Perception | None,
    planning_current: Callable[[], bool],
    review_reason: str,
) -> QQNativeConversation | None:
    key = job.history_route
    native_allowed = job.qq_native_allowed
    if (
        planning._capabilities.qq_actions_enabled
        and job.qq_native is not None
        and native_allowed is not None
        and native_allowed()
        and key is not None
        and key.platform == "qq"
        and key.kind in ("group", "private")
        and source_for_native is not None
        and source_for_native.route is not None
        and planning.inbox_store is not None
        and not review_reason
        and not job.subagent_callback_text
    ):
        return QQNativeConversation(
            job.qq_native,
            planning.inbox_store,
            key,
            job.history_visibility,
            source_for_native.route,
            job.window_records,
            lambda: (
                planning_current()
                and planning._capabilities.qq_actions_enabled
                and native_allowed()
            ),
            job.qq_sender_name,
            repeat_images=planning._config.qq_emoji_selection_enabled,
        )
    return None


async def resolve_planning_permissions(
    planning: ConversationPlanning, job: _ReplyJob, review_reason: str
) -> PlanningPermissions:
    """Derive one tool catalog for this turn and keep the live checks for dispatch."""
    history, key = planning.platform_history, job.history_route
    chat, trace = planning.chat_plugins, job.round_trace
    is_recheck = trace is not None and trace.is_timed_recheck
    source = job.target_candidates[-1].perception if job.target_candidates else None
    destination = job.subagent_destination
    writable = len(job.target_candidates) == 1 and not is_recheck and not review_reason

    def planning_current() -> bool:
        return session_current() and (
            job.planner_run is None or not job.planner_run.restart_requested
        )

    def session_current() -> bool:
        return planning._session_settings is None or planning._session_settings.enabled(
            job.session_scope
        )

    def still_authorized() -> bool:
        return (
            history is not None and key is not None and history.permits(key) and planning_current()
        )

    can_read_history = (
        job.history_visibility
        in (
            VisibilityScope.USER_ONLY,
            VisibilityScope.GROUP,
            VisibilityScope.PUBLIC,
        )
        and still_authorized()
    )
    sender = (
        planning._people.find(source.channel, source.sender_id)
        if planning._people and source
        else None
    )
    known_sender = bool(
        writable
        and source
        and source.trust is TrustLevel.VERIFIED_CONTACT
        and sender
        and not sender.is_user
        and sender.id == job.person_id
        and not job.viewer_is_user
        and job.history_route
        and job.history_route.kind in ("private", "group")
        and job.history_route.temporary_group_id is None
    )
    options = planning.planner_tool_options(
        interests=job.with_interests,
        emoji=job.emoji_history is not None,
        inbox=job.inbox_attention,
        robot_marks=bool(
            planning._people
            and job.has_inbound_source
            and (not job.has_platform_source or planning.inbox_store is not None)
        ),
        special_contact=bool(
            known_sender
            and sender
            and planning._people
            and not planning._people.robots.is_robot(sender.id)
        ),
        stay_in_conversation=job.navigation_opened
        or any("inbox_message_id" in record.metadata for record in job.messages),
        quote_source=job.can_quote,
        platform_history=can_read_history,
        platform_cleanup=job.round_trace is not None and not review_reason,
        target_record_ids=tuple(job.reply_targets),
        has_messages=bool(job.messages),
    )
    if job.target_builder is not None:
        options = replace(
            options, recall=False, agenda=False, interests=False, special_contact=False
        )
    elif job.target_candidates:
        options = replace(options, default_reply_target=job.target_candidates[-1].handle)
    if options.subagent_async and (destination is None or job.target_builder is not None):
        options = replace(options, subagent=False, subagent_async=False)
    if chat and source and trace and still_authorized():
        if key is not None and not review_reason:
            trace.owner_nudge = await asyncio.to_thread(chat.nudge, key)
        operations = await asyncio.to_thread(chat.operations, source, writable=writable)
        if job.target_builder:
            operations = tuple(name for name in operations if name in ("meme", "assets"))
        # Both tool names must pass the same admission check on the actual original.
        if "meme" in operations and (
            planning._config.roleplay_mode
            or job.subagent_callback_text
            or source.route is None
            or ConversationKey.from_perception(source) != key
            or not await asyncio.to_thread(
                planning._context.source_available, job.target_candidates[-1]
            )
            or not still_authorized()
        ):
            operations = tuple(name for name in operations if name != "meme")
        options = replace(
            options,
            chat_operations=operations,
            query_meme="meme" in operations,
            chat_rechecks=bool(
                writable
                and chat.config.chat_rechecks_enabled
                and await asyncio.to_thread(chat.permitted, source)
            ),
        )
    native = _native_conversation(
        planning, job, source or destination, planning_current, review_reason
    )
    plus_one = await asyncio.to_thread(native.plus_one_target) if native is not None else None
    group_admin = (
        await native.is_group_admin()
        if native is not None and native.moderation() != "off"
        else False
    )
    platform = planning._capabilities.qzone
    options = replace(
        options,
        merged_forward=(
            job.history_visibility == VisibilityScope.PRIVATE
            and not planning._config.roleplay_mode
            and any(
                part.kind == "forward"
                for candidate in job.target_candidates
                for part in candidate.perception.components
            )
            and still_authorized()
        ),
        group_play=bool(key and key.kind == "group" and planning._config.qq_emoji_play_enabled),
        conversation_wait=job.navigation_call is not None and not is_recheck,
        viewport_enabled=job.navigation_call is not None,
        thought_ids=job.thought_ids,
        memos=job.memo_operation is not None,
        qq_conversation=(key.kind if native and key and key.kind in ("group", "private") else None),
        qq_plus_one=plus_one is not None,
        qq_group_admin=group_admin,
        qq_moderation=native.moderation() if group_admin and native else "off",
        qq_profile_like=bool(native and platform and platform.qq.profile_like_enabled),
    )
    tools = planner_tools(options, slimming=True, lobby_motives=reply_motives(job))
    if options.viewport_enabled:
        tools += navigation_tools((), lobby=False)
    return PlanningPermissions(
        options=options,
        tools=tools,
        native=native,
        plus_one=plus_one,
        source=source,
        writable=writable,
        is_recheck=is_recheck,
        planning_current=planning_current,
        still_authorized=still_authorized,
    )
