"""准备回复材料，校验会话来源和可见范围。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING

from aureus.agenda.findings import FindingStore
from aureus.agenda.interests import InterestStore
from aureus.attention import WorkingMemory
from aureus.attention.experience import WorkingRevision
from aureus.attention.focus_memory import FocusMemory
from aureus.body import Body, BodyReading
from aureus.common import PeopleConfig, VisionConfig
from aureus.common.time_format import format_local_time
from aureus.heartbeat import conversation_identity, interest_changes
from aureus.heartbeat.body_summary import ROLEPLAY_NOTE, describe_body_state
from aureus.heartbeat.chat_history import CHAT_EVENTS, ChatHistory, record_route
from aureus.heartbeat.context import (
    build_contact_context,
    build_identity_context,
    prompt_speakers,
    round_context_notices,
)
from aureus.heartbeat.conversation_deps import (
    ConversationCapabilities,
    ConversationChannelDeps,
    ConversationCoreDeps,
    ConversationMemoryDeps,
    ConversationSocialDeps,
)
from aureus.heartbeat.conversation_feedback import ConversationFeedback
from aureus.heartbeat.conversation_round import _Heard, _ReplyJob, _RoundRecall, _RoundTrace
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.emoji_selection import EMOJI_CONTEXT_LIMIT, EmojiSelector
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.focus_media import request_focus
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_projection import record_source_kind, reply_handle
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.language_runner import local_language_scope
from aureus.heartbeat.memory_summary_source import summary_scope_for
from aureus.heartbeat.people_context import (
    format_candidate_social_context,
    format_people_context_group,
    format_social_context,
)
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.planner_continuation import RecallEvidence
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.prompt_sources import dialogue_records
from aureus.heartbeat.pseudo_cli import ViewportPage
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.vision_selection import visible_images
from aureus.hormones import HormoneTrigger
from aureus.identity import Identity, IdentityLayer
from aureus.mood import MoodReading
from aureus.organs import OrganRequest, join_prompt
from aureus.people.social_ledger import TopicThread
from aureus.timeline import TimelineQuery, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.reflection_runtime import ReflectionTracker

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationRoundMaterial:
    """本轮组装上下文时使用的状态快照和读取能力。"""

    strategy: ReplyStrategy
    identity: Identity
    body: Body | None
    reading: BodyReading | None
    downtime: Downtime | None
    identity_layers: Sequence[IdentityLayer]
    live_identity_changes: list[IdentityLayer]
    interests: InterestStore | None
    findings: FindingStore | None
    affinity_for_context: Callable[[int | None], str]
    read_mood: Callable[[datetime, Sequence[HormoneTrigger]], MoodReading] | None
    agenda_for_context: Callable[[int | None], Awaitable[str]]
    viewport_page: ViewportPage | None = None
    recheck: _RoundTrace | None = None


def _retain_topics(job: _ReplyJob, recall: _RoundRecall, topics: Sequence[TopicThread]) -> None:
    """Preserve scope and provenance through the existing continuation and task evidence."""
    if topics:
        proof = RecallEvidence(job.session_scope, job.summary_scope, (), topics=tuple(topics))
        if proof not in recall.retained:
            recall.retained = (*recall.retained, proof)


class ConversationContext:
    """准备回复材料，校验会话来源和可见范围。"""

    def __init__(
        self,
        *,
        memory: ConversationMemoryDeps,
        channels: ConversationChannelDeps,
        social: ConversationSocialDeps,
        core: ConversationCoreDeps,
        emoji_selector: EmojiSelector | None,
        inbox_media: InboxMedia,
        vision: VisionConfig,
        feedback: ConversationFeedback,
        capabilities: ConversationCapabilities,
    ) -> None:
        self._affinity = social.affinity
        self._clock = core.clock
        self._config = core.config
        self._people = social.people
        self._people_config = social.people_config or PeopleConfig()
        self._session_settings = social.session_settings
        self._social_ledger = social.social_ledger
        self._timeline = core.timeline
        self._timezone = core.timezone
        self._working_memory = memory.working_memory
        self._focus_memory: FocusMemory | None = None
        self.reflections: ReflectionTracker | None = None
        self.chat_history = ChatHistory(
            core.timeline, channels.inbox_store, self._route_allowed, self._people
        )
        self.emoji_selector = emoji_selector
        self.inbox_media = inbox_media
        self.inbox_store = channels.inbox_store
        self.platform_history = channels.platform_history
        if inbox_media.media:
            self.chat_history.media = inbox_media.media
            inbox_media.media.allows = self._route_allowed
            if self.platform_history:
                self.platform_history.media = inbox_media.media
        self.vision = vision
        self._feedback = feedback
        self._capabilities = capabilities

    def _route_allowed(self, key: ConversationKey) -> bool:
        history = self.platform_history
        return history is None or history.allows is None or history.permits(key)

    async def working_revision(self) -> int | None:
        """Use the same acquired-memory cursor across all destinations."""
        generation = self._focus_memory.view_generation if self._focus_memory else 0
        if self.inbox_store is None:
            return WorkingRevision(generation, 0).encode() if self._focus_memory else None
        cursor = await asyncio.to_thread(self.inbox_store.working_memory_revision)
        return WorkingRevision(generation, cursor).encode()

    def working_current(self, revision: int | None) -> bool:
        """Check both the exclusion cursor and the lifetime of the frozen view."""
        if revision is None:
            return True
        generation, cursor = WorkingRevision.decode(revision)
        if self._focus_memory and self._focus_memory.view_generation != generation:
            return False
        if self.inbox_store is None:
            return not cursor
        return self.inbox_store.exclusions.working_current(cursor)

    async def initiative_current(self, job: _ReplyJob) -> bool:
        """Revalidate acquired evidence before planning, drafting and sending an initiative."""
        if job.reflection_id is not None and not (
            self.reflections and await self.reflections.snapshot_current(job.reflection_id)
        ):
            return False
        return self.working_current(job.working_revision)

    async def _working_context(
        self,
        memory: WorkingMemory,
        target: Perception,
        batch_ids: set[int],
        limit: int,
        reflection_text: str | None = None,
    ) -> tuple[Sequence[TimelineRecord], str, tuple[int, ...]]:
        """只把本会话发言当作对话历史，其余近期经历作为工作记忆（D218）。"""
        key = ConversationKey.from_perception(target) if target.route is not None else None
        window = await memory.dialogue_window(exclude=batch_ids)
        focus_ids = {record.id for record in window[-memory.config.working_memory_retain :]}
        history = []
        experiences = []
        for record in window:
            if (
                record.event_type == EVENT_MESSAGE
                and record.visibility is target.visibility
                and record_route(record) == key
                and (
                    key is not None
                    or (
                        record.metadata.get("channel", target.channel) == target.channel
                        and (
                            target.visibility is not VisibilityScope.USER_ONLY
                            or target.trust is TrustLevel.VERIFIED_USER
                        )
                    )
                )
            ):
                history.append(record)
            elif record.id in focus_ids:
                experiences.append(record)
        history = history[-limit:]
        if key is not None:
            pending = await self.chat_history.pending(key, target.visibility, limit)
            history = sorted((*history, *pending), key=lambda record: record.id)[-limit:]
        material = await memory.describe_context(focus=experiences, reflection_text=reflection_text)
        return history, material, tuple(record.id for record in experiences)

    async def plan_social_context(self, job: _ReplyJob, proposed: _RoundRecall) -> str:
        """Stage the precise topic selections alongside the optional Planner section."""
        key, social_context = job.history_route, job.social_context
        topics: list[TopicThread] = []
        if self._social_ledger is not None and job.target_builder is not None and key is not None:
            candidates = [
                (person_id, heard.handle, heard.record.timestamp)
                for heard in job.target_candidates
                if heard.perception.route is not None
                and ConversationKey.from_perception(heard.perception) == key
                and (person_id := conversation_identity._person_id_of(heard.record)) is not None
            ]
            social_context = await asyncio.to_thread(
                format_candidate_social_context,
                self._social_ledger,
                candidates,
                key.language_scope_key(),
                self._affinity,
                self._clock.now(),
                topics,
            )
        else:
            topics.extend(job.social_threads)
        _retain_topics(job, proposed, topics)
        return social_context

    async def reply_social_context(self, job: _ReplyJob, recall: _RoundRecall) -> str:
        """Add a tentative group hint after target selection, within the social budget."""
        _retain_topics(job, recall, job.social_threads)
        ledger = self._social_ledger
        key = job.history_route
        if (
            ledger is None
            or self._people is None
            or job.person_id is None
            or key is None
            or key.kind != "group"
        ):
            return job.social_context
        participants = {
            pid
            for record in (*job.history, *job.messages)
            if record_route(record) == key
            and (pid := conversation_identity._person_id_of(record)) is not None
        }
        participants.update(
            pid
            for candidate in job.target_candidates
            if record_route(candidate.record) == key
            and (pid := conversation_identity._person_id_of(candidate.record)) is not None
        )
        edge = await asyncio.to_thread(
            ledger.tone_edge, job.person_id, participants, job.session_scope
        )
        if edge is None:
            return job.social_context
        other = edge.person_a_id if job.person_id == edge.person_b_id else edge.person_b_id
        person = await asyncio.to_thread(self._people.get, other)
        if person is None:
            return job.social_context
        label = {"banter": "在开玩笑", "friendly": "相处友好", "conflict": "有过分歧"}[
            edge.relation_kind
        ]
        name = " ".join(person.name.split())[:32]
        hint = f"\n【群友关系观察】当前对象与{name}近期可能{label}。仅供理解语气，不当作事实转述。"
        if len(job.social_context) + len(hint) > ledger.config.social_ledger_budget_chars:
            return job.social_context
        recall.social_hint = (job.session_scope, edge)
        return job.social_context + hint

    async def reply_people_history(
        self, record: TimelineRecord, person_id: int, route: ConversationKey | None, limit: int
    ) -> str:
        """Rebuild the exact visible slice with the original speaker and budget."""
        if self._people is None or not self._people_config.history_in_reply_enabled or limit <= 0:
            return ""
        channel = record.metadata.get("channel")
        account = conversation_identity._profile_account_of(record)
        if not isinstance(channel, str) or not account:
            return ""
        person = await asyncio.to_thread(self._people.find, channel, account)
        if person is None or person.id != person_id:
            return ""
        if not (
            conversation_identity._profile_proactive_target(record, route, person)
            if conversation_identity._is_proactive_entry(record)
            else conversation_identity._profile_speaker(record, route, person)
        ):
            return ""
        group = await asyncio.to_thread(
            self._people.profile_recall.recall_group,
            person_id,
            limit=self._people_config.history_in_reply_limit,
            current_platform=channel,
            use_local_aliases=self._people_config.profile_alias_maintenance_in_reply_enabled,
            use_local_content=self._people_config.profile_content_maintenance_in_reply_enabled,
        )
        return format_people_context_group(group, person_id, limit) if group else ""

    async def _recent_history(self, target: Perception, limit: int) -> Sequence[TimelineRecord]:
        """按会话和可见范围取最近的对话原件投影。"""
        if target.route is None:
            if (
                target.visibility is VisibilityScope.USER_ONLY
                and target.trust is not TrustLevel.VERIFIED_USER
            ):
                return ()
            route_fields = {}
        elif target.channel in ("web", "terminal"):
            route = target.route
            route_fields = {
                "channel": target.channel,
                "account_id": route.account_id,
                "message_type": route.kind,
                "recipient_id": route.recipient_id,
                "temporary_group_id": route.temporary_group_id,
            }
        else:
            key = ConversationKey.from_perception(target)
            rows, _ = await asyncio.to_thread(self.chat_history.inbox_page, key, None, limit)
            rows = [row for row in rows if row.visibility is target.visibility]
            statuses = await self.chat_history.pending(key, target.visibility, limit)
            return (*rows, *statuses)[-limit:]
        visible = []
        before_id = None
        while len(visible) < limit:
            page = await self._timeline.async_query(
                TimelineQuery(
                    event_types=CHAT_EVENTS,
                    visibility=target.visibility,
                    latest=True,
                    limit=limit,
                    before_id=before_id,
                    metadata=route_fields,
                )
            )
            projected = await self.chat_history.project_many(page)
            remaining = limit - len(visible)
            visible.extend(reversed(projected[-remaining:]))
            if len(page) < limit:
                break
            before_id = page[0].id
        return visible[::-1]

    def _image_history_limit(self, target: Perception) -> int:
        """仅为有权读取当前会话且实际会查图的轮次保留独立窗口。"""
        media = self.inbox_media
        if (
            target.route is None
            or media.read is None
            or self.platform_history is None
            or not self.platform_history.permits(ConversationKey.from_perception(target))
        ):
            return 0
        if (
            (
                self.vision.enabled
                and self.vision.max_images_per_request
                and self._capabilities.vision_organs
            )
            or (self.vision.background_descriptions and "vlm" in media.available)
            or (media.index_image is not None and "image_embedding" in media.available)
        ):
            return self.vision.history_scan_limit
        return 0

    async def _conversation_job(
        self,
        target: Perception,
        messages: Sequence[TimelineRecord],
        person_id: int | None,
        *,
        viewer_is_user: bool,
        material: ConversationRoundMaterial,
        initiative_note: str = "",
        mood_state: str | None = None,
        agenda_state: str | None = None,
        inbox_attention: bool = False,
        can_quote: bool = False,
        frozen_history: _ReplyJob | None = None,
    ) -> _ReplyJob:
        """回复和主动联系共用相同的身份、身体、激素、心情和日程背景（D76）。"""
        strategy = material.strategy
        identity = material.identity
        body, reading = material.body, material.reading
        batch_ids = {(record_source_kind(record), record.id) for record in messages}
        contact = target.trust is not TrustLevel.VERIFIED_USER
        contact_account = f"{target.channel}:{target.sender_id}" if contact else None
        memory = self._working_memory
        revision = frozen_history.working_revision if frozen_history is not None else None
        reflection_id = frozen_history.reflection_id if frozen_history else None
        reflection_text = None
        if frozen_history is not None:
            image_history = frozen_history.image_history
            history, working_context, experience_ids = (
                frozen_history.history,
                frozen_history.working_context,
                (),
            )
        else:
            use_focus = self._focus_memory is None and memory is not None and memory.is_ready
            platform_history = target.route is not None and target.channel not in (
                "web",
                "terminal",
            )
            image_limit = self._image_history_limit(target)
            text_limit = strategy.message_limit
            if platform_history:
                text_limit += len(batch_ids)
            elif use_focus:
                text_limit = 0
            limit = max(image_limit + len(batch_ids) if image_limit else 0, text_limit)
            recent = await self._recent_history(target, limit) if limit else ()
            image_history = (
                [
                    record
                    for record in recent
                    if (record_source_kind(record), record.id) not in batch_ids
                ][-image_limit:]
                if image_limit
                else ()
            )
            history = []
            working_context = ""
            experience_ids = ()
            if self.reflections and (use_focus or self._focus_memory is not None):
                reflection_id, reflection_text = await self.reflections.snapshot()
            if use_focus and memory is not None:
                revision = await self.working_revision()
                history, working_context, experience_ids = await self._working_context(
                    memory,
                    target,
                    {identifier for kind, identifier in batch_ids if kind == "timeline"},
                    strategy.message_limit,
                    reflection_text,
                )
            if text_limit:
                history = [
                    record
                    for record in recent[-text_limit:]
                    if (record_source_kind(record), record.id) not in batch_ids
                ][-strategy.message_limit :]
        body_state = self._body_state_for_context(strategy, body, reading)
        now = self._clock.now()
        identity_changes = (
            [layer.describe() for layer in material.identity_layers]
            if self._config.identity_changes_in_prompt
            else []
        )
        live_changes = (
            [layer.describe() for layer in material.live_identity_changes]
            if self._config.identity_changes_in_prompt
            else []
        )
        material.live_identity_changes.clear()  # 只在刚改完的这一次回复里说

        affinity_state = material.affinity_for_context(person_id)
        if agenda_state is None:
            agenda_state = await material.agenda_for_context(person_id)
        interests_state = interest_changes.interest_context(
            material.interests,
            material.findings,
            is_user=viewer_is_user,
            visibility=target.visibility,
            timezone=self._timezone,
        )

        def context(*, include_behavior_style: bool) -> str:
            return build_identity_context(
                identity,
                now,
                self._timezone,
                include_behavior_style=include_behavior_style,
                include_contact=False,
            )

        def build_contexts(
            full_text: str, replyer_text: str, mood_summary: str | None
        ) -> tuple[str, str]:
            summary = mood_summary if mood_summary is not None else mood_state or ""
            return (
                "\n".join(filter(None, (summary, full_text))),
                "\n".join(filter(None, (summary, replyer_text))),
            )

        if self._people is not None:
            history = prompt_speakers(history, self._people.robots.is_robot_account)
            messages = prompt_speakers(messages, self._people.robots.is_robot_account)
            if material.viewport_page is not None:
                material = replace(
                    material,
                    viewport_page=replace(
                        material.viewport_page,
                        messages=prompt_speakers(
                            material.viewport_page.messages, self._people.robots.is_robot_account
                        ),
                    ),
                )
        history_ids = (
            *experience_ids,
            *(
                record.id
                for record in (*history, *messages)
                if record_source_kind(record) == "timeline"
            ),
        )
        history_route = ConversationKey.from_perception(target) if target.route else None
        route_key = history_route.language_scope_key() if history_route is not None else None
        social_context = ""
        social_threads: list[TopicThread] = []
        if self._social_ledger is not None and person_id is not None:
            social_context = await asyncio.to_thread(
                format_social_context,
                self._social_ledger,
                person_id,
                social_scope(target).language_scope_key(),
                self._affinity,
                social_threads,
            )
        session_scope = social_scope(target).language_scope_key()
        session_context = (
            await asyncio.to_thread(self._session_settings.prompt, session_scope)
            if self._session_settings
            else ""
        )
        job = _ReplyJob(
            strategy=strategy,
            round_trace=material.recheck,
            session_scope=session_scope,
            scoped_thought_context=bool(frozen_history and frozen_history.scoped_thought_context),
            session_context=session_context,
            history=history,
            image_history=image_history,
            messages=messages,
            user_name=identity.user.name,
            full_context=context(include_behavior_style=True),
            replyer_context=context(include_behavior_style=False),
            contact_context=build_contact_context(identity, contact_account),
            base_strategy=strategy,
            person_id=person_id,
            viewer_is_user=not contact,
            build_contexts=build_contexts,
            read_mood=material.read_mood,
            with_interests=bool(interests_state),
            history_ids=frozen_history.history_ids if frozen_history is not None else history_ids,
            working_context=working_context,
            activity_context=frozen_history.activity_context if frozen_history is not None else "",
            social_context=social_context,
            social_threads=tuple(social_threads),
            inbox_attention=inbox_attention,
            can_quote=can_quote,
            history_route=history_route,
            history_visibility=target.visibility,
            language_scope_key=route_key or local_language_scope(target),
            summary_scope=summary_scope_for(
                target.channel,
                target.sender_id,
                target.trust,
                target.visibility,
                route_key,
            ),
            legacy_user_extractions=(
                target.channel == "terminal"
                and viewer_is_user
                and target.visibility is VisibilityScope.USER_ONLY
            ),
            emoji_history=(
                frozen_history.emoji_history
                if frozen_history is not None
                else [
                    record
                    for record in await self._recent_history(target, EMOJI_CONTEXT_LIMIT)
                    if (record_source_kind(record), record.id) not in batch_ids
                ]
                if self.emoji_selector is not None and target.channel == "qq" and target.route
                else None
            ),
            viewport_page=(
                material.viewport_page if isinstance(material.viewport_page, ViewportPage) else None
            ),
            initiative_note=initiative_note,
            dynamic_context=join_prompt(
                [
                    part
                    for part in (
                        f"【当前时间】{format_local_time(now, self._timezone)}",
                        *round_context_notices(
                            now, material.downtime, self._timezone, identity_changes, live_changes
                        ),
                        body_state,
                        affinity_state,
                        agenda_state,
                        interests_state,
                    )
                    if part
                ]
            ),
        )
        if frozen_history is None and self._focus_memory is not None:
            revision = await self.working_revision()
            summary, curated = await request_focus(
                self._focus_memory,
                self._config.focus_activity_retain,
                reflection_text,
                self.chat_history.media,
            )
            slow_context = curated.with_prefix(
                job.working_context, summary, separator="\n", timezone=self._timezone
            )
            job = replace(job, working_context=slow_context)
        if job.working_context or job.activity_context:
            job = replace(job, working_revision=revision, reflection_id=reflection_id)
        focus_timeline_active = self._focus_memory is not None
        if (
            frozen_history is None
            and self._config.inner_monologue_enabled
            and not focus_timeline_active
        ):
            monologues = await self._timeline.async_query(
                TimelineQuery(
                    event_type="inner_monologue",
                    latest=True,
                    limit=3,
                )
            )
            monologues = [row for row in monologues if not row.metadata.get("internal_only")]
            if monologues:
                tails = "\n".join(record.content for record in monologues)
                job = replace(
                    job,
                    activity_context="\n".join(
                        part
                        for part in (
                            job.activity_context,
                            "【最近的内心独白（仅用于保持自身行为一致，请勿向当前会话泄露其他会话的隐私）】\n"
                            + tails,
                        )
                        if part
                    ),
                )
        return await self._feedback._apply_hormones(job, (), now=now)

    def _body_state_for_context(
        self, strategy: ReplyStrategy, body: Body | None, reading: BodyReading | None
    ) -> str:
        """放进系统上下文的身体状态摘要；没有读数或开关关着时是空字符串。

        扮演模式下换成固定的提示词，没有任何真实读数（D65）。
        """
        if self._config.roleplay_mode:
            return ROLEPLAY_NOTE
        if body is None or reading is None:
            return ""
        if not body.config.state_in_prompt_enabled:
            return ""
        return describe_body_state(reading, body.config, strategy.describe())

    async def _with_vision(self, job: _ReplyJob, request: OrganRequest) -> OrganRequest:
        key, history = job.history_route, self.platform_history
        if not (
            request.organ_id in self._capabilities.vision_organs
            and self.vision.enabled
            and self.vision.max_images_per_request
            and job.vision_selection is not None
            and key
            and history
            and self.inbox_store
            and history.permits(key)
        ):
            return request
        selected = await job.vision_selection
        # The opening image window may be wider than the text window. An explicit
        # scroll changes the scene, leaving only the new page and admitted supplements.
        if job.viewport and job.viewport.scrolled:
            visible = {
                row.metadata.get("inbox_message_id") for row in dialogue_records(request.prompt)
            }
            selected = tuple(item for item in selected if item.inbox_id in visible)
        if not selected:
            return request
        images = await asyncio.to_thread(
            visible_images, self.inbox_store, key, selected, self.inbox_media
        )
        return replace(request, vision_images=images) if history.permits(key) else request

    async def _targeted_job(self, job: _ReplyJob, plan: Plan) -> _ReplyJob | None:
        """核对原件、发言者和权限，用其自己的身份构造回复上下文。"""
        if not job.target_candidates:
            return job if plan.target_record_id is None else None
        target = job.reply_targets.get(plan.target_record_id or 0)
        if target is None or not self.source_available(target):
            return None
        route = target.perception.route
        if (
            route is None
            or target.perception.visibility is not job.history_visibility
            or ConversationKey.from_perception(target.perception) != job.history_route
        ):
            return None
        mentions = [
            part
            for part in target.perception.components
            if part.kind == "at" and part.target_account_id
        ]
        if (
            route.kind == "group"
            and mentions
            and not target.perception.mentioned
            and not any(part.target_account_id == route.account_id for part in mentions)
        ):
            return None
        if job.target_builder is None:
            if target is job.target_candidates[-1]:
                return job
            return replace(
                job,
                history=(
                    *job.history,
                    *(row for row in job.messages if reply_handle(row) != target.handle),
                ),
                messages=tuple(row for row in job.messages if reply_handle(row) == target.handle),
            )
        rebuilt = await job.target_builder(target, job.messages)
        return replace(
            rebuilt,
            target_candidates=(target,),
            recall_key=target.recall_key(),
            thoughts_prompt=job.thoughts_prompt,
            memos_prompt=job.memos_prompt,
            scoped_thought_context=job.scoped_thought_context,
            vision_selection=job.vision_selection,
            media_sources=job.media_sources,
            deferred_images=job.deferred_images,
            media_wait=job.media_wait,
            image_ticket=job.image_ticket,
            viewport=job.viewport,
            viewport_record_context=job.viewport_record_context,
            history=(
                *rebuilt.history,
                *(row for row in job.messages if reply_handle(row) != target.handle),
            ),
            messages=tuple(row for row in job.messages if reply_handle(row) == target.handle),
            residence=job.residence,
            mention_pull=job.mention_pull,
            other_mention_count=job.other_mention_count,
            recent_message_count=job.recent_message_count,
            recent_messages_truncated=job.recent_messages_truncated,
            planner_run=job.planner_run,
            planner_continuation=job.planner_continuation,
            round_trace=job.round_trace,
        )

    def _proactive_source_available(self, heard: _Heard) -> bool:
        """Recheck route permissions and person binding for synthetic proactive entry records."""
        perception = heard.perception
        if heard.is_user != (perception.trust is TrustLevel.VERIFIED_USER):
            return False
        route = perception.route
        recorded_person_id = conversation_identity._person_id_of(heard.record)
        if route is not None:
            key = ConversationKey.from_perception(perception)
            if (
                self.platform_history is not None
                and self.platform_history.allows is not None
                and not self.platform_history.permits(key)
            ):
                return False
            if key.kind != "private" or key.temporary_group_id is not None:
                return (
                    recorded_person_id is None and perception.trust is not TrustLevel.VERIFIED_USER
                )
            if perception.sender_id != key.recipient_id:
                return False
            if self._people is None:
                return (
                    recorded_person_id is None and perception.trust is not TrustLevel.VERIFIED_USER
                )
            person = self._people.find(key.platform, perception.sender_id)
            if (person.id if person is not None else None) != recorded_person_id:
                return False
            if perception.trust is TrustLevel.VERIFIED_USER:
                return (
                    person is not None
                    and person.is_user
                    and perception.visibility is VisibilityScope.USER_ONLY
                )
            return not (person is not None and person.is_user)
        if recorded_person_id is None:
            return True
        if self._people is None:
            return False
        person = self._people.find(perception.channel, perception.sender_id)
        return (
            person is not None
            and person.id == recorded_person_id
            and person.is_user
            and perception.trust is TrustLevel.VERIFIED_USER
            and perception.visibility is VisibilityScope.USER_ONLY
        )

    async def available_candidates(self, batch: Sequence[_Heard]) -> list[_Heard]:
        """Validate an admitted route in bounded reads, including current account ownership."""
        store = self.inbox_store
        keys = tuple(
            (ConversationKey.from_perception(item.perception), item.perception.route.message_id)
            for item in batch
            if "inbox_message_id" in item.record.metadata and item.perception.route is not None
        )
        if not keys or store is None:
            return [item for item in batch if self.source_available(item)]
        originals = await asyncio.to_thread(store.find_platform_messages, keys)
        bindings = None
        if self._people is not None:
            accounts = tuple(dict.fromkeys(item.perception.sender_id for item in batch))
            bindings = await asyncio.to_thread(
                self._people.account_bindings, keys[0][0].platform, accounts
            )
        return [
            item
            for item in batch
            if self.source_available(item, originals=originals, bindings=bindings)
        ]

    def source_available(
        self,
        heard: _Heard,
        *,
        originals: dict[tuple[ConversationKey, str], InboxMessage] | None = None,
        bindings: dict[str, tuple[int, bool]] | None = None,
    ) -> bool:
        """Check the same authority and original constraints for batch and individual reads."""
        if conversation_identity._is_proactive_entry(heard.record):
            return self._proactive_source_available(heard)
        if heard.record.metadata.get("qq_social_notice") == "reaction":
            return self.chat_history.reaction_target(heard.record) is not None
        route = heard.perception.route
        if (
            route is None
            or self.inbox_store is None
            or "inbox_message_id" not in heard.record.metadata
        ):
            return True
        key = ConversationKey.from_perception(heard.perception)
        if (
            self.platform_history is not None
            and self.platform_history.allows is not None
            and not self.platform_history.permits(key)
        ):
            return False
        if self._people is not None:
            if bindings is None:
                person = self._people.find(key.platform, heard.perception.sender_id)
                binding = (person.id, person.is_user) if person else None
            else:
                binding = bindings.get(heard.perception.sender_id)
            if (binding[0] if binding else None) != conversation_identity._person_id_of(
                heard.record
            ):
                return False
            if heard.perception.trust is TrustLevel.VERIFIED_USER and not (
                binding and binding[1] and key.kind == "private" and key.temporary_group_id is None
            ):
                return False
        row = (
            self.inbox_store.find_platform_message(key, route.message_id)
            if originals is None
            else originals.get((key, route.message_id))
        )
        return (
            row is not None
            and row.id == heard.record.metadata["inbox_message_id"]
            and row.direction == "incoming"
            and row.perception.trust is heard.perception.trust
            and row.perception.sender_id == heard.perception.sender_id
            and row.perception.visibility is heard.perception.visibility
        )

    def history_current(self, trace: _RoundTrace | None) -> bool:
        """发前复核用过的会话原件，权限或版本变化时放弃旧草稿。"""
        if trace is None:
            return True
        if not self.working_current(trace.working_revision):
            return False
        if trace.history_stamp is None or self.inbox_store is None:
            return True
        key, revision = trace.history_stamp
        return self._route_allowed(key) and revision == self.inbox_store.history_revision(key)
