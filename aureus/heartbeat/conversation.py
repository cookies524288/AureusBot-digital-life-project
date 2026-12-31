"""对话编排及向心跳公开的入口。"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AsyncExitStack, suppress
from dataclasses import replace
from functools import partial

from aureus.common import (
    LanguageConfig,
    MemoryConfig,
    PeopleConfig,
    VisionConfig,
)
from aureus.heartbeat.chat_plugins import ChatPluginTools
from aureus.heartbeat.context import build_judgment_instruction
from aureus.heartbeat.conversation_context import ConversationContext
from aureus.heartbeat.conversation_delivery import ConversationDelivery
from aureus.heartbeat.conversation_deps import (
    ConversationCapabilities,
    ConversationDeps,
)
from aureus.heartbeat.conversation_feedback import ConversationFeedback
from aureus.heartbeat.conversation_identity import _person_id_of, _self_recall
from aureus.heartbeat.conversation_planning import ConversationPlanning
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_round import (
    _Heard,
    _InitiativeJob,
    _organ_request,
    _PendingJudgment,
    _PlannerRun,
    _Recalled,
    _reply_job,
    _ReplyJob,
    _RoundRecall,
    _RoundTrace,
    _SummaryRecallChangedError,
    _Thought,
    _ThoughtOutcome,
    _time_phase,
    _trace_action,
    recent_dialogue,
    with_mention_pull,
)
from aureus.heartbeat.emoji_image_cache import EmojiImageCache
from aureus.heartbeat.emoji_match import EmojiImageMatcher
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.heuristic_recall import (
    HeuristicRecallPayload,
    HeuristicRecallPrefetch,
)
from aureus.heartbeat.inbox_media import InboxMedia, with_image_placeholders
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.planner_tools import (
    PlannerAction,
)
from aureus.heartbeat.planning import (
    Plan,
)
from aureus.heartbeat.pseudo_cli import sync_viewport_page
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.heartbeat.recall import (
    heuristic_keywords,
)
from aureus.heartbeat.reply_strategy import judge_allowed
from aureus.heartbeat.round_trace import CURRENT_TRACE, SuggestionSnapshot
from aureus.heartbeat.vision_selection import (
    Location,
    StickerSelection,
    VisionInventory,
    VisionSelection,
    VisionSelectionLimits,
    collect_vision_inventory,
    prepare_vision_selection,
    rank_vision_slots,
)
from aureus.safety import (
    CallRejectedError,
)

__all__ = [
    "ConversationFlow",
    "_Heard",
    "_InitiativeJob",
    "_PendingJudgment",
    "_PlannerRun",
    "_ReplyJob",
    "_RoundTrace",
    "_Thought",
    "_ThoughtOutcome",
    "_organ_request",
    "_person_id_of",
    "_reply_job",
    "recent_dialogue",
    "with_mention_pull",
]


def _require_conflict_reply(job: _ReplyJob, plan: Plan | None) -> Plan | None:
    """同一对象触发冷处理后，下一次已获准处理的来信采用普通文字回复。"""
    if plan is None or plan.should_reply or job.effects is None or not job.effects.must_reply:
        return plan
    # 多人批次仍要选中已通过原件检查的本轮对象。
    target = job.target_candidates[-1].handle if job.target_candidates else None
    reason = "上一轮已冷处理同一对象，本轮采用正常回复。"
    if job.round_trace is not None:
        job.round_trace.forced_by_must_reply = True
    _trace_action(job, PlannerAction("reply", "requested", reason))
    carry = plan.continuation
    return Plan(
        True,
        "直接回应对方刚才的问题。",
        None,
        reason,
        target_record_id=target,
        after_reply="continue" if carry else "stop",
        continuation=replace(carry, terminal_wait=None) if carry else None,
    )


logger = logging.getLogger(__name__)


class ConversationFlow:
    """组装对话协作器，管理单轮时限并串联规划、再审和回复。"""

    def __init__(self, deps: ConversationDeps) -> None:
        clock = deps.core.clock
        timeline = deps.core.timeline
        config = deps.core.config
        call = deps.core.call
        timezone = deps.core.timezone
        self._judge = deps.social.judge
        hormones = deps.social.hormones
        affinity = deps.social.affinity
        empathy = deps.social.empathy
        empathy_focus = deps.social.empathy_focus
        memory = deps.memory.memory
        emoji_store = deps.channels.emoji_store
        memory_config = deps.memory.memory_config
        language = deps.memory.language
        language_config = deps.memory.language_config
        expression_index = deps.memory.expression_index
        people = deps.social.people
        people_config = deps.social.people_config or PeopleConfig()
        session_settings = deps.social.session_settings
        working_memory = deps.memory.working_memory
        platform_history = deps.channels.platform_history
        history_retention = deps.channels.history_retention
        inbox_store = deps.channels.inbox_store
        vision = deps.channels.vision
        self._config, self._clock = config, clock
        self._memory_config = memory_config or MemoryConfig()
        language_config = language_config or LanguageConfig()
        self.inbox_store, self.platform_history, self.history_retention = (
            inbox_store,
            platform_history,
            history_retention,
        )
        self.vision = vision or VisionConfig()
        self.chat_plugins = (
            ChatPluginTools(inbox_store, clock, config)
            if inbox_store and not config.roleplay_mode
            else None
        )
        self.inbox_media = InboxMedia(
            call,
            emoji_store,
            inbox_store,
            robot_sender=people.robots.is_robot_account if people else None,
            image_matcher=(
                EmojiImageMatcher(emoji_store, call, config, lambda: ())
                if emoji_store is not None and config.qq_emoji_inbound_match_enabled
                else None
            ),
            image_match_enabled=config.qq_emoji_inbound_match_enabled,
            collect_emojis=config.qq_emoji_collection_enabled,
            vision=self.vision,
        )
        self.emoji_selector = (
            EmojiSelector(emoji_store, call, clock, config, timezone)
            if config.qq_emoji_selection_enabled and emoji_store is not None
            else None
        )
        self.emoji_image_cache: EmojiImageCache | None = self.emoji_selector
        if (
            self.emoji_image_cache is None
            and emoji_store is not None
            and config.qq_emoji_inbound_match_enabled
        ):
            self.emoji_image_cache = EmojiImageCache(emoji_store, call, clock, config)
        self.heuristic_prefetch = HeuristicRecallPrefetch(clock)
        self._capabilities = ConversationCapabilities(
            _language=language,
            expression_recall=(
                ExpressionRecall(language, expression_index, language_config, call)
                if language is not None and expression_index is not None
                else None
            ),
        )
        self.feedback = ConversationFeedback(
            affinity=affinity,
            stranger_affinity=people_config.stranger_affinity,
            clock=clock,
            config=config,
            empathy=empathy,
            empathy_focus=empathy_focus,
            hormones=hormones,
            timeline=timeline,
            capabilities=self._capabilities,
            focus_memory=deps.memory.focus_memory,
        )
        self.context = ConversationContext(
            memory=deps.memory,
            channels=deps.channels,
            social=deps.social,
            core=deps.core,
            emoji_selector=self.emoji_selector,
            inbox_media=self.inbox_media,
            vision=self.vision,
            feedback=self.feedback,
            capabilities=self._capabilities,
        )
        self.context._focus_memory = deps.memory.focus_memory
        self.chat_history = self.context.chat_history
        if deps.memory.focus_memory is not None:
            # Backlog and compaction must never resolve unbounded media pages (D490).
            deps.memory.focus_memory.project_many = partial(
                self.chat_history.project_focus, include_media=False
            )
        if working_memory is not None:
            working_memory.project = self.chat_history.project
            working_memory.project_many = self.chat_history.project_many
            working_memory.revision = self.chat_history.global_revision
        self.recall = ConversationRecall(
            call=call,
            clock=clock,
            language_config=language_config,
            memory=memory,
            memory_config=self._memory_config,
            people=people,
            people_config=people_config,
            session_settings=session_settings,
            heuristic_prefetch=self.heuristic_prefetch,
            context=self.context,
            feedback=self.feedback,
            capabilities=self._capabilities,
        )
        self.planning = ConversationPlanning(
            channels=deps.channels,
            social=deps.social,
            core=deps.core,
            memory_config=self._memory_config,
            chat_plugins=self.chat_plugins,
            emoji_selector=self.emoji_selector,
            context=self.context,
            feedback=self.feedback,
            recall=self.recall,
            capabilities=self._capabilities,
            subagent_manager=deps.subagent_manager,
        )
        self.delivery = ConversationDelivery(
            channels=deps.channels,
            core=deps.core,
            memory_config=self._memory_config,
            chat_plugins=self.chat_plugins,
            emoji_selector=self.emoji_selector,
            inbox_media=self.inbox_media,
            context=self.context,
            feedback=self.feedback,
            recall=self.recall,
            capabilities=self._capabilities,
        )
        self.restore_monologue = self.feedback.restore_monologue
        self.record_platform_monologue = self.feedback.record_platform_monologue
        self._route_allowed = self.context._route_allowed
        self.prefetch_recall = self.recall.prefetch_recall
        self._working_context = self.context._working_context
        self._conversation_job = self.context._conversation_job
        self.source_available = self.context.source_available
        self.history_current = self.context.history_current
        self._finish_reply = self.delivery._finish_reply
        self.judgment_triggers = self.feedback.judgment_triggers
        self.planner_tool_options = self.planning.planner_tool_options
        self._can_recall = self.recall._can_recall
        self.build_knowledge_batch = self.recall.build_knowledge_batch

    @property
    def vision_organs(self) -> frozenset[str]:
        """由心跳维护的运行能力。"""
        return self._capabilities.vision_organs

    @vision_organs.setter
    def vision_organs(self, value: frozenset[str]) -> None:
        self._capabilities.vision_organs = value

    @property
    def has_text_embedding(self) -> bool:
        """由心跳维护的运行能力。"""
        return self._capabilities.has_text_embedding

    @has_text_embedding.setter
    def has_text_embedding(self, value: bool) -> None:
        self._capabilities.has_text_embedding = value

    @property
    def has_fast_model(self) -> bool:
        """由心跳维护的运行能力。"""
        return self._capabilities.has_fast_model

    @has_fast_model.setter
    def has_fast_model(self, value: bool) -> None:
        self._capabilities.has_fast_model = value

    @property
    def has_memory_reranker(self) -> bool:
        """由心跳维护的运行能力。"""
        return self._capabilities.has_memory_reranker

    @has_memory_reranker.setter
    def has_memory_reranker(self, value: bool) -> None:
        self._capabilities.has_memory_reranker = value

    @property
    def knowledge_space(self) -> str | None:
        """由心跳维护的运行能力。"""
        return self._capabilities.knowledge_space

    @knowledge_space.setter
    def knowledge_space(self, value: str | None) -> None:
        self._capabilities.knowledge_space = value

    @property
    def qq_actions_enabled(self) -> bool:
        """由心跳维护的运行能力。"""
        return self._capabilities.qq_actions_enabled

    @qq_actions_enabled.setter
    def qq_actions_enabled(self, value: bool) -> None:
        self._capabilities.qq_actions_enabled = value

    @property
    def qzone(self) -> QzonePlatform | None:
        """由心跳维护的运行能力。"""
        return self._capabilities.qzone

    @qzone.setter
    def qzone(self, value: QzonePlatform | None) -> None:
        self._capabilities.qzone = value

    @property
    def impression_allowed(self) -> Callable[[], bool]:
        """由心跳维护的运行能力。"""
        return self._capabilities.impression_allowed

    @impression_allowed.setter
    def impression_allowed(self, value: Callable[[], bool]) -> None:
        self._capabilities.impression_allowed = value

    @property
    def expression_recall(self) -> ExpressionRecall | None:
        """由心跳维护的运行能力。"""
        return self._capabilities.expression_recall

    @expression_recall.setter
    def expression_recall(self, value: ExpressionRecall | None) -> None:
        self._capabilities.expression_recall = value

    async def _think(
        self,
        job: _ReplyJob,
        register_judgment: Callable[["_PendingJudgment"], None] | None = None,
    ) -> _ThoughtOutcome:
        """普通回复和到期回看共用单轮时限；外部取消不冒充超时（D148）。"""
        judge = self._judge
        if (
            register_judgment is not None
            and job.has_inbound_source
            and not job.subagent_callback_text
            and not (job.round_trace and job.round_trace.is_timed_recheck)
            and judge is not None
            and judge.enabled
            and judge_allowed(job.strategy.effective_tier)
        ):
            instruction = build_judgment_instruction(
                judge.context_messages,
                judge.state_context_enabled and not self._config.roleplay_mode,
                multiple_senders=job.target_builder is not None,
            )
            job = replace(job, judgment_instruction=instruction)
        else:
            register_judgment = None
        token = CURRENT_TRACE.set(job.round_trace)
        job.media_wait.bound(self._config.thought_deadline_seconds)
        deadline = asyncio.timeout(self._config.thought_deadline_seconds or None)
        try:
            try:
                async with deadline:
                    outcome = await self._generate_reply(job, register_judgment)
            except TimeoutError:
                if not deadline.expired():
                    raise
            else:
                if not deadline.expired():
                    return outcome
            return _ThoughtOutcome(timed_out=True)
        finally:
            CURRENT_TRACE.reset(token)

    async def _generate_reply(
        self,
        job: _ReplyJob,
        register_judgment: Callable[["_PendingJudgment"], None] | None,
    ) -> _ThoughtOutcome:
        """一次性回合持有按需选图任务，取消时一并收回。"""
        self.recall.begin_turn()
        if self.recall.images and not job.subagent_callback_text:
            self.recall.images.start(job)
            if job.round_trace and job.round_trace.timing:
                job.round_trace.timing.image_recall = self.recall.status
        async with AsyncExitStack() as cleanup:
            try:
                return await self._generate_reply_in_scope(job, register_judgment, cleanup)
            except asyncio.CancelledError:
                self.recall.status.phase = "本轮规划已中止"
                if self.recall.status.image_status == "waiting":
                    self.recall.status.image_status = "cancelled"
                raise

    async def _generate_reply_in_scope(
        self,
        job: _ReplyJob,
        register_judgment: Callable[["_PendingJudgment"], None] | None,
        cleanup: AsyncExitStack,
    ) -> _ThoughtOutcome:
        """Plan and generate the reply against the same start-of-turn snapshot (D400)."""
        originals = job.messages
        with _time_phase(job, "context_ms"):
            revision = job.original_revision()
            if job.round_trace is not None:
                job.round_trace.working_revision = revision
                job.round_trace.history_stamp = job.history_stamp
            if revision is not None and revision != await self.context.working_revision():
                return _ThoughtOutcome(declined=True)
            if job.target_candidates:
                if len(await self.context.available_candidates(job.target_candidates)) != len(
                    job.target_candidates
                ):
                    return _ThoughtOutcome(declined=True)
                known = {
                    row.metadata["inbox_message_id"]
                    for row in (*job.history, *job.messages)
                    if "inbox_message_id" in row.metadata
                }
                job = replace(
                    job,
                    messages=tuple(
                        await asyncio.to_thread(
                            self.chat_history.referenced_records, job.messages, known
                        )
                    ),
                )
            collecting: asyncio.Task[VisionInventory] | None = None
            prefetch: (
                asyncio.Task[
                    tuple[VisionInventory, VisionSelection, Perception | None, frozenset[Location]]
                ]
                | None
            ) = None
            stickers: StickerSelection | None = None
            if (
                self.vision_organs
                and self.vision.enabled
                and self.vision.max_images_per_request
                and job.history_route
                and self.platform_history
                and self.inbox_store
                and self.inbox_media.read
            ):
                if job.history_route.platform == "qq":
                    stickers = StickerSelection(self.inbox_media)
                inventory = VisionInventory(
                    self.vision,
                    self.inbox_store,
                    self.inbox_media.read,
                    self.platform_history.permits,
                    job.history_route,
                    stickers,
                )
                cleanup.callback(inventory.release)
                collecting = asyncio.create_task(
                    collect_vision_inventory(
                        self.vision,
                        self.inbox_store,
                        self.inbox_media.read,
                        self.platform_history.permits,
                        job.history_route,
                        job.history_visibility,
                        job.messages,
                        job.media_sources,
                        job.image_history,
                        stickers=stickers,
                        inventory=inventory,
                    ),
                    name="conversation-vision-inventory",
                )
                if self._config.plan_organ in self.vision_organs:

                    async def select_initial() -> tuple[
                        VisionInventory, VisionSelection, Perception | None, frozenset[Location]
                    ]:
                        selected_inventory = await collecting
                        visible = {
                            row.metadata.get("inbox_message_id") for row in job.window_records()
                        }
                        opening = set(visible)
                        earlier = {
                            identifier
                            for record in job.image_history
                            if not (job.viewport and job.viewport.scrolled)
                            and type(identifier := record.metadata.get("inbox_message_id")) is int
                            and identifier not in opening | selected_inventory.current
                            and identifier in selected_inventory.sources
                        }
                        allowed = frozenset(
                            slot.location
                            for slot in selected_inventory.slots
                            if slot.inbox_id in visible or slot.inbox_id in earlier
                        )
                        single = (
                            next(iter(job.reply_targets.values()))
                            if len(job.reply_targets) == 1
                            else None
                        )
                        target = single.perception if single and single.handle > 0 else None
                        selection = await prepare_vision_selection(
                            selected_inventory,
                            selected_inventory.priorities(target=target),
                            VisionSelectionLimits(
                                self.vision.max_images_per_request,
                                self.vision.high_detail_images_per_request,
                            ),
                            allowed=allowed,
                        )
                        return selected_inventory, selection, target, allowed

                    prefetch = asyncio.create_task(
                        select_initial(), name="conversation-vision-prefetch"
                    )
            try:
                if job.media_sources:
                    messages = await self.inbox_media.enrich(
                        job.messages,
                        job.media_sources,
                        job.strategy.model_preference,
                        deferred=job.deferred_images,
                        sticker_reads=stickers.reads if stickers is not None else None,
                    )
                    job = replace(job, messages=messages)
                if stickers is not None:
                    stickers.enriched.set()
                direct_vision: set[tuple[int, int]] = set()
                if collecting is not None:
                    inventory = await collecting
                    target = None
                    selection = None
                    allowed = frozenset()
                    if prefetch is not None:
                        inventory, selection, target, allowed = await prefetch
                    job = replace(
                        job,
                        vision_inventory=inventory,
                        vision_target=target,
                        vision_selection=selection,
                        vision_selection_target=target,
                        vision_selection_allowed=allowed,
                    )
                    if selection is not None:
                        priorities = inventory.priorities(target=target)
                        ranked = rank_vision_slots(
                            inventory.slots,
                            target=priorities.target,
                            references=priorities.references,
                            explicit=priorities.explicit,
                        )
                        # Preserve the ordinary-only exclusion for similar-caption work.
                        ordinary = [slot.location for slot in ranked if slot.kind == "image"]
                        direct_vision.update(ordinary[: self.vision.max_images_per_request])
                if (
                    job.history_route
                    and self.platform_history
                    and self.platform_history.permits(job.history_route)
                ):
                    records = await self.inbox_media.cached_descriptions(
                        (*job.history, *job.messages),
                        job.history_route,
                    )
                    # A sticker displacing an ordinary image must not trigger an extra embedding.
                    records = await self.inbox_media.recall_earlier_images(
                        records,
                        job.history_route,
                        job.strategy.model_preference,
                        direct_vision=direct_vision,
                    )
                    if self.platform_history.permits(job.history_route):
                        history = records[: len(job.history)]
                        if job.vision_inventory:
                            sources = job.vision_inventory.sources
                            history = tuple(
                                with_image_placeholders([row], [source])[0]
                                if (source := sources.get(row.metadata.get("inbox_message_id", 0)))
                                else row
                                for row in history
                            )
                        job = replace(
                            job,
                            history=history,
                            messages=with_image_placeholders(
                                records[len(job.history) :], job.media_sources
                            ),
                        )
                if job.images_ready is not None:
                    job = replace(job, image_ticket=job.images_ready())
                if job.viewport_page is not None:
                    page = sync_viewport_page(job.viewport_page, (*job.history, *job.messages))
                    job = replace(job, viewport_page=page)
                    if job.viewport_render is not None:
                        assert job.viewport is not None
                        tools = self.planning.current_tools(job, lobby=False)
                        job.viewport.snapshot = job.viewport_render(
                            page, job.navigation_title, tools
                        )
                        job.viewport.page = page
                recall = _RoundRecall()
                if self.recall.images:
                    recall.remembered = self.recall.images.remembered(job)
                for source in job.subagent_sources:
                    recall.include(source)
                if not job.subagent_callback_text:
                    with _time_phase(job, "memory_recall_ms"):
                        recall.heuristic = await self.recall._heuristic_for_plan(job, originals)
            except BaseException:
                if prefetch is not None and not prefetch.done():
                    prefetch.cancel()
                    with suppress(asyncio.CancelledError):
                        await prefetch
                if collecting is not None and not collecting.done():
                    collecting.cancel()
                    with suppress(asyncio.CancelledError):
                        await collecting
                raise
        try:
            with _time_phase(job, "planner_ms"):
                plan, recalled = await self.planning._plan(job, recall)
            if job.planner_run is not None and job.planner_run.restart_requested:
                return _ThoughtOutcome(declined=True)
            if job.round_trace is not None and plan is not None:
                job.round_trace.suggestion = SuggestionSnapshot.from_plan(plan)
            if (
                register_judgment is not None
                and job.target_builder is None
                and plan is not None
                and plan.navigation is None
                and plan.lobby_action is None
            ):
                register_judgment(_PendingJudgment.from_plan(job, plan))
            plan = _require_conflict_reply(job, plan)
            outcome = (
                await self._reply_with_review(job, plan, recall, recalled)
                if plan is not None and plan.should_reply
                else _ThoughtOutcome(plan=plan, declined=True)
            )
        except _SummaryRecallChangedError as error:
            self.recall.status.phase = "来源已变化，本轮已中止"
            if job.round_trace is not None:
                job.round_trace.actions[:] = [
                    action
                    if action.action != "reply" or action.status != "completed"
                    else PlannerAction("reply", "rejected", str(error))
                    for action in job.round_trace.actions
                ]
            return _ThoughtOutcome(declined=True, effects=job.effects, source_rejection=str(error))
        except CallRejectedError as rejection:
            return _ThoughtOutcome(notice=f"没能调用模型，这次没有回复：{rejection.reason}")
        if (
            register_judgment is not None
            and job.target_builder is not None
            and outcome.plan is not None
            and outcome.target_record_id is not None
            and (outcome.response or outcome.emoji or outcome.qq_action)
        ):
            register_judgment(_PendingJudgment.from_plan(job, outcome.plan))
        return replace(
            outcome,
            reference_plan=outcome.reference_plan or plan,
            effects=outcome.effects or job.effects,
            selected_recall=outcome.selected_recall or recall.for_adoption(job),
        )

    async def _reply_with_review(
        self,
        job: _ReplyJob,
        plan: Plan,
        recall: _RoundRecall,
        recalled: _Recalled | None,
    ) -> _ThoughtOutcome:
        """把有效的驳回理由交给规划器重审一次。"""

        async def finish(result: _ThoughtOutcome) -> _ThoughtOutcome:
            if result.response is None:
                return result
            result = await self._finish_reply(job, result, result.response)
            if result.response is None:
                _trace_action(job, PlannerAction("replyer", "failed", "没有可发送的正文"))
            else:
                _trace_action(job, PlannerAction("replyer", "completed", "已生成正文，等待投递"))
            return result

        async def reply(
            decision: Plan, memory: _Recalled | None, *, allow_review: bool = True
        ) -> _ThoughtOutcome:
            with _time_phase(job, "context_ms"):
                selected = await self.context._targeted_job(job, decision)
            if selected is None:
                _trace_action(job, PlannerAction("reply", "rejected", "回复对象已失效"))
                return _ThoughtOutcome(declined=True)
            action = None
            quote_source = await asyncio.to_thread(self.delivery.quote_decision, selected, decision)
            if decision.mention_target or decision.mention_user_id is not None:
                heard = job.reply_targets.get(decision.target_record_id or 0)
                action = self.delivery._qq_mention(job, decision, heard)
                if action is None:
                    _trace_action(
                        job, PlannerAction("reply", "rejected", "动作没有获准的原件、成员或素材")
                    )
                    return _ThoughtOutcome(declined=True)
            if decision.reply_mode != "text":
                heard = job.reply_targets.get(decision.target_record_id or 0)
                result = await self.delivery._play_reply(selected, decision, heard)
                return await finish(replace(result, target_record_id=decision.target_record_id))
            target_recall = recall
            if job.target_builder is not None:
                target_recall = replace(
                    recall, automatic=None, seen=list(recall.seen), jargon=recall.jargon.copy()
                )
                words = heuristic_keywords(selected.messages)
                if (
                    words
                    and self._can_recall()
                    and (
                        self._memory_config.heuristic_recall_enabled
                        or _self_recall(selected.messages[-1].content)
                    )
                ):
                    hits = await self.recall._retrieve(
                        selected, words, self._memory_config.heuristic_max_results
                    )
                    if memories := HeuristicRecallPayload.from_search(hits).memories:
                        target_recall.automatic = words, memories
            with _time_phase(selected, "replyer_ms"):
                result = await self.delivery._reply(
                    selected, decision, target_recall, memory, allow_review=allow_review
                )
            if result.response is not None:
                result = replace(
                    result,
                    # A mixed batch adds reply-only evidence to its selected target's copy.
                    selected_recall=target_recall.for_adoption(selected),
                    quote_source=quote_source,
                    quote_mode=decision.quote_mode,
                    inbox_message_id=(
                        selected.messages[-1].metadata.get("inbox_message_id")
                        if selected.messages
                        else None
                    ),
                )
            result = replace(
                result,
                effects=selected.effects,
                expression=selected.expression,
                target_record_id=decision.target_record_id,
                qq_action=action if result.response is not None else None,
            )
            # D532 needs both the selected target and the final, cleaned text.
            result = await finish(result)
            return replace(
                result,
                after_text_selection=self.delivery._choose_after_text(
                    selected, decision, result, action
                ),
            )

        decision = plan
        outcome = await reply(decision, recalled)
        started = self._clock.now()
        for veto in range(1, self._config.reply_review_max_vetoes + 1):
            if outcome.review_reason is None:
                break
            if not outcome.review_reason:
                _trace_action(job, PlannerAction("replyer", "rejected", "驳回格式无效，不发言"))
                return _ThoughtOutcome(declined=True, reference_plan=decision)
            if (
                self._clock.now() - started
            ).total_seconds() > self._config.reply_review_window_seconds:
                return _ThoughtOutcome(declined=True, reference_plan=decision)
            _trace_action(job, PlannerAction("replyer", "rejected", "回复器要求重新审视"))
            _trace_action(job, PlannerAction("review", "requested", "重新判断是否需要回复"))
            reason = "请重新判断本批应回应哪句。" if job.target_builder else outcome.review_reason
            if veto >= self._config.reply_review_escalate_at:
                reason = "本轮已连续驳回，请收敛到有客观依据的最简答复或选择结束。" + reason
            try:
                with _time_phase(job, "planner_ms"):
                    revised, recalled = await self.planning._plan(
                        job, recall, review_reason=reason, reviewed_monologue=decision.monologue
                    )
            except CallRejectedError:
                return _ThoughtOutcome(declined=True, reference_plan=decision)
            if job.round_trace is not None and revised is not None:
                job.round_trace.suggestion = SuggestionSnapshot.from_plan(revised)
            revised = _require_conflict_reply(job, revised)
            if revised is None or not revised.should_reply:
                return _ThoughtOutcome(declined=True, plan=revised, reference_plan=revised)
            decision = revised
            outcome = await reply(
                decision, recalled, allow_review=veto < self._config.reply_review_max_vetoes
            )
        if outcome.review_reason is not None:
            _trace_action(job, PlannerAction("replyer", "rejected", "再审已达上限，不发言"))
            return _ThoughtOutcome(declined=True, reference_plan=decision)
        if decision is plan:
            return outcome
        return replace(outcome, reference_plan=decision)
