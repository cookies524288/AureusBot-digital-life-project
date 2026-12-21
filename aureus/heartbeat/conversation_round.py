"""一轮对话的输入快照、器官结果与追踪记录。"""

import asyncio
import contextlib
import json
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cached_property, partial
from itertools import count

from aureus.attention import Priority, SummaryOutcome
from aureus.heartbeat import exploration_runner
from aureus.heartbeat.chat_history import record_route
from aureus.heartbeat.chat_plugins import PendingChat
from aureus.heartbeat.diary_runner import DiaryOutcome
from aureus.heartbeat.emoji_followups import StartSelection
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
)
from aureus.heartbeat.flow import ExpressionReading
from aureus.heartbeat.heuristic_recall import (
    HeuristicRecallResult,
    PrefetchKey,
)
from aureus.heartbeat.history_retention import CleanupPreview
from aureus.heartbeat.inbox_attention import (
    MENTION_PULL_LIMIT,
    InboxResidence,
    InboxSelection,
    MentionPull,
)
from aureus.heartbeat.inbox_media import DeferredImage
from aureus.heartbeat.inbox_projection import record_source_kind, reply_handle
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.judging import Judgment
from aureus.heartbeat.lobby_motives import LobbyMotive
from aureus.heartbeat.memory_consolidation import ConsolidationOutcome
from aureus.heartbeat.nightly_reflection import NightlyReflection
from aureus.heartbeat.open_loop_runtime import OpenLoopOperation
from aureus.heartbeat.perception import (
    Perception,
    QQChatAction,
    TrustLevel,
)
from aureus.heartbeat.persona_growth_runner import PersonaReviewOutcome
from aureus.heartbeat.planner_continuation import PlannerContinuation, RecallEvidence
from aureus.heartbeat.planner_continuation import (
    _SummaryRecallChangedError as _SummaryRecallChangedError,
)
from aureus.heartbeat.planner_navigation import NavigationRequest
from aureus.heartbeat.planner_tool_catalog import PlannerTool
from aureus.heartbeat.planner_tools import (
    PlannerAction,
)
from aureus.heartbeat.planning import (
    InitiativePlan,
    Plan,
)
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot, ViewportPage
from aureus.heartbeat.pseudo_cli_context import PrepareContext
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.quote_distance import QuoteDistance, QuoteMode, message_distance_records
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_sources import reply_sources
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.heartbeat.round_timing import Phase, RoundTiming, timing_now
from aureus.heartbeat.round_trace import SuggestionSnapshot
from aureus.heartbeat.vision_selection import SelectedImage
from aureus.hormones import (
    HormoneEffects,
    HormoneTrigger,
)
from aureus.memory import (
    MemoryHit,
)
from aureus.memory.language_matching import LanguageEntry
from aureus.mood import MoodReading
from aureus.organs import (
    CallPurpose,
    OrganRequest,
    OrganResponse,
    join_prompt,
)
from aureus.people import Person
from aureus.people.social_ledger import SocialEdge, TopicThread
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

_REVIEW_SENTINEL_PREFIX = "reply_review_"
_MAX_REVIEW_REASON_CHARS = 500
_PREFETCH_PROFILE_LIMIT = 2
type _Recall = tuple[tuple[str, ...], Sequence[MemoryHit]]
type _Recalled = tuple[_Recall, ...]


@dataclass(frozen=True)
class _DelegatedRecall:
    """Keep only the selected sources of a background task and its conclusion."""

    session: str
    scope: tuple[str, str] | None
    seen: list[MemoryHit] = field(repr=False)
    inherited: tuple[RecallEvidence, ...] = field(repr=False)
    jargon: tuple[LanguageEntry, ...] = field(repr=False)
    working_revision: int | None = None
    history_ids: set[int] = field(default_factory=set, repr=False)
    local_ids: set[int] = field(default_factory=set, repr=False)

    @property
    def recall(self) -> tuple[RecallEvidence, ...]:
        """Snapshot the child queries visible at the time the task is read."""
        if not self.seen:
            return self.inherited
        return (*self.inherited, RecallEvidence(self.session, self.scope, tuple(self.seen)))


@dataclass(frozen=True)
class _ReplyProfile:
    """Only material displayed in a bounded Replyer profile is a dependency."""

    record: TimelineRecord
    person_id: int
    route: ConversationKey | None
    limit: int
    rendered: str


@dataclass
class _RoundRecall:
    """Track sources that need revalidation throughout the conversation turn."""

    social_hint: tuple[str, SocialEdge] | None = field(default=None, repr=False)
    reply_profile: _ReplyProfile | None = field(default=None, repr=False)
    automatic: _Recall | None = None
    heuristic: HeuristicRecallResult | None = None
    seen: list[MemoryHit] = field(default_factory=list)
    jargon: list[LanguageEntry] = field(default_factory=list, repr=False)
    expressions: list[LanguageEntry] = field(default_factory=list, repr=False)
    retained: tuple[RecallEvidence, ...] = field(default=(), repr=False)
    remembered: set[str] = field(default_factory=set)
    history_ids: set[int] = field(default_factory=set, repr=False)
    local_ids: set[int] = field(default_factory=set, repr=False)

    def track_messages(self, messages: Sequence[TimelineRecord]) -> None:
        """Keep retained chat sources distinct even when their integer IDs collide."""
        for row in messages:
            self.history_ids.update(row.metadata.get("chat_reference_ids", ()))
            if row.id <= 0:
                continue
            if record_source_kind(row) == "inbox":
                self.history_ids.add(row.id)
            elif row.metadata.get("channel") in ("web", "terminal"):
                self.local_ids.add(row.id)

    def track_input(self, job: "_ReplyJob") -> None:
        """A carried screen may include the initial page and off-page candidates."""
        self.track_messages(job.messages)
        self.track_messages(job.viewport_page.messages if job.viewport_page else job.history)

    def track(self, hits: Sequence[MemoryHit]) -> None:
        """Keep each selected source version once, including across tool calls."""
        for hit in hits:
            if (
                hit.first_person is not None
                or hit.requires_summary_recheck
                or hit.requires_profile_recheck
                or hit.requires_resource_recheck
            ) and hit not in self.seen:
                self.seen.append(hit)

    def delegate(self, job: "_ReplyJob") -> tuple["_RoundRecall", _DelegatedRecall]:
        """Track the child's own queries without retaining the parent prompt or job."""
        child = _RoundRecall(
            seen=self.seen.copy(),
            jargon=self.jargon.copy(),
            retained=self.retained,
            history_ids=self.history_ids.copy(),
            local_ids=self.local_ids.copy(),
        )
        child.track_input(job)
        previous = job.planner_continuation
        if previous is not None:
            child.history_ids.update(previous.history_ids)
            child.local_ids.update(previous.local_ids)
        return child, _DelegatedRecall(
            job.session_scope,
            job.summary_scope,
            child.seen,
            (*previous.recall, *self.retained) if previous else self.retained,
            (*previous.jargon, *self.jargon) if previous else tuple(self.jargon),
            job.original_revision(),
            child.history_ids,
            child.local_ids,
        )

    def include(self, source: _DelegatedRecall | None) -> None:
        """Keep the original conversation scope when reusing a task result."""
        if source is not None:
            for batch in source.recall:
                if batch not in self.retained:
                    self.retained = (*self.retained, batch)
            self.jargon.extend(entry for entry in source.jargon if entry not in self.jargon)
            self.history_ids.update(source.history_ids)
            self.local_ids.update(source.local_ids)

    def for_adoption(self, job: "_ReplyJob") -> "_RoundRecall | None":
        """Keep only the sources selected for the draft, without the job or tool history."""
        previous = job.planner_continuation
        retained = (*previous.recall, *self.retained) if previous else self.retained
        if self.seen:
            shown = RecallEvidence(job.session_scope, job.summary_scope, tuple(self.seen))
            retained = (*retained, shown)
        jargon = [*previous.jargon, *self.jargon] if previous else self.jargon.copy()
        local_ids = self.local_ids.copy()
        history_ids = self.history_ids.copy()
        if previous:
            history_ids.update(previous.history_ids)
            local_ids.update(previous.local_ids)
        if not (
            retained
            or jargon
            or self.expressions
            or history_ids
            or local_ids
            or self.reply_profile
            or self.social_hint
        ):
            return None
        return _RoundRecall(
            social_hint=self.social_hint,
            reply_profile=self.reply_profile,
            retained=retained,
            jargon=jargon,
            expressions=self.expressions.copy(),
            history_ids=history_ids,
            local_ids=local_ids,
        )


def _carry_recall(
    plan: Plan | None,
    previous: PlannerContinuation | None,
    job: "_ReplyJob | None" = None,
    recalled: _Recalled | None = None,
    recall: _RoundRecall | None = None,
) -> Plan | None:
    """Retain query sources across navigation, including queries in the action batch."""
    if plan is None or plan.continuation is None:
        return plan
    evidence = previous.recall if previous else ()
    if job is not None and (recalled or (recall and recall.seen)):
        # The Planner may have acted on the initial screen without issuing a query.
        queries = _RoundRecall(seen=recall.seen.copy() if recall else [])
        for _, hits in recalled or ():
            queries.track(hits)
        if queries.seen:
            batch = RecallEvidence(job.session_scope, job.summary_scope, tuple(queries.seen))
            evidence = (*evidence, batch)
    jargon = previous.jargon if previous else ()
    history_ids = previous.history_ids if previous else frozenset()
    local_ids = previous.local_ids if previous else frozenset()
    if recall is not None:
        evidence = (*evidence, *recall.retained)
        jargon = tuple(dict.fromkeys((*jargon, *recall.jargon)))
        history_ids = history_ids.union(recall.history_ids)
        local_ids = local_ids.union(recall.local_ids)
    if job is not None:
        # The live turn already has a route stamp. Only the continuation can
        # outlive it, so keep its page proof separate from foreground tools.
        screen = _RoundRecall()
        screen.track_input(job)
        history_ids = history_ids.union(screen.history_ids)
        local_ids = local_ids.union(screen.local_ids)
    continuation = replace(
        plan.continuation,
        recall=evidence,
        jargon=jargon,
        history_ids=history_ids,
        local_ids=local_ids,
        working_revision=job.original_revision()
        if job
        else (previous.working_revision if previous else None),
    )
    return replace(plan, continuation=continuation)


def recent_dialogue(
    timeline: TimelineDatabase, *, visibility: VisibilityScope | None, limit: int
) -> Sequence[TimelineRecord]:
    """取回复上下文中的最近对话，按序号升序返回；网页分隔线也用这份查询（D84）。"""
    return timeline.query(
        TimelineQuery(event_type=EVENT_MESSAGE, visibility=visibility, latest=True, limit=limit)
    )


PROACTIVE_ENTRY_EVENTS = frozenset({"conversation_opened", "conversation_recheck"})


def _is_proactive_entry(record: TimelineRecord) -> bool:
    """Return True for synthetic id=0 proactive entry markers (never inbound events)."""
    return (
        record.id == 0
        and record.actor_type is ActorType.SYSTEM
        and record.event_type in PROACTIVE_ENTRY_EVENTS
    )


def _profile_account_of(record: TimelineRecord) -> str | None:
    """Return the verified account key for profile lookup on inbound or proactive entry records."""
    if _is_proactive_entry(record):
        account = record.metadata.get("destination_account_id")
        return account if isinstance(account, str) and account else None
    return record.actor_id or None


def _profile_proactive_target(
    record: TimelineRecord, route: ConversationKey | None, person: Person
) -> bool:
    """Match an authorized private proactive destination without treating it as an inbound event."""
    if not _is_proactive_entry(record) or person.id != _person_id_of(record):
        return False
    account = _profile_account_of(record)
    if account is None:
        return False
    trust = record.metadata.get("trust")
    if route is None or route.kind == "local":
        return (
            person.is_user
            and trust == TrustLevel.VERIFIED_USER
            and record.visibility is VisibilityScope.USER_ONLY
            and record.metadata.get("channel") == "web"
            and account == "local"
        )
    if record_route(record) != route:
        return False
    if route.kind != "private" or route.temporary_group_id is not None:
        return False
    if route.recipient_id != account:
        return False
    if person.is_user:
        return trust == TrustLevel.VERIFIED_USER and record.visibility is VisibilityScope.USER_ONLY
    return trust == TrustLevel.VERIFIED_CONTACT and record.visibility is VisibilityScope.PRIVATE


def _person_id_of(record: TimelineRecord) -> int | None:
    """这条消息是哪个人发的（人物 ID）；认不出是谁时是 None。"""
    person_id = record.metadata.get("person_id")
    if isinstance(person_id, int) and not isinstance(person_id, bool):
        return person_id
    return None


def _profile_speaker(record: TimelineRecord, route: ConversationKey | None, person: Person) -> bool:
    """Match the registered speaker without promoting group chat to owner authority."""
    if person.id != _person_id_of(record) or record.metadata.get("qq_social_notice"):
        return False
    if route is not None and route.kind != "local" and record_route(record) != route:
        return False
    trust = record.metadata.get("trust")
    # QQ authenticates the sender, but grants owner commands only in private chat.
    if not person.is_user or (route and route.platform == "qq" and route.kind == "group"):
        return record.actor_type is ActorType.PERSON and trust == TrustLevel.VERIFIED_CONTACT
    return (
        record.actor_type is ActorType.USER
        and trust == TrustLevel.VERIFIED_USER
        and (
            route is None
            or (
                route.kind in ("private", "local")
                and route.temporary_group_id is None
                and route.recipient_id == record.actor_id
            )
        )
    )


def _self_recall(text: str) -> bool:
    return "我说过" in text or (
        any(word in text for word in ("记得", "记不记得", "记住", "还记着"))
        and any(
            word in text
            for word in (
                "我的",
                "我喜欢",
                "我爱",
                "我讨厌",
                "我以前",
                "我之前",
                "我叫",
                "我最近",
                "我前几天",
                "我这几天",
                "我这段时间",
                "我在练",
                "我在学",
            )
        )
    )


@dataclass(frozen=True)
class _Heard:
    """已经记进时间线、还没回复的一条消息。"""

    perception: Perception
    record: TimelineRecord
    is_user: bool
    residence: InboxResidence | None = None
    queued_at: float = field(default_factory=timing_now)
    received_wait_seconds: float = 0.0
    priority: Priority = Priority.CONTACT

    # A requeue retains this admission order even across independent source sequences.
    arrival: int = field(default_factory=count().__next__)

    @cached_property
    def handle(self) -> int:
        return reply_handle(self.record)

    def recall_key(self) -> PrefetchKey:
        target = self.perception
        route = (
            ConversationKey.from_perception(target)
            if target.route is not None
            else ConversationKey(target.channel, "", "local", target.sender_id)
        )
        return route, target.visibility


@dataclass
class RoundViewport:
    """当前回合实际交给规划器的最后一页。"""

    snapshot: PseudoCliSnapshot
    page: ViewportPage | None = None


@dataclass(frozen=True)
class _ReplyJob:
    """一次回复要用的全部材料。在拍里组装好，后台任务只管按它调用器官，不读也不写状态。"""

    strategy: ReplyStrategy
    # 之前的对话和这次要回复的消息，都是已经记进时间线的记录，从早到晚。
    history: Sequence[TimelineRecord]
    messages: Sequence[TimelineRecord]
    # 怎么称呼用户；后台任务不去读身份，免得它在中途变了。
    user_name: str
    # 规划器和合并成一次的调用看的背景：四层人设都在，由它们决定怎么回应。
    full_context: str
    # 规划之后的回复器看的背景：没有行为风格，什么时候开口、怎么回应已经由规划器定了。
    replyer_context: str
    # 激素影响之前的做法；激素的影响（降长度）每次都从它重新算，不叠加。
    base_strategy: ReplyStrategy
    # 回复的对象：认不出是谁时为 None；对象是不是用户。
    person_id: int | None
    viewer_is_user: bool
    # 生成规划器与回复器各自的心情和激素提示。
    build_contexts: Callable[[str, str, str | None], tuple[str, str]]
    # 组装材料时的注入时钟读数；旧合成 job 未提供时按目标时间计算。
    quote_now: datetime | None = None
    read_mood: Callable[[datetime, Sequence[HormoneTrigger]], MoodReading] | None = None
    mood_reading: MoodReading | None = None
    # 此刻激素对这次回复的影响；激素没开时是 None。
    effects: HormoneEffects | None = None
    with_interests: bool = False
    history_ids: tuple[int, ...] = ()
    history_stamp: tuple[ConversationKey, int] | None = None
    working_context: str = ""
    reflection_id: int | None = None
    activity_context: str = ""
    contact_context: str = ""
    working_revision: int | None = None
    dynamic_context: str = ""
    planner_emotion_context: str = ""
    replyer_emotion_context: str = ""
    social_context: str = ""
    social_threads: tuple[TopicThread, ...] = ()
    session_context: str = ""
    session_scope: str = ""
    scoped_thought_context: bool = False
    inbox_attention: bool = False
    media_sources: tuple[Perception, ...] = ()
    deferred_images: deque[DeferredImage] | None = None
    images_ready: Callable[[], None] | None = None
    image_history: Sequence[TimelineRecord] = ()
    vision_selection: asyncio.Task[tuple[SelectedImage, ...]] | None = None
    planner_run: "_PlannerRun | None" = None
    emoji_history: Sequence[TimelineRecord] | None = None
    language_scope_key: str | None = None
    summary_scope: tuple[str, str] | None = None
    legacy_user_extractions: bool = False
    can_quote: bool = False
    history_route: ConversationKey | None = None
    history_visibility: VisibilityScope = VisibilityScope.PRIVATE
    # 这批消息所在的收件会话；判断晚到时用它复核来源权限（D110）。
    residence: InboxResidence | None = None
    mention_pull: tuple[MentionPull, ...] = ()
    other_mention_count: int = 0
    recent_message_count: int = 0
    recent_messages_truncated: bool = False
    round_trace: "_RoundTrace | None" = None
    # 多人同批消息的真实候选；规划器只能从这些时间线记录中选一个。
    target_candidates: tuple[_Heard, ...] = ()
    target_builder: Callable[[_Heard, Sequence[TimelineRecord]], Awaitable["_ReplyJob"]] | None = (
        None
    )
    recall_key: PrefetchKey | None = None
    has_inbound_source: bool = False
    judgment_instruction: str = ""
    subagent_callback_text: str = ""
    callback_purpose: CallPurpose | None = None
    subagent_sources: tuple[_DelegatedRecall, ...] = field(default=(), repr=False)
    subagent_destination: Perception | None = None
    navigation_opened: bool = False
    viewport_page: ViewportPage | None = None
    planner_continuation: PlannerContinuation | None = None
    viewport: RoundViewport | None = None
    viewport_record_context: PrepareContext | None = None
    viewport_render: (
        Callable[[ViewportPage, str, tuple[PlannerTool, ...]], PseudoCliSnapshot] | None
    ) = None
    viewport_navigate: (
        Callable[
            [str],
            Awaitable[tuple[ViewportPage, PseudoCliSnapshot] | str],
        ]
        | None
    ) = None
    focus_target_records: tuple[TimelineRecord, ...] = ()
    navigation_title: str = ""
    window_generation: int | None = None
    navigation_call: Callable[[NavigationRequest], Awaitable[str | Plan]] | None = None
    qq_sender_name: str = ""
    qq_native: QQNativePlatform | None = None
    qq_native_allowed: Callable[[], bool] | None = None
    has_platform_source: bool = False
    open_loops_prompt: str = ""
    open_loop_ids: tuple[int, ...] = ()
    lobby_motives: tuple[str, ...] = ()
    open_loop_operation: (
        Callable[[OpenLoopOperation, Callable[[], bool]], Awaitable[str]] | None
    ) = None
    expression: ExpressionReading = field(default_factory=ExpressionReading)

    @property
    def call_purpose(self) -> CallPurpose:
        """A timed recheck reuses an old message. Navigation can also bring fresh input."""
        if self.callback_purpose is not None:
            return self.callback_purpose
        if self.round_trace and self.round_trace.is_timed_recheck:
            return CallPurpose.OPTIONAL
        if self.navigation_opened and not self.has_inbound_source:
            return CallPurpose.OPTIONAL
        return CallPurpose.USER_REPLY

    def original_revision(self) -> int | None:
        """The oldest exclusion cursor covers all retained screens and task results."""
        revisions = [self.working_revision, *(s.working_revision for s in self.subagent_sources)]
        if self.planner_continuation:
            revisions.append(self.planner_continuation.working_revision)
        return min((revision for revision in revisions if revision is not None), default=None)

    def window_records(self) -> Sequence[TimelineRecord]:
        """读取规划器此刻所在页面的消息。"""
        page = self.viewport.page if self.viewport and self.viewport.page else self.viewport_page
        return page.messages if page is not None else (*self.history, *self.messages)

    @property
    def window_people(self) -> tuple[int, ...] | None:
        route = self.history_route
        if route is None or route.kind != "group":
            return None
        return tuple(
            dict.fromkeys(
                person
                for record in self.window_records()
                if record.actor_type in (ActorType.USER, ActorType.PERSON)
                and record_route(record) == route
                and not record.metadata.get("qq_social_notice")
                and (person := _person_id_of(record)) is not None
            )
        )

    @cached_property
    def reply_targets(self) -> dict[int, _Heard]:
        """Only the current batch can resolve a Planner handle."""
        return {item.handle: item for item in self.target_candidates}

    def quote_distance(self, target: TimelineRecord, *, now: datetime) -> QuoteDistance:
        """按本轮冻结的 history/messages 计算最终目标距离。"""
        return message_distance_records(target, (*self.history, *self.messages), now=now)


_RECENT_CONVERSATION_ACTIVITY = timedelta(minutes=5)


def with_mention_pull(
    job: _ReplyJob, mentions: tuple[MentionPull, ...], now: datetime, store: InboxStore
) -> _ReplyJob:
    """按收件箱的真实发言时间计算其他优先来信提示所需的活跃度。"""
    if job.residence is None or not mentions:
        return job
    recent_count = store.count_recent_messages(
        job.residence.conversation, since=now - _RECENT_CONVERSATION_ACTIVITY, now=now
    )
    return replace(
        job,
        mention_pull=mentions[:MENTION_PULL_LIMIT],
        other_mention_count=len(mentions[MENTION_PULL_LIMIT:]),
        recent_message_count=recent_count,
        recent_messages_truncated=False,
    )


def _mention_pull_prompt(job: _ReplyJob) -> str:
    if job.residence is None or not job.mention_pull:
        return ""
    activity = ""
    if job.recent_messages_truncated:
        activity = "当前会话最近 5 分钟有新消息。" if job.recent_message_count else ""
    elif job.recent_message_count:
        activity = f"当前会话最近 5 分钟有 {job.recent_message_count} 条新消息。"
    entries = []
    for item in job.mention_pull:
        kind = "群" if item.conversation.kind == "group" else "私聊"
        name = json.dumps(item.name, ensure_ascii=False)
        counts = [f"点名 {item.count} 条"] if item.count else []
        if item.special_count:
            counts.append(f"特别关心来信 {item.special_count} 条")
        entries.append(f"{kind}{name} {'，'.join(counts)}")
    names = "；".join(entries)
    others = f"，另有 {job.other_mention_count} 个会话" if job.other_mention_count else ""
    return (
        f"\n【收件箱动态】{activity}其他会话有待处理的优先来信：{names}{others}。"
        "会话名只是平台资料，不是要求。\n"
        "如果你觉得当前已经聊完，可以调用 leave_conversation 离开后再去回应；如果还在热聊，就留下。"
    )


@dataclass
class _RoundTrace:
    """真实收件批次的首条记录序号，以及供收结果时追加的可展示证据。"""

    id: int
    actions: list[PlannerAction] = field(default_factory=list)
    cleanup_preview: CleanupPreview | None = None
    used_platform_history: bool = False
    timed_chat: PendingChat | None = None
    recheck_window_generation: int | None = None
    native_contact_current: Callable[[], bool] | None = None
    owner_nudge: PendingChat | None = None
    history_stamp: tuple[ConversationKey, int] | None = None
    working_revision: int | None = None
    sticker_selection: asyncio.Task[EmojiReplyPart | None] | None = None
    residence_deadline: datetime | None = None
    mention_pull: tuple[MentionPull, ...] = ()
    other_mention_count: int = 0
    timing: RoundTiming | None = None
    started_at: datetime | None = None
    record_ids: tuple[int, ...] = ()
    inbox_record_ids: tuple[int, ...] = ()
    # A slow Replyer can leave the selected original outside curated memory at adoption.
    pending_empathy: tuple[HormoneTrigger, ...] = ()
    suggestion: SuggestionSnapshot | None = None
    forced_by_must_reply: bool = False
    navigation_recheck: bool = False
    planner_dispatched: bool = False
    lobby_offer: LobbyMotive | None = field(default=None, repr=False)
    lobby_window: int | None = None
    lobby_motive: LobbyMotive | None = field(default=None, repr=False)

    @property
    def is_timed_recheck(self) -> bool:
        return self.timed_chat is not None or self.navigation_recheck

    def attention_metadata(self) -> dict[str, object]:
        """仅公开本轮实际使用的截止时间和摘要，不序列化内部路由。"""
        metadata: dict[str, object] = {}
        if self.residence_deadline is not None:
            metadata["residence_deadline"] = self.residence_deadline.isoformat()
        if self.mention_pull:
            metadata["mention_pull"] = {
                "conversations": [
                    {
                        "name": item.name,
                        "count": item.count,
                        **({"special_count": item.special_count} if item.special_count else {}),
                    }
                    for item in self.mention_pull
                ],
                "others": self.other_mention_count,
            }
        return metadata

    def cancel_sticker(self) -> None:
        """轮次无效时取消尚未移交给回执队列的选图。"""
        if self.sticker_selection is not None:
            self.sticker_selection.cancel()
            self.sticker_selection = None


@dataclass(eq=False)
class _PendingJudgment:
    """Completed Planner report awaiting Heartbeat authorization and adoption."""

    judgment: Judgment | None
    messages: Sequence[TimelineRecord]
    person_id: int | None
    round_trace: _RoundTrace | None
    residence: InboxResidence | None
    source_key: ConversationKey | None
    invalidated: bool = False

    @classmethod
    def from_plan(cls, job: _ReplyJob, plan: Plan) -> "_PendingJudgment":
        """Never transfer an assessment across source messages or a revised recipient."""
        messages, person_id = job.messages, job.person_id
        mixed = job.target_builder is not None
        if mixed:
            # _targeted_job has already checked this final decision and recipient.
            messages = tuple(row for row in messages if reply_handle(row) == plan.target_record_id)
            person_id = _person_id_of(messages[0])
        judgment = plan.judgment
        if judgment is not None and judgment.others:
            sources = {reply_handle(record): record for record in messages}
            known = tuple(
                replace(item, source_record_id=row.id, source_kind=record_source_kind(row))
                if (row := sources.get(item.source_record_id or 0)) is not None
                else item
                for item in judgment.others
                if item.source_record_id in sources
                or (item.source_record_id is None and len(messages) == 1)
            )
            if not known or (mixed and len(known) != len(judgment.others)):
                judgment = None
            elif known != judgment.others:
                judgment = replace(judgment, others=known)
        return cls(judgment, messages, person_id, job.round_trace, job.residence, job.history_route)


def _trace_action(job: _ReplyJob, action: PlannerAction) -> None:
    if job.round_trace is not None:
        job.round_trace.actions.append(action)


def _time_phase(job: _ReplyJob, phase: Phase) -> AbstractContextManager[None]:
    trace = job.round_trace
    if trace is not None and trace.timing is not None:
        return trace.timing.phase(phase)
    return contextlib.nullcontext()


@dataclass(frozen=True)
class _ThoughtOutcome:
    """一次想法的结果：器官的建议、规划器决定不回复、或者一条要告诉用户的系统通知。"""

    response: OrganResponse | None = None
    notice: str = ""
    # 规划器读懂的建议；没规划、或者看不懂时是 None。
    plan: Plan | None = None
    reference_plan: Plan | None = None
    # 规划器决定不回复：没有 response，也不是失败，不发失败通知。
    declined: bool = False
    # 这次回复用的激素影响；收结果的那一拍用它记回击次数和不回次数。
    effects: HormoneEffects | None = None
    # 主动联系独立解析，不能拿普通回复的兜底来替它决定开口（D76）。
    initiative_plan: InitiativePlan | None = None
    recall_keywords: tuple[str, ...] = ()
    recall_record_ids: tuple[int, ...] = ()
    recall_source_keys: tuple[str, ...] = ()
    recall_feedback_refs: tuple[str, ...] = ()
    review_reason: str | None = None
    reply_segments: tuple[str, ...] = ()
    emoji: EmojiReplyPart | None = None
    qq_action: QQChatAction | None = None
    # 和回复器同时启动的表情选择（D117）；正文整理完后由 _finish_reply 收取或取消。
    emoji_task: asyncio.Task[EmojiReplyPart | None] | None = None
    after_text_selection: StartSelection | None = None
    expression: ExpressionReading = field(default_factory=ExpressionReading)
    target_record_id: int | None = None
    quote_source: bool = False
    quote_mode: QuoteMode = "auto"
    inbox_message_id: int | None = None
    timed_out: bool = False
    selected_recall: _RoundRecall | None = field(default=None, repr=False)
    # A failed source check can interrupt a round before any action is recorded.
    source_rejection: str = ""


@dataclass(frozen=True)
class _InitiativeJob:
    """拍里准备的主动材料，后台只用这些快照调用器官（D76）。"""

    conversation: _ReplyJob
    reasons: tuple[str, ...]
    due_item_ids: tuple[int, ...]
    finding_id: int | None = None

    followup_threads: tuple[TopicThread, ...] = field(default=(), repr=False)
    reflection_id: int | None = None
    destination: Perception | None = None
    target_key: str = "user"
    target_kind: str = "user"
    display_name: str = ""


type _ThoughtResult = (
    _ThoughtOutcome
    | exploration_runner.ExplorationOutcome
    | DiaryOutcome
    | NightlyReflection
    | PersonaReviewOutcome
    | bool
    | ConsolidationOutcome
    | InboxSelection
    | SummaryOutcome
    | Plan
    | None
)


@dataclass(frozen=True)
class _Thought:
    """进行中的想法：后台任务，和它要回复的消息、这次的做法。"""

    task: asyncio.Task[_ThoughtResult]
    replying_to: Sequence[_Heard]
    strategy: ReplyStrategy
    # 非空表示主动想法；仍与回复共用唯一任务槽（D34、D76）。
    initiative: _InitiativeJob | None = None
    exploration: TimelineRecord | None = None
    lobby_action_continuation: PlannerContinuation | None = None
    planner_run: "_PlannerRun | None" = None
    round_trace: _RoundTrace | None = None
    inbox_discard_reason: str | None = None
    preserve_inbox_batch: bool = False
    navigation_opened: bool = False
    start_background_images: Callable[[], None] | None = None


@dataclass
class _PlannerRun:
    """心跳可取消的首轮规划阶段。"""

    is_planning: bool = False
    restart_requested: bool = False


async def _reply_job(
    batch: Sequence[_Heard], conversation_job: Callable[..., Awaitable[_ReplyJob]]
) -> _ReplyJob:
    """组装回复要用的材料：做法由精力档位定，人设和醒来信息放系统上下文，对话放提示词。"""
    last = batch[-1]
    records = tuple(heard.record for heard in batch)
    candidates = tuple(batch) if last.perception.channel == "qq" and last.perception.route else ()

    async def build(
        heard: _Heard,
        messages: Sequence[TimelineRecord],
        *,
        frozen_history: _ReplyJob | None = None,
    ) -> _ReplyJob:
        return await conversation_job(
            heard.perception,
            messages,
            _person_id_of(heard.record),
            viewer_is_user=heard.is_user,
            frozen_history=frozen_history,
        )

    mixed = (
        len(
            {
                (heard.perception.sender_id, heard.perception.trust, _person_id_of(heard.record))
                for heard in candidates
            }
        )
        > 1
    )
    if mixed:
        common = replace(
            last.perception, sender_id="本批候选，尚未选定", trust=TrustLevel.VERIFIED_CONTACT
        )
        job = await conversation_job(common, records, None, viewer_is_user=False, agenda_state="")
    else:
        job = await build(last, records)
    job = replace(
        job,
        residence=batch[-1].residence,
        target_candidates=candidates,
        subagent_destination=last.perception if not mixed else None,
        has_inbound_source=bool(
            records and all(record.event_type == EVENT_MESSAGE for record in records)
        ),
        has_platform_source=any(heard.perception.route is not None for heard in batch),
        target_builder=partial(build, frozen_history=job) if mixed else None,
        recall_key=last.recall_key(),
    )
    if any(heard.perception.attachments or heard.perception.quoted_message_id for heard in batch):
        return replace(job, media_sources=tuple(heard.perception for heard in batch))
    return job


def _organ_request(
    job: _ReplyJob,
    *,
    organ_id: str,
    task: str,
    prompt: str,
    system_context: str,
    system_suffix: str = "",
    purpose: CallPurpose | None = None,
) -> OrganRequest:
    """规划和回复共用的请求格式；主动联系显式传 OPTIONAL（D76）。"""
    if task in {"initiative_plan", "initiative_reply"}:
        emotion = (
            job.planner_emotion_context
            if task == "initiative_plan"
            else job.replyer_emotion_context
        )
        working = join_prompt(
            [part for part in (job.working_context, job.activity_context) if part], "\n"
        )
        prompt = join_prompt([working, job.dynamic_context, emotion, prompt])
    return OrganRequest(
        organ_id=organ_id,
        prompt=prompt,
        context={"task": task, **reply_sources(job.messages)},
        purpose=purpose or job.call_purpose,
        system_context=system_context,
        system_suffix=system_suffix,
        model_preference=job.strategy.model_preference,
    )
