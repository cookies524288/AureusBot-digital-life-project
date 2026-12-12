"""准备回复材料，校验会话来源和可见范围。"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from aureus.agenda.findings import FindingStore
from aureus.agenda.interests import InterestStore
from aureus.attention import WorkingMemory
from aureus.attention.focus_memory import FocusMemory
from aureus.body import Body, BodyReading
from aureus.common import (
    PeopleConfig,
    VisionConfig,
)
from aureus.common.time_format import format_local_time
from aureus.heartbeat import interest_changes
from aureus.heartbeat.body_summary import ROLEPLAY_NOTE, describe_body_state, describe_judge_body
from aureus.heartbeat.chat_history import CHAT_EVENTS, ChatHistory, record_route
from aureus.heartbeat.context import (
    build_identity_context,
    build_judge_context,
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
from aureus.heartbeat.conversation_round import (
    _Heard,
    _person_id_of,
    _ReplyJob,
    _RoundTrace,
    _same_judge_source,
)
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.emoji_selection import EMOJI_CONTEXT_LIMIT, EmojiSelector
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
)
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.language_runner import local_language_scope
from aureus.heartbeat.memory_summary_source import summary_scope_for
from aureus.heartbeat.people_context import (
    format_social_context,
)
from aureus.heartbeat.perception import (
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planning import (
    Plan,
)
from aureus.heartbeat.pseudo_cli import ViewportPage
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.vision_selection import visible_images
from aureus.hormones import (
    HormoneTrigger,
)
from aureus.identity import Identity, IdentityLayer
from aureus.mood import MoodReading
from aureus.organs import (
    OrganRequest,
    join_prompt,
)
from aureus.people import PersonRecallGroup
from aureus.timeline import (
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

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
        self._judge = social.judge
        self._people = social.people
        self._people_config = social.people_config or PeopleConfig()
        self._session_settings = social.session_settings
        self._social_ledger = social.social_ledger
        self._timeline = core.timeline
        self._timezone = core.timezone
        self._working_memory = memory.working_memory
        self._focus_memory: FocusMemory | None = None
        self.chat_history = ChatHistory(
            core.timeline, channels.inbox_store, self._route_allowed, self._people
        )
        self.emoji_selector = emoji_selector
        self.inbox_media = inbox_media
        self.inbox_store = channels.inbox_store
        self.platform_history = channels.platform_history
        self.vision = vision
        self._feedback = feedback
        self._capabilities = capabilities

    def _route_allowed(self, key: ConversationKey) -> bool:
        history = self.platform_history
        return history is None or history.allows is None or history.permits(key)

    async def _working_context(
        self, memory: WorkingMemory, target: Perception, batch_ids: set[int], limit: int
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
        material = await memory.describe_context(focus=experiences)
        return history, material, tuple(record.id for record in experiences)

    async def reply_people_history(self, job: _ReplyJob) -> PersonRecallGroup | None:
        """在生成回复时读取仍被授权的对象画像。"""
        people_history = None
        if (
            job.messages
            and job.person_id is not None
            and (job.window_people is None or job.person_id in job.window_people)
            and self._people is not None
            and self._people_config.history_in_reply_enabled
        ):
            try:
                people_history = await asyncio.to_thread(
                    self._people.recall_group,
                    job.person_id,
                    limit=self._people_config.history_in_reply_limit,
                    current_platform=job.messages[-1].metadata.get("channel"),
                    use_local_aliases=self._people_config.profile_alias_maintenance_in_reply_enabled,
                    use_local_content=self._people_config.profile_content_maintenance_in_reply_enabled,
                )
            except sqlite3.Error as error:
                logger.warning("读取回复人物资料失败，原因类型：%s", type(error).__name__)
        return people_history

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
            for record in reversed(page):
                if (projected := await self.chat_history.project(record)) is not None:
                    visible.append(projected)
                    if len(visible) == limit:
                        break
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
        if frozen_history is not None:
            image_history = frozen_history.image_history
            history, working_context, experience_ids = (
                frozen_history.history,
                frozen_history.working_context,
                (),
            )
        else:
            use_focus = (
                not self._config.focus_working_memory_enabled
                and memory is not None
                and memory.config.working_memory_enabled
                and memory.is_ready
            )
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
            if use_focus and memory is not None:
                history, working_context, experience_ids = await self._working_context(
                    memory,
                    target,
                    {identifier for kind, identifier in batch_ids if kind == "timeline"},
                    strategy.message_limit,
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
                contact_account=contact_account,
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
            history = prompt_speakers(history, self._people.is_robot_account)
            messages = prompt_speakers(messages, self._people.is_robot_account)
            if material.viewport_page is not None:
                material = replace(
                    material,
                    viewport_page=replace(
                        material.viewport_page,
                        messages=prompt_speakers(
                            material.viewport_page.messages, self._people.is_robot_account
                        ),
                    ),
                )
        judge_count = self._judge.context_messages if self._judge is not None else 0
        judge_history = (
            [record for record in history if _same_judge_source(record, target)][-judge_count:]
            if judge_count > 0
            else []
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
        if self._social_ledger is not None and person_id is not None:
            social_context = await asyncio.to_thread(
                format_social_context,
                self._social_ledger,
                person_id,
                social_scope(target).language_scope_key(),
                self._affinity,
            )
        session_scope = social_scope(target).language_scope_key()
        session_context = (
            await asyncio.to_thread(self._session_settings.prompt, session_scope)
            if self._session_settings
            else ""
        )
        job = _ReplyJob(
            strategy=strategy,
            session_scope=session_scope,
            scoped_thought_context=bool(frozen_history and frozen_history.scoped_thought_context),
            session_context=session_context,
            history=history,
            image_history=image_history,
            messages=messages,
            user_name=identity.user.name,
            full_context=context(include_behavior_style=True),
            replyer_context=context(include_behavior_style=False),
            judge_context=build_judge_context(identity),
            judge_history=judge_history,
            base_strategy=strategy,
            person_id=person_id,
            viewer_is_user=not contact,
            build_contexts=build_contexts,
            read_mood=material.read_mood,
            with_interests=bool(interests_state),
            history_ids=frozen_history.history_ids if frozen_history is not None else history_ids,
            working_context=working_context,
            social_context=social_context,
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
                        initiative_note,
                    )
                    if part
                ]
            ),
        )
        if (
            not self._config.focus_working_memory_enabled
            and self._working_memory is not None
            and self._working_memory.config.working_memory_enabled
        ):
            summaries = await self._timeline.async_query(
                TimelineQuery(event_type="working_memory_summary", latest=True, limit=1)
            )
            if summaries:
                job = replace(
                    job,
                    working_context="\n".join(
                        part for part in (job.working_context, summaries[0].content) if part
                    ),
                )
        if (
            frozen_history is None
            and self._focus_memory is not None
            and self._config.focus_working_memory_enabled
        ):
            layer2, layer3 = await self._focus_memory.context(self._config.focus_activity_retain)
            if layer2 or layer3:
                job = replace(
                    job,
                    working_context="\n".join(
                        part for part in (job.working_context, layer2, layer3) if part
                    ),
                )
        if frozen_history is None and self._config.inner_monologue_enabled:
            monologues = await self._timeline.async_query(
                TimelineQuery(
                    event_type="inner_monologue",
                    latest=True,
                    limit=3,
                )
            )
            monologues = [
                row
                for row in monologues
                if row.metadata.get("target_scope") in (None, session_scope)
                and not row.metadata.get("internal_only")
            ]
            if monologues:
                tails = "\n".join(record.content for record in monologues)
                job = replace(
                    job,
                    scoped_thought_context=any(
                        row.metadata.get("target_scope") for row in monologues
                    ),
                    working_context="\n".join(
                        part
                        for part in (job.working_context, "【最近的三条内心独白】\n" + tails)
                        if part
                    ),
                )
        job = await self._feedback._apply_hormones(job, (), now=now)
        owner_private = not contact and target.visibility is VisibilityScope.USER_ONLY
        if (
            messages
            and (owner_private or target.route is not None)
            and target.trust is not TrustLevel.UNVERIFIED
            and not self._config.roleplay_mode
            and self._judge is not None
            and self._judge.enabled
            and self._judge.state_context_enabled
        ):
            state = (
                describe_judge_body(reading, body.config, owner_private=owner_private)
                if body is not None and reading is not None
                else []
            )
            if job.effects is not None and (levels := job.effects.describe_levels()):
                state.append(f"情绪（0 至 1）：{levels}")
            if job.mood_reading is not None:
                state.append(f"心情（−1 至 1）：{job.mood_reading.valence:+.2f}")
            if state:
                job = replace(job, judge_context=build_judge_context(identity, state))
        return job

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
        if not selected:
            return request
        images = await asyncio.to_thread(visible_images, self.inbox_store, key, selected)
        return replace(request, vision_images=images) if history.permits(key) else request

    async def _targeted_job(self, job: _ReplyJob, plan: Plan) -> _ReplyJob | None:
        """核对原件、发言者和权限，用其自己的身份构造回复上下文。"""
        if not job.target_candidates:
            return job if plan.target_record_id is None else None
        target = next(
            (heard for heard in job.target_candidates if heard.record.id == plan.target_record_id),
            None,
        )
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
                    *(row for row in job.messages if row.id != target.record.id),
                ),
                messages=tuple(row for row in job.messages if row.id == target.record.id),
            )
        rebuilt = await job.target_builder(target, job.messages)
        return replace(
            rebuilt,
            vision_selection=job.vision_selection,
            viewport=job.viewport,
            viewport_record_context=job.viewport_record_context,
            history=(
                *rebuilt.history,
                *(row for row in job.messages if row.id != target.record.id),
            ),
            messages=tuple(row for row in job.messages if row.id == target.record.id),
            residence=job.residence,
            mention_pull=job.mention_pull,
            other_mention_count=job.other_mention_count,
            recent_message_count=job.recent_message_count,
            recent_messages_truncated=job.recent_messages_truncated,
            planner_run=job.planner_run,
            round_trace=job.round_trace,
        )

    def source_available(self, heard: _Heard) -> bool:
        """原件被撤回、被清理或路由失权后，不再交付本轮建议。"""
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
            person = self._people.find(key.platform, heard.perception.sender_id)
            if (person.id if person else None) != _person_id_of(heard.record):
                return False
            if heard.perception.trust is TrustLevel.VERIFIED_USER and not (
                person
                and person.is_user
                and key.kind == "private"
                and key.temporary_group_id is None
            ):
                return False
        row = self.inbox_store.find_platform_message(key, route.message_id)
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
        if trace is None or trace.history_stamp is None or self.inbox_store is None:
            return True
        key, revision = trace.history_stamp
        return self._route_allowed(key) and revision == self.inbox_store.history_revision(key)
