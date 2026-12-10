"""有界工具规划与规划能力目录。"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import date
from functools import partial

from aureus.common import MemoryConfig
from aureus.heartbeat.chat_plugins import ChatPluginTools, ChatRequest
from aureus.heartbeat.context import build_plan_prompt
from aureus.heartbeat.conversation_context import ConversationContext
from aureus.heartbeat.conversation_deps import (
    ConversationCapabilities,
    ConversationChannelDeps,
    ConversationCoreDeps,
    ConversationSocialDeps,
)
from aureus.heartbeat.conversation_feedback import ConversationFeedback
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_round import (
    _mention_pull_prompt,
    _organ_request,
    _person_id_of,
    _Recall,
    _Recalled,
    _ReplyJob,
    _RoundRecall,
    _SummaryRecallChangedError,
    _time_phase,
)
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.heartbeat.heuristic_recall import (
    HeuristicRecallPayload,
    format_heuristic_recall,
)
from aureus.heartbeat.history_retention import CleanupPreview
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.open_loop_runtime import OpenLoopOperation
from aureus.heartbeat.people_context import format_candidate_social_context
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_navigation import NavigationRequest, ScrollPage
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig, estimate_tokens, tool_directory
from aureus.heartbeat.planner_tool_catalog import PlannerTool, navigation_tools
from aureus.heartbeat.planner_tools import (
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    SubagentManagement,
    SubagentRequest,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_history import HistoryQuery
from aureus.heartbeat.qq_native_actions import QQNativeConversation
from aureus.heartbeat.recall import (
    MAX_RECALL_CHARS,
    format_recall_hits,
)
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.heartbeat.session_notes import NoteChange, NoteRejectedError
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent import SubagentConfig, SubagentRunner
from aureus.heartbeat.subagent_manager import SubagentManager
from aureus.heartbeat.subagent_tools import subagent_guidance
from aureus.memory import MemoryHit
from aureus.organs import (
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolDefinition,
    join_prompt,
)
from aureus.safety import CallRejectedError
from aureus.timeline import (
    ActorType,
    VisibilityScope,
)

logger = logging.getLogger(__name__)


_TASK_SUMMARY_CHARS = 120


class ConversationPlanning:
    """有界工具规划与规划能力目录。"""

    def __init__(
        self,
        *,
        channels: ConversationChannelDeps,
        social: ConversationSocialDeps,
        core: ConversationCoreDeps,
        memory_config: MemoryConfig,
        chat_plugins: ChatPluginTools | None,
        emoji_selector: EmojiSelector | None,
        context: ConversationContext,
        feedback: ConversationFeedback,
        recall: ConversationRecall,
        capabilities: ConversationCapabilities,
        subagent_manager: SubagentManager | None = None,
    ) -> None:
        self._affinity = social.affinity
        self._agenda = social.agenda
        self._call = core.call
        self._clock = core.clock
        self._config = core.config
        self._subagent_manager = subagent_manager
        self._subagent = SubagentRunner[_Recall](
            SubagentConfig.from_planner(core.config), core.clock, core.call, core.subagent_web
        )
        self._memory_config = memory_config
        self._people = social.people
        self._session_settings = social.session_settings
        self._social_ledger = social.social_ledger
        self._timezone = core.timezone
        self.chat_plugins = chat_plugins
        self.emoji_selector = emoji_selector
        self.history_retention = channels.history_retention
        self.inbox_store = channels.inbox_store
        self.platform_history = channels.platform_history
        self._context = context
        self._feedback = feedback
        self._recall = recall
        self._capabilities = capabilities
        self._last_tool_summary = ""

    def planner_tool_options(
        self,
        *,
        interests: bool,
        emoji: bool,
        inbox: bool,
        special_contact: bool,
        robot_marks: bool = False,
        stay_in_conversation: bool,
        quote_source: bool,
        platform_history: bool = False,
        platform_cleanup: bool = False,
        target_record_ids: tuple[int, ...] = (),
    ) -> PlannerToolOptions:
        """把会话范围和已装配的能力合成对话规划的工具选项。"""
        return PlannerToolOptions(
            subagent=self._config.planner_subagent_enabled,
            subagent_async=(
                self._config.planner_subagent_enabled and self._subagent_manager is not None
            ),
            agenda=self._agenda is not None,
            interests=interests,
            recall=self._recall._can_recall(),
            expressions=self._recall._can_recall_language(),
            emoji=emoji and self.emoji_selector is not None,
            inbox=inbox,
            special_contact=special_contact,
            robot_marks=robot_marks,
            stay_in_conversation=stay_in_conversation,
            quote_source=quote_source,
            target_record_ids=target_record_ids,
            platform_history=(
                platform_history
                and self.platform_history is not None
                and self.platform_history.allows is not None
                and not self._config.roleplay_mode
            ),
            platform_cleanup=(
                platform_cleanup
                and platform_history
                and self.history_retention is not None
                and self.history_retention.available()
                and not self._config.roleplay_mode
                and self.platform_history is not None
                and self.platform_history.allows is not None
            ),
        )

    def subagent_tools(self, tools: tuple[PlannerTool, ...]) -> tuple[PlannerTool, ...]:
        """提供子代理的实际工具定义给控制台。"""
        return self._subagent.describe_tools(tools)

    def _lobby_tools(self, platforms: tuple[str, ...]):
        qzone = self._capabilities.qzone
        options = PlannerToolOptions(
            subagent=self._config.planner_subagent_enabled,
            chat_rechecks=True,
            lobby_exploration=(
                not self._config.roleplay_mode
                and self._capabilities.exploration_available()
            ),
            lobby_qzone=qzone is not None and qzone.config.browse_enabled,
        )
        tools = tuple(
            tool
            for tool in planner_tools(options, slimming=True)
            if tool.name in {
                "stop", "wait", "subagent", "start_exploration", "visit_qzone"
            }
        )
        return tools + navigation_tools(platforms, lobby=True)

    def lobby_tool_definitions(self, platforms: tuple[str, ...]) -> tuple[ToolDefinition, ...]:
        """共享运行时大厅的工具声明。"""
        return tuple(tool.definition(with_monologue=False) for tool in self._lobby_tools(platforms))

    def current_tools(
        self, job: _ReplyJob, *, lobby: bool, extra_navigation: bool = False
    ) -> tuple[PlannerTool, ...]:
        """按当前模式构造要显示给模型的工具目录。"""
        options = self.planner_tool_options(
            interests=False,
            emoji=False,
            inbox=False,
            special_contact=False,
            stay_in_conversation=False,
            quote_source=False,
        )
        options = replace(options, viewport_enabled=job.viewport_page is not None)
        tools = list(planner_tools(options, slimming=True))
        if extra_navigation:
            tools.extend(navigation_tools((), lobby=False))
        return tuple(tools)

    async def plan_lobby(
        self,
        prompt: str,
        platforms: tuple[str, ...],
        strategy: ReplyStrategy,
        navigation: Callable[[NavigationRequest], Awaitable[str | Plan]],
        allowed: Callable[[], bool],
        *,
        system_context: str,
        open_loop_operation: Callable[[OpenLoopOperation], Awaitable[str]],
        open_loops_enabled: bool = False,
        record_context: Callable[[OrganRequest], None] | None = None,
        continuation: PlannerContinuation | None = None,
        screen: str = "",
    ) -> Plan | None:
        """在不带会话身份的大厅内运行规划工具。"""
        tools = self._lobby_tools(platforms)
        request = OrganRequest(
            self._config.plan_organ,
            prompt,
            context={"task": "lobby"},
            model_preference=strategy.model_preference,
            system_context=join_prompt([
                system_context,
                "你正在聊天软件大厅。查看目录并决定进入会话、等待或休息。",
            ]),
        )

        async def no_memory(_words: tuple[str, ...], _limit: int | None) -> None:
            return None

        async def record_activity(_kind: str, name: str) -> None:
            memory = self._context._focus_memory
            if memory is not None and self._config.focus_working_memory_enabled:
                await memory.record_activity(
                    "tool", name, scope_label="大厅", now=self._clock.now()
                )

        async def delegate(task: SubagentRequest):
            return await self._subagent.run(
                task,
                request,
                (),
                dispatch_planner_tools,
                allowed,
                open_loop_operation=open_loop_operation if open_loops_enabled else None,
            )

        async def call_lobby(current: OrganRequest) -> OrganResponse:
            if record_context is not None:
                record_context(current)
            return await self._call(current)

        try:
            async with asyncio.timeout(self._config.thought_deadline_seconds or None):
                plan, _ = await dispatch_planner_tools(
                    request,
                    tools,
                    call_lobby,
                    no_memory,
                    still_authorized=allowed,
                    with_monologue=False,
                    subagent_dispatch=SubagentDispatch(
                        navigate=navigation,
                        continuation=continuation or PlannerContinuation(), screen=screen,
                        run=delegate if self._config.planner_subagent_enabled else None,
                        record_activity=record_activity,
                    ),
                    loop_config=PlannerToolLoopConfig(
                        budget_seconds=self._config.planner_tool_budget_seconds,
                        max_rounds=self._config.planner_max_rounds,
                        max_calls_per_round=self._config.planner_max_calls_per_round,
                        max_total_calls=self._config.planner_max_total_calls,
                    ),
                )
        except (TimeoutError, OrganCallError, CallRejectedError) as error:
            logger.warning("大厅规划未完成：%s", type(error).__name__)
            return None
        return plan

    async def _plan(
        self,
        job: _ReplyJob,
        recall: _RoundRecall,
        *,
        review_reason: str = "",
        reviewed_monologue: str = "",
    ) -> tuple[Plan | None, _Recalled | None]:
        """调用有界的工具规划；失败不发言，网关的拒绝照常抛出。"""
        organ_id = self._config.plan_organ
        history, key = self.platform_history, job.history_route
        chat, trace = self.chat_plugins, job.round_trace
        timed = trace.timed_chat if trace else None
        is_recheck = trace is not None and trace.is_timed_recheck
        source = job.target_candidates[-1].perception if job.target_candidates else None
        destination = job.subagent_destination
        writable = len(job.target_candidates) == 1 and not is_recheck and not review_reason

        def planning_current() -> bool:
            return session_current() and (
                job.planner_run is None or not job.planner_run.restart_requested
            )

        def session_current() -> bool:
            return self._session_settings is None or self._session_settings.enabled(
                job.session_scope
            )

        def still_authorized() -> bool:
            return (
                history is not None
                and key is not None
                and history.permits(key)
                and planning_current()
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
            self._people.find(source.channel, source.sender_id) if self._people and source else None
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
        options = self.planner_tool_options(
            interests=job.with_interests,
            emoji=job.emoji_history is not None,
            inbox=job.inbox_attention,
            robot_marks=bool(
                self._people
                and job.has_inbound_source
                and (not job.has_platform_source or self.inbox_store is not None)
            ),
            special_contact=bool(
                known_sender and sender and self._people and not self._people.is_robot(sender.id)
            ),
            stay_in_conversation=job.navigation_opened
            or any("inbox_message_id" in record.metadata for record in job.messages),
            quote_source=job.can_quote,
            platform_history=can_read_history,
            platform_cleanup=job.round_trace is not None and not review_reason,
            target_record_ids=tuple(heard.record.id for heard in job.target_candidates),
        )
        if job.target_builder is not None:
            options = replace(
                options, recall=False, agenda=False, interests=False, special_contact=False
            )
        elif job.target_candidates:
            options = replace(options, default_reply_target=job.target_candidates[-1].record.id)
        if options.subagent_async and (destination is None or job.target_builder is not None):
            options = replace(options, subagent=False, subagent_async=False)
        if chat and source and trace and still_authorized():
            if key is not None and not review_reason:
                trace.owner_nudge = chat.nudge(key)
            operations = chat.operations(source, writable=bool(writable))
            if job.target_builder:
                operations = tuple(name for name in operations if name in ("meme", "assets"))
            options = replace(
                options,
                chat_operations=operations,
                chat_rechecks=bool(
                    writable and chat.config.chat_rechecks_enabled and chat.permitted(source)
                ),
            )
        native = None
        native_allowed = job.qq_native_allowed
        source_for_native = source or destination
        if (
            self._capabilities.qq_actions_enabled
            and job.qq_native is not None
            and native_allowed is not None
            and native_allowed()
            and key is not None
            and key.platform == "qq"
            and key.kind in ("group", "private")
            and source_for_native is not None
            and source_for_native.route is not None
            and self.inbox_store is not None
            and not review_reason
            and not job.subagent_callback_text
        ):
            native = QQNativeConversation(
                job.qq_native,
                self.inbox_store,
                key,
                job.history_visibility,
                source_for_native.route,
                (*job.history, *job.messages),
                lambda: (
                    planning_current()
                    and self._capabilities.qq_actions_enabled
                    and native_allowed()
                ),
                job.qq_sender_name,
            )
        platform = self._capabilities.qzone
        options = replace(
            options,
            group_play=bool(key and key.kind == "group" and self._config.qq_emoji_play_enabled),
            conversation_wait=job.navigation_call is not None and not is_recheck,
            open_loop_id=job.open_loop_id,
            qq_conversation=(
                key.kind if native and key and key.kind in ("group", "private") else None
            ),
            qq_profile_like=bool(native and platform and platform.qq.profile_like_enabled),
            session_notes=bool(
                self._session_settings is not None
                and self._config.session_notes_enabled
                and job.messages
            ),
        )
        tools = planner_tools(options, slimming=True)
        defer_tools = self._config.planner_deferred_tools_enabled
        if options.viewport_enabled or job.navigation_call is not None:
            tools += navigation_tools((), lobby=False)
        visible_tools = tuple(tool for tool in tools if not (defer_tools and tool.deferred))
        context_parts = [job.full_context]
        if defer_tools and (directory := tool_directory(tools)):
            context_parts.append(f"低频工具目录（通过 tool_search 查看参数）{directory}")
        planner_context = join_prompt(context_parts)
        with_monologue = self._config.inner_monologue_enabled and not job.subagent_callback_text
        schema_tokens = sum(
            estimate_tokens(
                json.dumps(
                    tool.definition(with_monologue=with_monologue).parameters, ensure_ascii=False
                )
            )
            for tool in visible_tools
        )
        jargon = await self._recall._jargon_reference(job)
        heuristic_recall = ""
        pending_hits: Sequence[MemoryHit] = ()
        if (heuristic := recall.heuristic) is not None:
            try:
                facts = await self._recall._verified_memory(job, heuristic.facts)
            except Exception as error:
                logger.warning("启发式事实复核失败，原因类型：%s", type(error).__name__)
                facts = ()
            heuristic_recall, memories, shown_facts = format_heuristic_recall(
                heuristic.words,
                HeuristicRecallPayload(heuristic.memories, (), tuple(facts)),
                self._timezone,
                min(MAX_RECALL_CHARS, self._memory_config.max_recall_chars)
                - len(jargon)
                - len(job.working_context),
            )
            pending_hits = (*memories, *shown_facts)
            recall.automatic = (heuristic.words, memories) if memories else None
        social_context = job.social_context
        if self._social_ledger is not None and job.target_builder is not None and key is not None:
            candidates = [
                (person_id, heard.record.id, heard.record.timestamp)
                for heard in job.target_candidates
                if heard.perception.route is not None
                and ConversationKey.from_perception(heard.perception) == key
                and (person_id := _person_id_of(heard.record)) is not None
            ]
            social_context = await asyncio.to_thread(
                format_candidate_social_context,
                self._social_ledger,
                candidates,
                key.language_scope_key(),
                self._affinity,
                self._clock.now(),
            )
        page_text = ""
        if job.viewport_page is not None and job.viewport_render is not None:
            screen = job.viewport_render(job.viewport_page, job.navigation_title, visible_tools)
            page_text = screen.full_screen_text
            if job.viewport is not None:
                job.viewport.snapshot = screen
                job.viewport.page = job.viewport_page
        viewport_mode = bool(page_text)
        prompt = build_plan_prompt(
            () if viewport_mode else job.history,
            "当前页面消息见下方伪 CLI 窗口。" if viewport_mode else job.messages,
            job.user_name,
            self._timezone,
            with_agenda=options.agenda,
            with_interests=options.interests,
            with_recall=options.recall,
            jargon=jargon,
            with_expressions=options.expressions,
            heuristic_recall=heuristic_recall,
            review_reason=review_reason,
            reviewed_monologue=reviewed_monologue,
            tools=visible_tools,
            with_monologue=with_monologue,
            context_max_tokens=self._config.planner_context_max_tokens,
            fixed_context_tokens=estimate_tokens(planner_context + social_context) + schema_tokens,
            target_record_ids=tuple(heard.record.id for heard in job.target_candidates),
            with_session_notes=options.session_notes,
        )
        additions = [
            job.working_context,
            job.open_loops_prompt,
            self._last_tool_summary,
            subagent_guidance({tool.name for tool in visible_tools}),
            social_context,
            job.session_context,
            job.subagent_callback_text,
            native.target_guide() if native is not None else "",
        ]
        if not job.navigation_title and (mention_prompt := _mention_pull_prompt(job)):
            additions.append(mention_prompt)
            if trace is not None:
                trace.mention_pull = job.mention_pull
                trace.other_mention_count = job.other_mention_count
        if is_recheck:
            cause = {
                "reminder": "定时提醒到期",
                "wait": "之前决定等待，现在到点回看",
                "followup": "上次回复已送达，现检查有无新内容",
            }[timed.kind if timed is not None else "wait"]
            additions.append(
                f"\n【定时回看，并非新来信】{cause}。仅当有值得补充的新内容时才开口，"
                "不重复上次答复；可以沉默，不能自行再排回看。"
            )
            if timed and timed.note:
                additions.append("意图：" + json.dumps(timed.note, ensure_ascii=False))
        if trace and trace.owner_nudge:
            trace.used_platform_history = True
            additions.append(
                "\n【主人限时叮嘱·仅供本轮参考】不代发或复述私人原话，不覆盖权限；若当前不适合发言就停。"
                + json.dumps(trace.owner_nudge.note, ensure_ascii=False)
            )
        trigger = (
            "你刚打开了这个聊天窗口。" if job.navigation_opened and not is_recheck
            else "【本轮触发原因】定时回看。" if is_recheck
            else "【本轮触发原因】收到新消息。"
        )
        original_times = [
            record.timestamp
            for record in job.messages
            if record.metadata.get("source_kind") == "inbox"
        ]
        if not is_recheck and not job.navigation_opened and original_times:
            age = (self._clock.now() - max(original_times)).total_seconds()
            if age >= 120:
                trigger = f"【本轮触发原因】距今约 {int(age // 60)} 分钟前的未读消息。"
        if (
            job.navigation_opened and job.messages
            and job.messages[-1].event_type == "conversation_opened"
        ):
            trigger += job.messages[-1].content
        request = _organ_request(
            job,
            organ_id=organ_id,
            task="plan",
            prompt=join_prompt([
                *additions, prompt, job.dynamic_context, job.planner_emotion_context,
                job.expression.flow.prompt_text(), page_text, trigger,
            ]),
            system_context=planner_context,
        )
        request = replace(request, stream=self._config.planner_message_steering)
        run = job.planner_run if not review_reason else None
        if run is not None:
            run.is_planning = True

        async def retrieve_memory(
            words: tuple[str, ...], limit: int | None
        ) -> tuple[str, _Recall] | None:
            with _time_phase(job, "memory_recall_ms"):
                hits = await self._recall._retrieve(
                    job,
                    words,
                    self._memory_config.query_default_limit if limit is None else limit,
                    all_people=True,
                )
                if hits is None:
                    return None
                content, current_hits = format_recall_hits(
                    words,
                    await self._recall._verified_memory(job, hits),
                    self._timezone,
                )
                return content, (words, current_hits)

        async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, _Recall] | None:
            nonlocal pending_hits
            found = await retrieve_memory(words, limit)
            if found is not None:
                pending_hits = (*pending_hits, *found[1][1])
            return found

        async def call_planner(request: OrganRequest) -> OrganResponse:
            nonlocal pending_hits
            recall.seen.extend(hit for hit in pending_hits if hit.requires_summary_recheck)
            pending_hits = ()
            await self._recall._require_current_recall(job, recall)
            key = job.recall_key
            if heuristic and heuristic.profiles and key and self._recall._can_recall_profiles():
                window = job.window_people
                allowed = tuple(
                    item for item in heuristic.profiles
                    if window is None or item.person_id in window
                )
                profiles = await asyncio.to_thread(
                    self._recall._current_profile_summaries, key, allowed
                )
                if profiles and self._recall._route_allowed_for_recall(key):
                    block, _, _ = format_heuristic_recall(
                        heuristic.words, HeuristicRecallPayload(profiles=profiles), self._timezone,
                        min(MAX_RECALL_CHARS, self._memory_config.max_recall_chars)
                        - len(jargon) - len(job.working_context) - len(heuristic_recall),
                    )
                    if block:
                        request = replace(request, prompt=join_prompt([request.prompt, block]))
            if job.viewport_record_context is not None:
                job.viewport_record_context(request)
            response = await self._call(await self._context._with_vision(job, request))
            await self._recall._require_current_recall(job, recall)
            return response

        visibility = job.history_visibility

        async def read_scoped_history(query: HistoryQuery) -> str:
            assert history is not None and key is not None
            return await asyncio.to_thread(history.read, key, visibility, query)

        async def chat_lookup(query: ChatRequest) -> str:
            assert chat and source
            return await chat.run(source, query, writable=bool(writable))

        pending: CleanupPreview | None = None
        trace = job.round_trace

        def mark_history_used() -> None:
            if trace is not None:
                trace.used_platform_history = True

        async def preview_cleanup(cutoff: date) -> str:
            nonlocal pending
            assert self.history_retention is not None and key is not None
            pending = await asyncio.to_thread(
                self.history_retention.preview,
                key,
                job.history_visibility,
                cutoff,
            )
            if pending is None:
                return '{"status":"invalid_cutoff","detail":"截止日期不能晚于当地今天。"}'
            return json.dumps(pending.summary(), ensure_ascii=False)

        actions = trace.actions if trace is not None else []
        first_action = len(actions)

        note_scope = job.session_scope
        note_evidence = {
            f"m{record.id}": record.content
            for record in job.messages
            if record.actor_type in (ActorType.USER, ActorType.PERSON)
        }

        async def change_note(note: NoteChange, *, current: Callable[[], bool]) -> str:
            store = self._session_settings
            assert store is not None
            if not current():
                return "会话已失去本轮规划权限。"
            try:
                result = await store.bot_change(
                    note_scope, note, note_evidence, self._call, current=current
                )
            except NoteRejectedError as error:
                return str(error)
            return json.dumps(result, ensure_ascii=False)

        try:

            def synchronous_authorized() -> bool:
                if options.platform_history or options.chat_operations:
                    return still_authorized()
                return planning_current()

            foreground_note = (
                partial(change_note, current=planning_current) if options.session_notes else None
            )

            loop_operation = job.open_loop_operation

            async def synchronous_loop(operation: OpenLoopOperation) -> str:
                assert loop_operation is not None
                return await loop_operation(operation, synchronous_authorized)

            async def delegate(task: SubagentRequest):
                return await self._subagent.run(
                    task,
                    request,
                    planner_tools(
                        replace(options, subagent=False, qq_conversation=None), slimming=True
                    ),
                    partial(
                        dispatch_planner_tools,
                        retrieve=retrieve,
                        read_history=read_scoped_history if options.platform_history else None,
                        chat_lookup=chat_lookup if options.chat_operations else None,
                        session_note=foreground_note,
                        preview_cleanup=preview_cleanup if options.platform_cleanup else None,
                    ),
                    synchronous_authorized,
                    open_loop_operation=synchronous_loop if loop_operation is not None else None,
                )

            def spawn(task: SubagentRequest) -> str:
                manager = self._subagent_manager
                target = destination
                assert manager is not None and target is not None
                scope = social_scope(target)

                def delegate_authorized() -> bool:
                    return manager.allows(target)

                async def background_loop(operation: OpenLoopOperation) -> str:
                    assert loop_operation is not None
                    return await loop_operation(operation, delegate_authorized)

                child_options = replace(
                    options, subagent=False, platform_cleanup=False, qq_conversation=None
                )
                execute = partial(
                    dispatch_planner_tools,
                    retrieve=retrieve_memory,
                    read_history=read_scoped_history if child_options.platform_history else None,
                    chat_lookup=chat_lookup if child_options.chat_operations else None,
                    session_note=(
                        partial(change_note, current=delegate_authorized)
                        if child_options.session_notes
                        else None
                    ),
                )
                work = partial(
                    self._subagent.run,
                    task,
                    request,
                    planner_tools(child_options, slimming=True),
                    execute,
                    delegate_authorized,
                    open_loop_operation=background_loop if loop_operation is not None else None,
                )
                try:
                    record = manager.spawn(
                        scope.parameters(),
                        scope if target.route is not None else None,
                        target,
                        task.task[:_TASK_SUMMARY_CHARS],
                        work,
                    )
                except ValueError as error:
                    return json.dumps(
                        {"status": "rejected", "detail": str(error)}, ensure_ascii=False
                    )
                return json.dumps({"task_id": record.task_id, "status": record.status})

            def manage(operation: SubagentManagement) -> str:
                assert self._subagent_manager is not None and destination is not None
                scope = social_scope(destination).parameters()
                records = self._subagent_manager.status(scope, operation.task_id)
                if operation.task_id and not records:
                    return "未找到该任务。"
                if operation.cancel:
                    assert operation.task_id is not None
                    cancelled = self._subagent_manager.cancel(
                        scope, operation.task_id, operation.reason
                    )
                    return "已取消该任务。" if cancelled else "该任务当前未在运行。"
                return json.dumps(
                    [
                        {
                            "task_id": item.task_id,
                            "status": item.status,
                            "task": item.task_summary,
                            "summary": item.result_summary,
                        }
                        for item in records
                    ],
                    ensure_ascii=False,
                )

            async def record_activity(_kind: str, name: str) -> None:
                memory = self._context._focus_memory
                if memory is not None and self._config.focus_working_memory_enabled:
                    await memory.record_activity(
                        "tool", name,
                        scope_label=job.session_scope, now=self._clock.now(),
                    )

            async def navigate(request: NavigationRequest) -> str | Plan:
                if isinstance(request, ScrollPage) and job.viewport_navigate is not None:
                    result = await job.viewport_navigate(request.direction)
                    if isinstance(result, str):
                        return result
                    page, viewport_snapshot = result
                    if job.viewport is not None:
                        job.viewport.snapshot = viewport_snapshot
                        job.viewport.page = page
                    return viewport_snapshot.full_screen_text
                if job.navigation_call is None:
                    raise RuntimeError("当前规划器没有导航入口")
                return await job.navigation_call(request)

            result = await dispatch_planner_tools(
                request,
                tools,
                call_planner,
                retrieve,
                actions=actions,
                read_history=read_scoped_history if options.platform_history else None,
                chat_lookup=chat_lookup if options.chat_operations else None,
                session_note=foreground_note,
                preview_cleanup=preview_cleanup if options.platform_cleanup else None,
                still_authorized=still_authorized
                if options.platform_history or options.chat_operations
                else planning_current,
                subagent_dispatch=SubagentDispatch(
                    navigate=navigate,
                    continuation=(job.planner_continuation or PlannerContinuation())
                    if job.navigation_call is not None else None,
                    screen=page_text,
                    native=native.run if native is not None else None,
                    run=delegate if options.subagent and not options.subagent_async else None,
                    spawn=spawn if options.subagent_async else None,
                    manage=manage if options.subagent_async else None,
                    history_used=mark_history_used,
                    record_activity=record_activity,
                ),
                with_monologue=with_monologue,
                slimming=PlannerSlimmingConfig(
                    deferred_tools=defer_tools,
                    preview_chars=self._config.tool_result_preview_chars,
                    compact=self._config.tool_micro_compact_enabled,
                    compact_min_steps=self._config.tool_micro_compact_min_steps,
                    compact_keep_recent=self._config.tool_micro_compact_keep_recent,
                ),
                record_monologue=(
                    (lambda action, text: self._feedback._record_monologue(job, action, text))
                    if with_monologue
                    else None
                ),
                tool_timing=trace.timing if trace is not None else None,
                summarize_reply=not job.subagent_callback_text
                and (trace is None or not trace.used_platform_history),
                loop_config=PlannerToolLoopConfig(
                    budget_seconds=self._config.planner_tool_budget_seconds,
                    max_rounds=self._config.planner_max_rounds,
                    max_calls_per_round=self._config.planner_max_calls_per_round,
                    max_total_calls=self._config.planner_max_total_calls,
                    duplicate_call_limit=self._config.planner_duplicate_call_limit,
                    stay_in_conversation=options.stay_in_conversation,
                ),
            )
            if pending is not None and still_authorized() and trace is not None:
                trace.cleanup_preview = pending
            if result[0] is not None and result[0].should_reply:
                recall.seen.extend(hit for hit in pending_hits if hit.requires_summary_recheck)
            return result
        except (CallRejectedError, _SummaryRecallChangedError):
            raise
        except OrganCallError as failure:
            logger.warning("规划器调用失败：%s", failure)
            return None, None
        except Exception:
            logger.exception("调用规划器 %s 时出错", organ_id)
            return None, None
        finally:
            completed = [
                item.action for item in actions[first_action:] if item.status == "completed"
            ]
            self._last_tool_summary = "上轮工具调用：" + " → ".join(completed) if completed else ""
            if run is not None:
                run.is_planning = False
