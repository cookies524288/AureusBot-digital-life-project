"""回复生成、分段和非文本投递材料。"""

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta, tzinfo
from functools import partial
from hashlib import sha256
from uuid import uuid4

from aureus.common import (
    AttentionDriftConfig,
    Clock,
    HeartbeatConfig,
    MemoryConfig,
    StyleGuardConfig,
)
from aureus.common.config import SpeechRulesConfig
from aureus.heartbeat.chat_play import followup_emotion, group_repeat
from aureus.heartbeat.chat_plugins import ChatPluginTools
from aureus.heartbeat.context import (
    build_attention_drift_block,
    build_reply_request,
)
from aureus.heartbeat.conversation_context import ConversationContext
from aureus.heartbeat.conversation_deps import ConversationCapabilities, OrganCall
from aureus.heartbeat.conversation_feedback import ConversationFeedback
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_round import (
    _MAX_REVIEW_REASON_CHARS,
    _REVIEW_SENTINEL_PREFIX,
    _Heard,
    _Recalled,
    _ReplyJob,
    _RoundRecall,
    _ThoughtOutcome,
    _time_phase,
    _trace_action,
)
from aureus.heartbeat.emoji_followups import StartSelection
from aureus.heartbeat.emoji_selection import EMOJI_CONTEXT_LIMIT, EmojiSelector
from aureus.heartbeat.events import (
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.people_context import (
    format_people_context_group,
)
from aureus.heartbeat.perception import (
    QQChatAction,
    TrustLevel,
)
from aureus.heartbeat.planner_tools import (
    PlannerAction,
)
from aureus.heartbeat.planning import (
    EmojiIntent,
    Plan,
    clean_text,
)
from aureus.heartbeat.quote_distance import should_quote
from aureus.heartbeat.recall import (
    MAX_RECALL_CHARS,
    format_recall_hits,
    merge_recall_results,
)
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_segments import ReplyDraft, prepare_reply, strip_terminal_period
from aureus.heartbeat.speech_rules import (
    FACT_BOUNDARY,
    fact_anomaly,
    speech_rule_group,
    speech_rules_text,
)
from aureus.heartbeat.style_guard import apply_style_guard
from aureus.memory import (
    EmojiStore,
    MemoryHit,
)
from aureus.organs import (
    CallPurpose,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.safety import (
    CallRejectedError,
)
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
)

logger = logging.getLogger(__name__)


class ConversationDelivery:
    """回复生成、分段和非文本投递材料。"""

    def __init__(
        self,
        *,
        attention_drift: AttentionDriftConfig,
        call: OrganCall,
        clock: Clock,
        config: HeartbeatConfig,
        emoji_store: EmojiStore | None,
        memory_config: MemoryConfig,
        speech_rules: SpeechRulesConfig,
        style_guard: StyleGuardConfig,
        timeline: TimelineDatabase,
        timezone: tzinfo | None,
        chat_plugins: ChatPluginTools | None,
        emoji_selector: EmojiSelector | None,
        inbox_media: InboxMedia,
        inbox_store: InboxStore | None,
        context: ConversationContext,
        feedback: ConversationFeedback,
        recall: ConversationRecall,
        capabilities: ConversationCapabilities,
    ) -> None:
        self._attention_drift = attention_drift
        self._call = call
        self._clock = clock
        self._config = config
        self._emoji_store = emoji_store
        self._memory_config = memory_config
        self._speech_rules = speech_rules
        self._style_guard = style_guard
        self._timeline = timeline
        self._timezone = timezone
        self.chat_plugins = chat_plugins
        self.emoji_selector = emoji_selector
        self.inbox_media = inbox_media
        self.inbox_store = inbox_store
        self._context = context
        self._feedback = feedback
        self._recall = recall
        self._capabilities = capabilities

    def quote_decision(self, job: _ReplyJob, plan: Plan) -> bool:
        """只给文字首段计算自动引用；目标失效仍由原有 source_available 拦截。"""
        if plan.reply_mode != "text" or not job.messages:
            return False
        return should_quote(
            plan.quote_mode,
            job.quote_distance(job.messages[-1], now=self._clock.now()),
            can_quote=job.can_quote,
            enabled=self._config.quote_auto_enabled,
            threshold=self._config.quote_distance_threshold,
            max_age=self._config.quote_max_age_seconds,
        )

    def _qq_action(self, job: _ReplyJob, plan: Plan, heard: _Heard | None) -> QQChatAction | None:
        intent, key, store = plan.qq_action, job.history_route, self.inbox_store
        if (
            not intent
            or not key
            or not heard
            or not store
            or not self._context._route_allowed(key)
            or key.temporary_group_id
        ):
            return None
        source = heard.perception
        if (
            not source.route
            or source.trust is TrustLevel.UNVERIFIED
            or source.sender_id == key.account_id
        ):
            return None
        if intent.kind == "face":
            return QQChatAction("face", emoji_id=intent.emoji_id)
        if intent.kind == "send_asset":
            chat = self.chat_plugins
            if (
                chat
                and not source.has_shared_content
                and chat.config.chat_assets_enabled
                and chat.assets
                and intent.name in chat.assets(key)
            ):
                return QQChatAction("send_asset", target_id=intent.name)
            return None
        identifier = source.route.message_id
        if intent.source == "quoted":
            identifier = source.quoted_message_id or ""
        elif intent.source == "history":
            identifier = (
                job.round_trace.action_history.get(intent.history_record_id or 0, "")
                if job.round_trace
                else ""
            )
        received_poke = intent.source == "selected" and any(
            part.kind == "poke" and part.target_account_id == key.account_id
            for part in source.components
        )
        if received_poke and intent.kind == "poke":
            return QQChatAction("poke", source.sender_id)
        original = store.find_platform_message(key, identifier)
        if (
            original is None
            or original.perception.visibility is not source.visibility
            or original.perception.trust is TrustLevel.UNVERIFIED
        ):
            return None
        if intent.kind in ("at", "poke"):
            if (
                key.kind == "group"
                and original.direction == "incoming"
                and original.perception.sender_id != key.account_id
            ):
                return QQChatAction(
                    intent.kind, original.perception.sender_id, source_message_id=identifier
                )
        elif intent.kind == "react":
            return QQChatAction("react", identifier, intent.emoji_id)
        elif (
            intent.kind == "recall"
            and original.direction == "outgoing"
            and original.perception.sender_id == key.account_id
        ):
            return QQChatAction("recall", identifier)
        elif intent.kind == "resend_image":
            indices = [
                index
                for index, attachment in enumerate(original.perception.attachments)
                if attachment.kind == "image"
            ]
            if intent.image_number <= len(indices):
                return QQChatAction(
                    "resend_image", identifier, attachment_index=indices[intent.image_number - 1]
                )
        return None

    async def _play_reply(
        self, job: _ReplyJob, plan: Plan, heard: _Heard | None
    ) -> _ThoughtOutcome:
        quiet = _ThoughtOutcome(declined=True)
        if heard is None or not self._context.source_available(heard) or job.history_route is None:
            return quiet
        key, perception = job.history_route, heard.perception
        if perception.sender_id == key.account_id or self.emoji_selector is None:
            return quiet
        if plan.reply_mode in ("repeat", "sticker_duel"):
            if (
                key.kind != "group"
                or not self._config.qq_emoji_play_enabled
                or self.inbox_store is None
            ):
                return quiet
            route = {
                "channel": key.platform,
                "account_id": key.account_id,
                "message_type": key.kind,
                "recipient_id": key.recipient_id,
                "chat_play": True,
            }
            if await self._timeline.async_query(
                TimelineQuery(
                    event_type=EVENT_REPLY_DELIVERED,
                    metadata=route,
                    since_time=self._clock.now() - timedelta(minutes=2),
                    limit=1,
                )
            ):
                return quiet
            if not perception.route or not (
                row := self.inbox_store.find_platform_message(key, perception.route.message_id)
            ):
                return quiet
            if plan.reply_mode == "repeat":
                repeat = group_repeat(self.inbox_store, row)
                if repeat is None:
                    return quiet
                kind, value = repeat
                if kind == "face":
                    return _ThoughtOutcome(
                        plan=plan, qq_action=QQChatAction("face", emoji_id=value)
                    )
                if kind == "text":
                    segment = value if "<!>" in value else strip_terminal_period(value)
                    return _ThoughtOutcome(
                        plan=plan,
                        response=OrganResponse("planner", value),
                        reply_segments=(segment,),
                    )
                if self.inbox_media.read is not None and self._emoji_store is not None:
                    media = await self.inbox_media.read(perception, perception.attachments[0])
                    if media is not None:
                        digest = sha256(media[0]).hexdigest()
                        if (
                            await asyncio.to_thread(self._emoji_store.read_sendable, digest)
                            is not None
                        ):
                            return _ThoughtOutcome(plan=plan, emoji=EmojiReplyPart(digest))
                return quiet
            attachment = next(
                (item for item in perception.attachments if item.kind == "image" and item.is_emoji),
                None,
            )
            if attachment is None or self.inbox_media.read is None:
                return quiet
            media = await self.inbox_media.read(perception, attachment)
            if media is None or not self._context.source_available(heard):
                return quiet
            image_query = (media[0], media[1])
        else:
            image_query = None
        selection = self._start_emoji_selection(
            job,
            replace(plan, emoji=plan.emoji or EmojiIntent(plan.monologue or plan.intent)),
            image_query=image_query,
        )
        emoji = await selection if selection is not None else None
        return _ThoughtOutcome(plan=plan, emoji=emoji) if emoji is not None else quiet

    def _fact_boundary(self, job: _ReplyJob) -> bool:
        return self._config.fact_boundary_guard_enabled and (
            job.viewer_is_user
            or (job.history_route is not None and job.history_route.kind == "private")
        )

    async def _finish_reply(
        self, job: _ReplyJob, outcome: _ThoughtOutcome, response: OrganResponse
    ) -> _ThoughtOutcome:
        """再审通过后才整理实际发言；快速模型只看到要分段的文字。"""
        emoji_task = outcome.emoji_task
        try:
            with _time_phase(job, "split_ms"):
                explicit = self._config.reply_split_mode == "explicit"
                rules = speech_rule_group(self._speech_rules, job.language_scope_key)
                guarded = apply_style_guard(
                    response.suggestion,
                    self._style_guard,
                    casual=(rules is None or rules.casual)
                    and not any("```" in message.content for message in job.messages),
                    on_hit=lambda rule: logger.info("出站语气规则命中：%s", rule),
                )
                if guarded.blocked:
                    return replace(outcome, response=None, notice="出站语气守卫取消了这次回复。")
                if self._fact_boundary(job) and (anomaly := fact_anomaly(guarded.text)):
                    logger.info("私聊事实边界疑似异常：%s", anomaly)
                draft = prepare_reply(guarded.text, explicit=explicit)
                if not draft.sections:
                    return replace(
                        outcome, response=None, notice="模型返回了空回复，这次没有回复。"
                    )
                text = draft.text.strip()
                if (
                    not self._config.split_reply_enabled
                    or len(text) <= self._config.short_reply_skip_split_max_chars
                ):
                    sections = (text,)
                elif explicit:
                    sections = draft.explicit_segments(self._config.max_reply_messages)
                else:
                    suggestion = (
                        await self._suggest_reply_splits(job, draft)
                        if self._capabilities.has_fast_model
                        else None
                    )
                    sections = draft.segments(
                        suggestion,
                        max_messages=self._config.max_reply_messages,
                        min_chars=self._config.min_message_chars,
                    )
            if not sections:
                return replace(outcome, response=None, notice="模型返回了空回复，这次没有回复。")
            if "<!>" not in response.suggestion:
                sections = tuple(strip_terminal_period(section) for section in sections)
            later = None
            if (
                emoji_task is not None
                and not emoji_task.done()
                and any("inbox_message_id" in message.metadata for message in job.messages)
            ):
                if self._config.qq_emoji_followup_enabled:
                    later, emoji_task = emoji_task, None
                    if job.round_trace is not None:
                        job.round_trace.sticker_selection = later
                emoji = None
            else:
                emoji = await self._await_emoji_selection(emoji_task)
            return replace(
                outcome,
                response=replace(response, suggestion=text),
                reply_segments=sections,
                emoji=emoji,
                emoji_task=later,
            )
        finally:
            await self._stop_emoji_selection(emoji_task)

    def _choose_after_text(
        self, job: _ReplyJob, plan: Plan, outcome: _ThoughtOutcome, action: QQChatAction | None
    ) -> StartSelection | None:
        if (
            outcome.response is None
            or action is not None
            or plan.emoji is not None
            or outcome.emoji_task is not None
            or not self._config.qq_emoji_selection_enabled
            or not self._config.qq_emoji_followup_enabled
            or job.emoji_history is None
            or "inbox_message_id" not in job.messages[-1].metadata
        ):
            return None
        text = outcome.response.suggestion
        mood = followup_emotion(text) or "与正文语气自然衔接"
        return partial(
            self._start_emoji_selection,
            job,
            replace(plan, emoji=EmojiIntent(mood)),
            reply_text=text,
            tag_threshold=self._config.qq_emoji_followup_threshold,
        )

    def _start_emoji_selection(
        self,
        job: _ReplyJob,
        plan: Plan,
        *,
        image_query: tuple[bytes, str] | None = None,
        reply_text: str = "",
        tag_threshold: float | None = None,
    ) -> asyncio.Task[EmojiReplyPart | None] | None:
        """在回复器出发前启动表情选择，和回复器同时跑（D117，修订 D48 第 2 条）。"""
        if self.emoji_selector is None or job.emoji_history is None or plan.emoji is None:
            return None
        history = [*job.emoji_history, *job.messages]
        if reply_text:
            history.append(
                job.messages[-1].model_copy(
                    update={"content": reply_text, "actor_type": ActorType.ME}
                )
            )
        return asyncio.create_task(
            self.emoji_selector.select(
                plan.emoji,
                history[-EMOJI_CONTEXT_LIMIT:],
                job.user_name,
                job.strategy.model_preference,
                has_embedding=self._capabilities.has_text_embedding,
                image_query=image_query,
                tag_threshold=tag_threshold,
            ),
            name="aureus-emoji-selection",
        )

    async def _await_emoji_selection(
        self, task: asyncio.Task[EmojiReplyPart | None] | None
    ) -> EmojiReplyPart | None:
        """正文就绪后最多再等一个宽限时间；超时就取消表情任务，只发文字（D117）。"""
        if task is None:
            return None
        done, _ = await asyncio.wait({task}, timeout=self._config.emoji_selection_grace_seconds)
        if task in done:
            try:
                return task.result()
            except Exception:
                logger.exception("选择表情时出错，这次只发文字")
                return None
        await self._stop_emoji_selection(task)
        return None

    @staticmethod
    async def _stop_emoji_selection(
        task: asyncio.Task[EmojiReplyPart | None] | None,
    ) -> None:
        """取消表情任务并等它真正结束，避免残留任务在返回后写状态（D117）。"""
        if task is None:
            return
        if task.done():
            with contextlib.suppress(asyncio.CancelledError, Exception):
                task.result()
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    async def _suggest_reply_splits(self, job: _ReplyJob, draft: ReplyDraft) -> str | None:
        try:
            response = await self._call(
                OrganRequest(
                    "fast_model",
                    draft.prompt(),
                    context={"task": "reply_segments"},
                    model_preference=job.strategy.model_preference,
                )
            )
        except (CallRejectedError, OrganCallError, ValueError) as failure:
            logger.warning("快速模型未能建议切点，按文字分段：%s", failure)
            return None
        return response.suggestion

    async def _reply(
        self,
        job: _ReplyJob,
        plan: Plan,
        recall: _RoundRecall,
        recalled: _Recalled | None,
        *,
        allow_review: bool = True,
    ) -> _ThoughtOutcome:
        """让回复器按明确的发言规划写成发言或通过内部标记驳回（D103）。"""
        strategy = job.strategy
        await self._recall._require_current_recall(job, recall)
        length = (
            plan.length.capped_at(strategy.length_limit)
            if plan.length is not None
            else strategy.length_limit
        )
        sentinel = _REVIEW_SENTINEL_PREFIX + uuid4().hex if allow_review else ""
        recall_text = ""
        keywords: tuple[str, ...] = ()
        hits: Sequence[MemoryHit] = ()
        if recalled is not None:
            keywords, explicit = merge_recall_results(recalled)
            recall_text, hits = format_recall_hits(
                keywords,
                explicit,
                self._timezone,
                max_chars=self._memory_config.max_recall_chars,
            )
        elif recall.automatic is not None:
            keywords, candidates = recall.automatic
            recall_text, hits = format_recall_hits(
                keywords, candidates, self._timezone, heuristic=True
            )
        used_jargon: list[str] = []
        used_expressions: list[str] = []
        request = replace(
            build_reply_request(
                self._config.reply_organ,
                job.history,
                job.messages,
                job.user_name,
                self._timezone,
                system_context="\n\n".join(
                    filter(
                        None,
                        (
                            job.replyer_context,
                            job.social_context,
                            job.session_context,
                            FACT_BOUNDARY if self._fact_boundary(job) else "",
                            speech_rules_text(
                                speech_rule_group(self._speech_rules, job.language_scope_key)
                            ),
                        ),
                    )
                ),
                attention_drift=build_attention_drift_block(self._attention_drift),
                working_context=job.working_context,
                inner_monologue=self._feedback._monologue_reference(plan),
                intent="" if plan.monologue else plan.intent,
                plan_reason="" if plan.monologue else plan.reason,
                addressed_to_me=plan.addressed_to_me,
                review_sentinel=sentinel,
                with_splits=self._config.split_reply_enabled,
                length=length,
                recall=recall_text,
                jargon=await self._recall._jargon_reference(job, used_jargon),
                expressions=await self._recall._expression_reference(
                    job, plan, recall, used_expressions
                ),
                people_context=(
                    format_people_context_group(
                        job.people_history,
                        job.person_id,
                        MAX_RECALL_CHARS - len(recall_text) - (2 if recall_text else 0),
                    )
                    if job.person_id is not None and job.people_history is not None
                    else ""
                ),
            ),
            context={"task": "reply", "in_reply_to": [record.id for record in job.messages]},
            purpose=CallPurpose.USER_REPLY,
            model_preference=job.strategy.model_preference,
        )
        await self._recall._require_current_recall(job, recall)
        emoji_task = self._start_emoji_selection(job, plan)
        handed_off = False
        try:
            try:
                response = await self._call(await self._context._with_vision(job, request))
            except CallRejectedError as rejection:
                _trace_action(job, PlannerAction("replyer", "rejected", "安全网关拒绝生成回复"))
                return _ThoughtOutcome(notice=f"没能调用模型，这次没有回复：{rejection.reason}")
            except OrganCallError as failure:
                _trace_action(job, PlannerAction("replyer", "failed", "回复器调用失败"))
                if failure.attempts:
                    await self._feedback._record_reply_language(used_jargon, used_expressions)
                return _ThoughtOutcome(notice=f"模型调用失败，这次没有回复。{failure}")
            except Exception as error:
                _trace_action(job, PlannerAction("replyer", "failed", "回复器调用失败"))
                # 为什么捕获所有异常：后台任务里的异常没人接住，用户只会看到它一直不说话。
                logger.exception("调用器官 %s 时出错", request.organ_id)
                return _ThoughtOutcome(
                    notice=f"调用模型时出错（{type(error).__name__}），这次没有回复，详情见日志。"
                )
            await self._feedback._record_reply_language(used_jargon, used_expressions)
            await self._recall._require_current_recall(job, recall)
            if self._capabilities.expression_recall is not None:
                self._capabilities.expression_recall.backfill(job.language_scope_key)
            text = response.suggestion.strip()
            if not text:
                _trace_action(job, PlannerAction("replyer", "failed", "没有可发送的正文"))
                return _ThoughtOutcome(notice="模型返回了空回复，这次没有回复。")
            if _REVIEW_SENTINEL_PREFIX in text or "{sentinel}" in text:
                opening, closing = f"<{sentinel}>", f"</{sentinel}>"
                reason = ""
                if sentinel and text.startswith(opening) and text.endswith(closing):
                    body = text[len(opening) : -len(closing)].removesuffix("\\")
                    if _REVIEW_SENTINEL_PREFIX not in body and "{sentinel}" not in body:
                        reason = clean_text(body, _MAX_REVIEW_REASON_CHARS)
                return _ThoughtOutcome(review_reason=reason)
            handed_off = True
            return _ThoughtOutcome(
                response=response,
                plan=plan,
                recall_keywords=keywords,
                recall_record_ids=tuple(hit.record_id for hit in hits if hit.record_id is not None),
                recall_source_keys=tuple(
                    hit.source.encode() for hit in hits if hit.source is not None
                ),
                recall_feedback_refs=(
                    tuple(
                        f"source:{hit.source.encode()}"
                        if hit.source is not None
                        else f"timeline:{hit.record_id}"
                        for hit in hits
                        if hit.source is not None or hit.record_id is not None
                    )
                    if self._memory_config.recall_feedback_enabled
                    else ()
                ),
                emoji_task=emoji_task,
            )
        finally:
            if not handed_off:
                await self._stop_emoji_selection(emoji_task)
