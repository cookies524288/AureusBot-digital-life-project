"""有界工具规划与规划能力目录。"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date
from functools import partial

from aureus.common import MemoryConfig
from aureus.heartbeat.chat_plugins import ChatPluginTools, ChatRequest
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
    _carry_recall,
    _Recall,
    _Recalled,
    _ReplyJob,
    _RoundRecall,
    _SummaryRecallChangedError,
)
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.focus_media import focus_witnesses
from aureus.heartbeat.history_retention import CleanupPreview
from aureus.heartbeat.image_memory_tool import ImageMemoryTool
from aureus.heartbeat.interaction_page import ViewedPage, current_page_request
from aureus.heartbeat.media_attempt import MediaAttempt, dialogue_media
from aureus.heartbeat.media_context import MediaWitness
from aureus.heartbeat.meme_lookup import MemeQuery, MemeReceipt, read_meme
from aureus.heartbeat.memo_runtime import MemoOperation
from aureus.heartbeat.packed_recall import ExplicitQueries
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_continuation import (
    PlannerContinuation,
    QueryBudget,
)
from aureus.heartbeat.planner_limits import planner_limits
from aureus.heartbeat.planner_navigation import NavigationRequest, ScrollPage
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig
from aureus.heartbeat.planner_tool_catalog import PlannerTool, navigation_tools
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    SubagentManagement,
    SubagentRequest,
    SubagentToolResult,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.planning_permissions import resolve_planning_permissions
from aureus.heartbeat.planning_request import build_planning_request
from aureus.heartbeat.platform_history import HistoryQuery
from aureus.heartbeat.prompt_sources import dialogue_records
from aureus.heartbeat.pseudo_cli_context import PrepareContext
from aureus.heartbeat.recall_dispatch import DispatchEvidence
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent import SubagentConfig, SubagentRunner
from aureus.heartbeat.subagent_manager import SubagentManager, current_task_results
from aureus.heartbeat.tool_result_store import HistoryToolText, ToolReceipt
from aureus.organs import OrganCallError, OrganRequest, OrganResponse, ToolDefinition, join_prompt
from aureus.safety import CallRejectedError
from aureus.timeline import ActorType, VisibilityScope
from aureus.timeline.focus_memory import TOOL_PROJECTION

logger = logging.getLogger(__name__)


_TASK_SUMMARY_CHARS = 120


def _has_delegated_evidence(current: _RoundRecall) -> bool:
    """Capture explicit evidence before adding chat originals for invalidation only."""
    return bool(
        current.seen
        or current.retained
        or current.delegated_images
        or current.jargon
        or current.history_ids
        or current.local_ids
        or current.media
    )


def _delegated_result(
    result: SubagentToolResult[_Recall],
    previous: PlannerContinuation | None,
    parent_has_evidence: bool = False,
) -> SubagentToolResult[_Recall]:
    """Keep a sourced conclusion usable by the Planner without creating a persistent copy."""
    if result.status == "completed" and (
        result.used_history
        or any(hits for _, hits in result.recalled)
        or (
            previous
            and (
                previous.recall
                or previous.jargon
                or previous.history_ids
                or previous.local_ids
                or previous.media
            )
        )
        or parent_has_evidence
    ):
        return replace(result, summary=HistoryToolText(result.summary))
    return result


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
        self._agenda = social.agenda
        self._call = core.call
        self._clock = core.clock
        self._config = core.config
        self._context_allowances = core.context_allowances
        self._prompts = core.prompts
        self._timeline = core.timeline
        self._subagent_manager = subagent_manager
        self._subagent_web = core.subagent_web
        self._memory_config = memory_config
        self._people = social.people
        self._session_settings = social.session_settings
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
        self._tool_activity_closed = False

    @property
    def _subagent(self) -> SubagentRunner[_Recall]:
        """委派时读取当前规划上下文目标，保留本次执行的预算。"""
        return SubagentRunner(
            SubagentConfig.from_planner(self._config, self._context_allowances),
            self._clock,
            self._call,
            self._subagent_web,
        )

    def close_tool_activity(self) -> None:
        """Prevent an abandoned planner from starting writes after the shutdown wait."""
        self._tool_activity_closed = True

    async def _record_tool_activity(
        self, scope: str, tool_name: str, status: str, summary: str, projection: str
    ) -> None:
        if self._tool_activity_closed:
            return
        memory = self._context._focus_memory
        if memory is not None:
            await memory.record_activity(
                TOOL_PROJECTION, projection, scope_label=scope, now=self._clock.now()
            )
            if self._tool_activity_closed:
                return
        await self._timeline.async_append(
            event_type=EVENT_TOOL_CALLED,
            content=summary,
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"tool": tool_name, "status": status, "scope": scope},
        )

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
        has_messages: bool = False,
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
            image_recall=bool(
                self._recall._can_recall()
                and self._recall.images
                and self._memory_config.image_recall_enabled
                and self._memory_config.image_query_tool_enabled
            ),
            expressions=self._recall._can_recall_language(),
            emoji=emoji and self.emoji_selector is not None,
            inbox=inbox,
            special_contact=special_contact,
            robot_marks=robot_marks,
            stay_in_conversation=stay_in_conversation,
            quote_source=quote_source,
            target_record_ids=target_record_ids,
            session_notes=bool(
                self._session_settings is not None
                and self._config.session_notes_enabled
                and has_messages
            ),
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

    def _lobby_tools(
        self,
        platforms: tuple[str, ...],
        *,
        deletion_only: bool = False,
        memos_enabled: bool = False,
    ):
        qzone = self._capabilities.qzone
        options = PlannerToolOptions(
            subagent=self._config.planner_subagent_enabled,
            chat_rechecks=True,
            memos=memos_enabled,
            lobby_exploration=(
                not self._config.roleplay_mode and self._capabilities.exploration_available()
            ),
            lobby_qzone=(
                not self._config.roleplay_mode
                and qzone is not None
                and qzone.enabled()
                and (
                    deletion_only
                    or (qzone.config.browse_enabled and qzone.config.max_browses_per_day != 0)
                )
            ),
        )
        tools = tuple(
            tool
            for tool in planner_tools(options, slimming=True)
            if tool.name
            in {"stop", "wait", "subagent", "manage_memos", "start_exploration", "visit_qzone"}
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
        options = replace(options, viewport_enabled=job.navigation_call is not None)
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
        memo_operation: Callable[[MemoOperation], Awaitable[str]] | None = None,
        memos_enabled: bool = False,
        record_context: PrepareContext | None = None,
        continuation: PlannerContinuation | None = None,
        screen: str = "",
        background: tuple[str, ...] = (),
    ) -> Plan | None:
        """在不带会话身份的大厅内运行规划工具。"""
        self._recall.begin_turn()
        qzone = self._capabilities.qzone
        deletion_only = (
            not self._config.roleplay_mode
            and qzone is not None
            and (not qzone.config.browse_enabled or qzone.config.max_browses_per_day == 0)
            and await qzone.write_available("delete")
        )
        tools = self._lobby_tools(
            platforms,
            deletion_only=deletion_only,
            memos_enabled=memos_enabled and memo_operation is not None,
        )
        request = OrganRequest(
            self._config.plan_organ,
            prompt,
            context={"task": "lobby"},
            model_preference=strategy.model_preference,
            system_context=join_prompt(
                [
                    system_context,
                    "你正在聊天软件大厅。",
                ]
            ),
        )

        async def no_memory(_words: tuple[str, ...], _limit: int | None) -> None:
            return None

        lobby_memo_op = memo_operation if memos_enabled else None

        async def delegate(task: SubagentRequest) -> SubagentToolResult[_Recall]:
            result = await self._subagent.run(
                task,
                request,
                tools,
                partial(
                    dispatch_planner_tools,
                    operations=PlannerOperations(retrieve=no_memory, manage_memos=lobby_memo_op),
                ),
                allowed,
                check_recall=partial(self._recall.require_continuation, continuation),
            )
            return _delegated_result(result, continuation)

        continuation = continuation or PlannerContinuation()
        budget = PlannerBudget(
            resolve_limits=partial(
                planner_limits, self._config, self._context_allowances, request.organ_id
            ),
            prompts=self._prompts,
            screen=screen,
            background=background,
        )
        directory = screen

        async def open_directory(operation: NavigationRequest) -> str | Plan:
            nonlocal directory
            result = await navigation(operation)
            if isinstance(result, ViewedPage) and isinstance(result.page, str):
                directory = result.page
                budget.screen = directory
            return result

        async def refresh(current: OrganRequest) -> OrganRequest:
            return current_page_request(current, screen, directory, directory)

        async def call_lobby(current: OrganRequest) -> OrganResponse:
            nonlocal continuation
            assert continuation is not None
            checked = replace(
                continuation,
                recall=continuation.queries.visible(current, continuation.recall),
                media=continuation.media.union(focus_witnesses((current.prompt,))),
            )
            await self._recall.require_continuation(checked)
            if not allowed():
                raise _SummaryRecallChangedError("大厅规划已被抢占或失去访问权限")
            response = await self._recall.call_with_recall(
                current,
                self._call,
                set(),
                continuation.remembered,
                status=self._recall.status,
                prepare_context=record_context,
            )
            continuation = checked
            await self._recall.require_continuation(continuation)
            return response

        try:
            async with asyncio.timeout(self._config.thought_deadline_seconds or None):
                plan, _ = await dispatch_planner_tools(
                    request,
                    tools,
                    call_lobby,
                    PlannerOperations(retrieve=no_memory, manage_memos=lobby_memo_op),
                    policy=PlannerExecutionPolicy(
                        loop_config=PlannerToolLoopConfig(
                            budget_seconds=self._config.planner_tool_budget_seconds,
                            max_rounds=self._config.planner_max_rounds,
                            max_calls_per_round=self._config.planner_max_calls_per_round,
                            max_total_calls=self._config.planner_max_total_calls,
                        ),
                        slimming=PlannerSlimmingConfig(
                            deferred_tools=False,
                            preview_chars=self._config.tool_result_preview_chars,
                            compact=False,
                        ),
                        context_budget=budget,
                        with_monologue=False,
                    ),
                    still_authorized=allowed,
                    prepare_request=refresh,
                    subagent_dispatch=SubagentDispatch(
                        navigate=open_directory,
                        continuation=continuation,
                        run=delegate if self._config.planner_subagent_enabled else None,
                        record_activity=partial(self._record_tool_activity, "大厅"),
                    ),
                )
        except (
            TimeoutError,
            OrganCallError,
            CallRejectedError,
            _SummaryRecallChangedError,
        ) as error:
            if isinstance(error, _SummaryRecallChangedError):
                self._recall.status.phase = "来源已变化，本轮已中止"
            logger.warning("大厅规划未完成：%s", type(error).__name__)
            return None
        return _carry_recall(plan, continuation)

    async def _plan(
        self,
        job: _ReplyJob,
        recall: _RoundRecall,
        *,
        review_reason: str = "",
        reviewed_monologue: str = "",
    ) -> tuple[Plan | None, _Recalled | None]:
        """调用有界的工具规划；失败不发言，网关的拒绝照常抛出。"""
        carry = job.planner_continuation
        if job.navigation_call is not None and carry is None:
            carry = PlannerContinuation(remembered=recall.remembered)
        remembered = carry.remembered if carry is not None else recall.remembered
        organ_id = self._config.plan_organ
        history, key = self.platform_history, job.history_route
        chat, trace = self.chat_plugins, job.round_trace
        timed = trace.timed_chat if trace else None
        destination = job.subagent_destination
        permissions = await resolve_planning_permissions(self, job, review_reason)
        assembled = await build_planning_request(
            self,
            job,
            recall,
            permissions,
            organ_id=organ_id,
            review_reason=review_reason,
            reviewed_monologue=reviewed_monologue,
        )
        job, request, notes = assembled.job, assembled.request, assembled.notes
        options = permissions.options
        recall.meme_offered = options.query_meme
        status = self._recall.status
        queries = carry.queries if carry is not None else QueryBudget()
        if assembled.policy.context_budget:
            assembled.policy.context_budget.queries = queries
        explicit = ExplicitQueries(
            job,
            self._recall,
            self._memory_config,
            self._timezone,
            self._config.tool_result_preview_chars,
            queries,
        )

        async def select_evidence(request: OrganRequest) -> DispatchEvidence:
            packed = assembled.material.select(request.prompt, recall)
            packed.image_anchor = job.messages[-1].id if job.messages else None
            packed.select_images(request, queries)
            packed.checked.media.update(dialogue_media(request))
            packed.checked.retained = queries.visible(
                request, packed.checked.retained, inherited=carry.recall if carry else ()
            )
            await self._recall._require_current_recall(job, packed.checked)
            if not permissions.foreground_authorized():
                raise _SummaryRecallChangedError("会话已被抢占或失去读取权限")

            def commit() -> None:
                packed.commit(status, job.round_trace)
                if options.image_recall:
                    queries.image_handles.issued(dialogue_records(request.prompt), request)

            return DispatchEvidence(packed.natural_keys, commit)

        async def call_planner(request: OrganRequest) -> OrganResponse:
            initial = await select_evidence(request)
            budget = assembled.policy.context_budget
            assert budget is not None
            media = MediaAttempt(
                job,
                self._context,
                self._timezone,
                budget,
                select_evidence,
                verify_sources=self._recall.meme_check(carry, recall),
            )
            response = await self._recall.call_with_recall(
                request,
                self._call,
                initial.natural,
                remembered,
                status=status,
                clipped=explicit.clipped,
                prepare_context=job.viewport_record_context,
                on_dispatch=initial.commit,
                media=media,
            )
            await self._recall._require_current_recall(job, recall)
            media.planner_completed(request)
            return response

        visibility = job.history_visibility

        def image_tool(budget: QueryBudget) -> ImageMemoryTool | None:
            if not options.image_recall:
                return None
            return ImageMemoryTool(
                self._recall,
                job,
                self._memory_config,
                self._timezone,
                budget,
                delegated=budget is not queries,
            )

        async def read_scoped_history(
            query: HistoryQuery, *, target: _RoundRecall = recall, budget: QueryBudget = queries
        ) -> str:
            assert history is not None and key is not None
            inbox_ids: set[int] = set()
            media: set[MediaWitness] = set()
            if query.forward:
                page = await history.read_forward(
                    key,
                    visibility,
                    query.forward,
                    inbox_ids=inbox_ids,
                    media_witnesses=media,
                    image_handles=budget.image_handles if options.image_recall else None,
                    current_ids=frozenset(
                        identifier
                        for record in job.messages
                        if isinstance(identifier := record.metadata.get("inbox_message_id"), int)
                    ),
                    preview_chars=self._config.tool_result_preview_chars,
                )
            else:
                page = await asyncio.to_thread(
                    history.read,
                    key,
                    visibility,
                    query,
                    inbox_ids=inbox_ids,
                    media_witnesses=media,
                    image_handles=budget.image_handles if options.image_recall else None,
                )
            target.history_ids.update(inbox_ids)
            target.media.update(media)
            return page

        async def chat_lookup(query: ChatRequest) -> str:
            assert chat and permissions.source
            return await chat.run(permissions.source, query, writable=permissions.writable)

        async def query_meme(query: MemeQuery, *, legacy: bool = False) -> MemeReceipt:
            assert chat
            return await read_meme(
                query,
                chat=chat,
                context=self._context,
                settings=self._session_settings,
                job=job,
                recall=recall,
                legacy=legacy,
            )

        async def foreground_chat(query: ChatRequest) -> str:
            if query.operation != "meme" or not options.query_meme:
                return await chat_lookup(query)
            source = next(
                (item for item in job.target_candidates if item.perception is permissions.source),
                None,
            )
            if source is None:
                raise _SummaryRecallChangedError("本轮梗百科查询目标已失效")
            return await query_meme(MemeQuery(query.text.strip(), source.handle), legacy=True)

        pending: CleanupPreview | None = None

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
        run = job.planner_run if not review_reason else None
        if run is not None:
            run.is_planning = True
        try:
            memo_operation = job.memo_operation

            async def synchronous_memo(operation: MemoOperation) -> str:
                assert memo_operation is not None
                return await memo_operation(operation, permissions.foreground_authorized)

            foreground = PlannerOperations(
                retrieve=explicit.retrieve,
                retrieve_filtered=explicit.filtered,
                retrieve_images=image_tool(queries),
                read_history=read_scoped_history if permissions.history_enabled else None,
                chat_lookup=foreground_chat if options.chat_operations else None,
                query_meme=query_meme if options.query_meme else None,
                session_note=notes.bind(permissions.planning_current)
                if notes is not None
                else None,
                manage_memos=synchronous_memo if memo_operation is not None else None,
                preview_cleanup=preview_cleanup if options.platform_cleanup else None,
            )

            async def delegate(task: SubagentRequest) -> SubagentToolResult[_Recall]:
                child_queries = QueryBudget()
                result = await self._subagent.run(
                    task,
                    request,
                    planner_tools(
                        replace(options, subagent=False, qq_conversation=None, query_meme=False),
                        slimming=True,
                    ),
                    partial(
                        dispatch_planner_tools,
                        operations=replace(
                            foreground,
                            chat_lookup=chat_lookup if options.chat_operations else None,
                            query_meme=None,
                            retrieve=partial(explicit.retrieve, child=child_queries),
                            retrieve_filtered=partial(explicit.filtered, child=child_queries),
                            retrieve_images=image_tool(child_queries),
                            read_history=partial(read_scoped_history, budget=child_queries)
                            if permissions.history_enabled
                            else None,
                        ),
                    ),
                    permissions.foreground_authorized,
                    check_recall=partial(self._recall._require_current_recall, job, recall),
                    call_with_memory=partial(
                        explicit.call_child, self._call, child_queries, recall
                    ),
                )
                return _delegated_result(result, carry, _has_delegated_evidence(recall))

            def spawn(task: SubagentRequest) -> str:
                manager = self._subagent_manager
                target = destination
                assert manager is not None and target is not None
                scope = social_scope(target)

                def delegate_authorized() -> bool:
                    return manager.allows(target)

                async def background_memo(operation: MemoOperation) -> str:
                    assert memo_operation is not None
                    return await memo_operation(operation, delegate_authorized)

                child_options = replace(
                    options,
                    subagent=False,
                    platform_cleanup=False,
                    qq_conversation=None,
                    query_meme=False,
                )
                parent_has_evidence = _has_delegated_evidence(recall)
                child_recall, sources = recall.delegate(job)
                child_queries = QueryBudget()
                execute = partial(
                    dispatch_planner_tools,
                    operations=PlannerOperations(
                        retrieve=partial(explicit.retrieve, child=child_queries),
                        retrieve_filtered=partial(explicit.filtered, child=child_queries),
                        retrieve_images=image_tool(child_queries),
                        read_history=partial(
                            read_scoped_history, target=child_recall, budget=child_queries
                        )
                        if child_options.platform_history or child_options.merged_forward
                        else None,
                        chat_lookup=chat_lookup if child_options.chat_operations else None,
                        session_note=notes.bind(delegate_authorized) if notes is not None else None,
                        manage_memos=background_memo if memo_operation is not None else None,
                    ),
                )

                async def work() -> SubagentToolResult[_Recall]:
                    result = await self._subagent.run(
                        task,
                        request,
                        planner_tools(child_options, slimming=True),
                        execute,
                        delegate_authorized,
                        # The child retains exact sources, not the foreground route stamp.
                        check_recall=partial(self._recall.require_continuation, sources),
                        call_with_memory=partial(
                            explicit.call_child, self._call, child_queries, child_recall
                        ),
                    )
                    return _delegated_result(
                        result, carry, parent_has_evidence or bool(child_recall.delegated_images)
                    )

                record = manager.spawn(
                    scope.parameters(),
                    scope if target.route is not None else None,
                    target,
                    task.task[:_TASK_SUMMARY_CHARS],
                    work,
                    sources=sources,
                    purpose=request.purpose,
                    unsolicited=bool(
                        (job.navigation_opened and not job.has_inbound_source)
                        or (timed and timed.unsolicited)
                        or any(
                            message.metadata.get("unsolicited_callback") for message in job.messages
                        )
                    ),
                    person_id=job.person_id,
                )
                return ToolReceipt(
                    json.dumps({"task_id": record.task_id, "status": record.status}),
                    "completed",
                    detail=f"已派发 {record.task_id}，派发时状态为运行中。",
                )

            async def manage(operation: SubagentManagement) -> str:
                assert self._subagent_manager is not None and destination is not None
                scope = social_scope(destination).parameters()
                records = self._subagent_manager.status(scope, operation.task_id)
                if operation.task_id and not records:
                    return ToolReceipt("未找到该任务。", "rejected")
                if operation.cancel:
                    assert operation.task_id is not None
                    cancelled = self._subagent_manager.cancel(
                        scope, operation.task_id, operation.reason
                    )
                    if cancelled:
                        return ToolReceipt("已取消该任务。", "completed")
                    return ToolReceipt("该任务当前未在运行。", "rejected")
                # A stale single read must stop before its status is logged or another tool runs.
                if len(records) == 1 and records[0].sources is not None:
                    await self._recall.require_continuation(records[0].sources)
                else:
                    records = await current_task_results(records, self._recall)
                for record in records:
                    recall.include(record.sources)
                content = json.dumps(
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
                if any(isinstance(record.result_summary, HistoryToolText) for record in records):
                    return HistoryToolText(content)
                return content

            async def navigate(request: NavigationRequest) -> str | Plan:
                if isinstance(request, ScrollPage) and job.viewport_navigate is not None:
                    result = await job.viewport_navigate(request.direction)
                    if isinstance(result, str):
                        return result
                    page, viewport_snapshot = result
                    recall.track_messages(page.messages)
                    if job.viewport is not None:
                        job.viewport.snapshot = viewport_snapshot
                        job.viewport.page = page
                    return ViewedPage(viewport_snapshot.full_screen_text, page)
                if job.navigation_call is None:
                    raise RuntimeError("当前规划器没有导航入口")
                return await job.navigation_call(request)

            result = await dispatch_planner_tools(
                request,
                permissions.tools,
                call_planner,
                foreground,
                policy=assembled.policy,
                prepare_request=assembled.prepare,
                actions=actions,
                still_authorized=permissions.foreground_authorized,
                subagent_dispatch=SubagentDispatch(
                    navigate=navigate,
                    continuation=carry if job.navigation_call is not None else None,
                    native=permissions.native.run if permissions.native is not None else None,
                    run=delegate if options.subagent and not options.subagent_async else None,
                    spawn=spawn if options.subagent_async else None,
                    manage=manage if options.subagent_async else None,
                    history_used=mark_history_used,
                    record_activity=partial(self._record_tool_activity, job.session_scope),
                ),
                record_monologue=partial(self._feedback._record_monologue, job)
                if assembled.policy.with_monologue
                else None,
                tool_timing=trace.timing if trace is not None else None,
            )
            if pending is not None and permissions.still_authorized() and trace is not None:
                trace.cleanup_preview = pending
            plan, recalled = result
            return _carry_recall(plan, carry, job, recall=recall), recalled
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
