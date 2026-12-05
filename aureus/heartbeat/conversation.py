"""从主循环搬来的对话流程；拍里准备材料，后台只调用器官（D80）。"""

import asyncio
import contextlib
import json
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, tzinfo
from functools import partial
from hashlib import sha256
from uuid import uuid4

from aureus.agenda import AgendaStore
from aureus.agenda.findings import FindingStore
from aureus.agenda.interests import InterestStore
from aureus.attention import SummaryOutcome, WorkingMemory
from aureus.body import Body, BodyReading
from aureus.common import (
    AttentionDriftConfig,
    Clock,
    EmpathyConfig,
    HeartbeatConfig,
    JudgeConfig,
    LanguageConfig,
    MemoryConfig,
    PeopleConfig,
    StyleGuardConfig,
    VisionConfig,
)
from aureus.common.config import SpeechRulesConfig
from aureus.heartbeat import exploration_runner, interest_changes
from aureus.heartbeat.body_summary import ROLEPLAY_NOTE, describe_body_state, describe_judge_body
from aureus.heartbeat.chat_history import CHAT_EVENTS, ChatHistory, record_route
from aureus.heartbeat.chat_play import followup_emotion, group_repeat
from aureus.heartbeat.chat_plugins import ChatPluginTools, ChatRequest, PendingChat
from aureus.heartbeat.context import (
    build_attention_drift_block,
    build_judge_context,
    build_judge_prompt,
    build_plan_prompt,
    build_reply_request,
    build_system_context,
    prompt_speakers,
)
from aureus.heartbeat.diary_runner import DiaryOutcome
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.emoji_followups import StartSelection
from aureus.heartbeat.emoji_match import EmojiImageMatcher
from aureus.heartbeat.emoji_selection import EMOJI_CONTEXT_LIMIT, EmojiSelector
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
    EVENT_MESSAGE,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.heuristic_recall import (
    HeuristicRecallPayload,
    HeuristicRecallPrefetch,
    HeuristicRecallResult,
    PersonProfileSummary,
    PrefetchKey,
    format_heuristic_recall,
)
from aureus.heartbeat.history_retention import CleanupPreview, HistoryRetention
from aureus.heartbeat.inbox_attention import (
    MENTION_PULL_LIMIT,
    InboxResidence,
    InboxSelection,
    MentionPull,
)
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.judging import SENDER_SUBJECT, Judgment, parse_judgment
from aureus.heartbeat.language_runner import local_language_scope, speaker_key
from aureus.heartbeat.memory_consolidation import ConsolidationOutcome
from aureus.heartbeat.memory_summary_source import summary_scope_for
from aureus.heartbeat.monologue import GlobalMonologueBuffer, InnerMonologueEntry, MonologueAction
from aureus.heartbeat.nightly_reflection import NightlyReflection
from aureus.heartbeat.people_context import (
    format_candidate_social_context,
    format_people_context_group,
    format_social_context,
)
from aureus.heartbeat.perception import (
    Perception,
    QQChatAction,
    TrustLevel,
)
from aureus.heartbeat.persona_growth_runner import PersonaReviewOutcome
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig, estimate_tokens, tool_directory
from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    PlatformAction,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning import (
    EmojiIntent,
    InitiativePlan,
    Plan,
    ReplyLength,
    clean_text,
)
from aureus.heartbeat.platform_history import HistoryQuery, PlatformHistory
from aureus.heartbeat.quote_distance import QuoteDistance, message_distance_records, should_quote
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.heartbeat.recall import (
    MAX_RECALL_CHARS,
    format_recall_hits,
    heuristic_keywords,
    merge_recall_results,
)
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_segments import ReplyDraft, prepare_reply, strip_terminal_period
from aureus.heartbeat.reply_strategy import ReplyStrategy, judge_allowed
from aureus.heartbeat.round_timing import Phase, RoundTiming, timing_now
from aureus.heartbeat.round_trace import CURRENT_TRACE, SuggestionSnapshot
from aureus.heartbeat.session_notes import NoteChange, NoteRejectedError, SessionSettingsStore
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.speech_rules import (
    FACT_BOUNDARY,
    fact_anomaly,
    speech_rule_group,
    speech_rules_text,
)
from aureus.heartbeat.style_guard import apply_style_guard
from aureus.heartbeat.vision_selection import SelectedImage, select_vision_images, visible_images
from aureus.hormones import (
    HormoneEffects,
    Hormones,
    HormoneTrigger,
    kind_enabled,
    make_triggers_from_empathy,
    make_triggers_from_judgment,
)
from aureus.identity import Identity, IdentityLayer
from aureus.memory import (
    EmojiStore,
    ExpressionVectorIndex,
    LanguageKind,
    LanguageStore,
    MemoryHit,
    MemoryIndex,
)
from aureus.mood import MoodReading
from aureus.organs import (
    CallPurpose,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankRequest,
    RerankResponse,
    join_prompt,
)
from aureus.people import AffinityBook, PeopleDirectory, Person, PersonRecallGroup
from aureus.people.social_ledger import SocialLedger
from aureus.safety import (
    CallRejectedError,
)
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

logger = logging.getLogger(__name__)

_DEFAULT_STRANGER_AFFINITY = PeopleConfig().stranger_affinity
_REVIEW_SENTINEL_PREFIX = "reply_review_"
_MAX_REVIEW_REASON_CHARS = 500
_PREFETCH_PROFILE_LIMIT = 2
type _Recall = tuple[tuple[str, ...], Sequence[MemoryHit]]
type _Recalled = tuple[_Recall, ...]


class _SummaryRecallChangedError(Exception):
    """本轮器官已接触的派生事实不再可用。"""


@dataclass
class _RoundRecall:
    """只跟踪本轮提示词中实际交给规划器的派生事实。"""

    automatic: _Recall | None = None
    heuristic: HeuristicRecallResult | None = None
    seen: list[MemoryHit] = field(default_factory=list)


def recent_dialogue(
    timeline: TimelineDatabase, *, visibility: VisibilityScope | None, limit: int
) -> Sequence[TimelineRecord]:
    """取回复上下文中的最近对话，按序号升序返回；网页分隔线也用这份查询（D84）。"""
    return timeline.query(
        TimelineQuery(event_type=EVENT_MESSAGE, visibility=visibility, latest=True, limit=limit)
    )


def _person_id_of(record: TimelineRecord) -> int | None:
    """这条消息是哪个人发的（人物 ID）；认不出是谁时是 None。"""
    person_id = record.metadata.get("person_id")
    if isinstance(person_id, int) and not isinstance(person_id, bool):
        return person_id
    return None


def _self_recall(text: str) -> bool:
    return "我说过" in text or (
        any(word in text for word in ("记得", "记不记得", "记住", "还记着"))
        and any(
            word in text
            for word in ("我的", "我喜欢", "我爱", "我讨厌", "我以前", "我之前", "我叫")
        )
    )


def _same_judge_source(record: TimelineRecord, target: Perception) -> bool:
    """判断用的历史只取同一个会话，不使用工作记忆中的跨会话材料。"""
    metadata, route = record.metadata, target.route
    if record.visibility is not target.visibility or metadata.get("channel") != target.channel:
        return False
    if route is None:
        return metadata.get("account_id") is None
    return (
        metadata.get("account_id") == route.account_id
        and metadata.get("recipient_id") == route.recipient_id
        and metadata.get("message_type") == route.kind
        and metadata.get("temporary_group_id") == route.temporary_group_id
    )


@dataclass(frozen=True)
class _Heard:
    """已经记进时间线、还没回复的一条消息。"""

    perception: Perception
    record: TimelineRecord
    is_user: bool
    residence: InboxResidence | None = None
    queued_at: float = field(default_factory=timing_now)

    def recall_key(self) -> PrefetchKey:
        target = self.perception
        route = (
            ConversationKey.from_perception(target)
            if target.route is not None
            else ConversationKey(target.channel, "", "local", target.sender_id)
        )
        return route, target.visibility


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
    # 判断器官看的背景：两层人格和允许附加的本轮自身读数（D68、3.15）。
    judge_context: str
    # 判断器官要带的之前的对话；已经按 [judge] context_messages 截好。
    judge_history: Sequence[TimelineRecord]
    # 激素影响之前的做法；激素的影响（降长度）每次都从它重新算，不叠加。
    base_strategy: ReplyStrategy
    # 回复的对象：认不出是谁时为 None；对象是不是用户。
    person_id: int | None
    viewer_is_user: bool
    # 把激素的文字（规划器和合并调用用的、回复器用的）放进系统上下文，返回两份新的上下文。
    build_contexts: Callable[[str, str, str | None], tuple[str, str]]
    # 组装材料时的注入时钟读数；旧合成 job 未提供时按目标时间计算。
    quote_now: datetime | None = None
    read_mood: Callable[[datetime, Sequence[HormoneTrigger]], MoodReading] | None = None
    mood_reading: MoodReading | None = None
    empathy_detail_for_all: bool = False
    # 此刻激素对这次回复的影响；激素没开时是 None。
    effects: HormoneEffects | None = None
    with_interests: bool = False
    history_ids: tuple[int, ...] = ()
    working_context: str = ""
    people_history: PersonRecallGroup | None = None
    social_context: str = ""
    session_context: str = ""
    session_scope: str = ""
    inbox_attention: bool = False
    media_sources: tuple[Perception, ...] = ()
    image_history: Sequence[TimelineRecord] = ()
    selected_images: tuple[SelectedImage, ...] = ()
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
    has_platform_source: bool = False
    boredom_state: str = ""

    def quote_distance(self, target: TimelineRecord, *, now: datetime) -> QuoteDistance:
        """按本轮冻结的 history/messages 计算最终目标距离。"""
        return message_distance_records(target, (*self.history, *self.messages), now=now)


_RECENT_CONVERSATION_ACTIVITY = timedelta(minutes=5)


def with_mention_pull(
    job: _ReplyJob, mentions: tuple[MentionPull, ...], now: datetime
) -> _ReplyJob:
    """冻结本轮摘要，只在现有上下文里统计当前会话的真实发言。"""
    if job.residence is None or not mentions:
        return job
    since = now - _RECENT_CONVERSATION_ACTIVITY
    messages = {
        record.id: record.timestamp
        for record in (*job.history, *job.messages)
        if record.event_type == EVENT_MESSAGE
        and not record.metadata.get("delivery_status")
        and not record.metadata.get("qq_social_notice")
        and record_route(record) == job.residence.conversation
    }
    recent_count = sum(since <= timestamp <= now for timestamp in messages.values())
    limit_reached = len(job.history) + len(job.messages) >= job.strategy.message_limit
    return replace(
        job,
        mention_pull=mentions[:MENTION_PULL_LIMIT],
        other_mention_count=len(mentions[MENTION_PULL_LIMIT:]),
        recent_message_count=recent_count,
        recent_messages_truncated=bool(limit_reached and recent_count == len(messages)),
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
        "如果你觉得当前已经聊完，可以设置 stay_in_conversation=false 去回应；如果还在热聊，就留下。"
    )


@dataclass(frozen=True)
class _JudgeAttempt:
    """一次判断的结果：读懂了就有 judgment，否则 failure 写没判断出来的原因（D68 第 8 条）。"""

    judgment: Judgment | None = None
    failure: str = ""


@dataclass
class _RoundTrace:
    """真实收件批次的首条记录序号，以及供收结果时追加的可展示证据。"""

    id: int
    actions: list[PlannerAction] = field(default_factory=list)
    cleanup_preview: CleanupPreview | None = None
    used_platform_history: bool = False
    timed_chat: PendingChat | None = None
    owner_nudge: PendingChat | None = None
    history_stamp: tuple[ConversationKey, int] | None = None
    action_history: dict[int, str] = field(default_factory=dict)
    sticker_selection: asyncio.Task[EmojiReplyPart | None] | None = None
    residence_deadline: datetime | None = None
    mention_pull: tuple[MentionPull, ...] = ()
    other_mention_count: int = 0
    timing: RoundTiming | None = None
    started_at: datetime | None = None
    record_ids: tuple[int, ...] = ()
    suggestion: SuggestionSnapshot | None = None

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
    """还在后台跑、或跑完还没被心跳收取的判断（D110、D117）。

    判断和回复各走各的：回复交付后这里仍可保留，下一拍由心跳复核来源权限和轮次后
    再写状态；轮次被抢占、重开、撤权、急停或关闭时由心跳取消并丢弃结果。
    """

    task: asyncio.Task[_JudgeAttempt | None]
    messages: Sequence[TimelineRecord]
    person_id: int | None
    round_trace: _RoundTrace | None
    residence: InboxResidence | None
    source_key: ConversationKey | None
    invalidated: bool = False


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
    target_record_id: int | None = None
    quote_source: bool = False
    timed_out: bool = False


@dataclass(frozen=True)
class _InitiativeJob:
    """拍里准备的主动材料，后台只用这些快照调用器官（D76）。"""

    conversation: _ReplyJob
    reasons: tuple[str, ...]
    social_need: float | None
    due_item_ids: tuple[int, ...]
    finding_id: int | None = None

    thread_followup: bool = False


@dataclass(frozen=True)
class _Thought:
    """进行中的想法：后台任务，和它要回复的消息、这次的做法。"""

    task: (
        asyncio.Task[_ThoughtOutcome]
        | asyncio.Task[exploration_runner.ExplorationOutcome]
        | asyncio.Task[DiaryOutcome]
        | asyncio.Task[NightlyReflection]
        | asyncio.Task[PersonaReviewOutcome]
        | asyncio.Task[bool]
        | asyncio.Task[ConsolidationOutcome]
        | asyncio.Task[InboxSelection]
        | asyncio.Task[SummaryOutcome]
    )
    replying_to: Sequence[_Heard]
    strategy: ReplyStrategy
    # 非空表示主动想法；仍与回复共用唯一任务槽（D34、D76）。
    initiative: _InitiativeJob | None = None
    exploration: TimelineRecord | None = None
    planner_run: "_PlannerRun | None" = None
    round_trace: _RoundTrace | None = None
    inbox_discard_reason: str | None = None
    preserve_inbox_batch: bool = False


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
    purpose: CallPurpose = CallPurpose.USER_REPLY,
) -> OrganRequest:
    """规划和回复共用的请求格式；主动联系显式传 OPTIONAL（D76）。"""
    if job.working_context and task in {"plan", "initiative_plan", "initiative_reply"}:
        prompt = join_prompt([job.working_context, prompt])
    return OrganRequest(
        organ_id=organ_id,
        prompt=prompt,
        context={"task": task, "in_reply_to": [record.id for record in job.messages]},
        purpose=CallPurpose.OPTIONAL if job.round_trace and job.round_trace.timed_chat else purpose,
        system_context=system_context,
        model_preference=job.strategy.model_preference,
    )


class ConversationFlow:
    """对话共用的调用依赖；每次的身份和身体材料由拍里显式传入。"""

    def __init__(
        self,
        *,
        clock: Clock,
        timeline: TimelineDatabase,
        config: HeartbeatConfig,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        timezone: tzinfo | None,
        judge: JudgeConfig | None,
        hormones: Hormones | None,
        affinity: AffinityBook | None,
        empathy: EmpathyConfig | None,
        empathy_focus: EmpathyFocus,
        agenda: AgendaStore | None,
        memory: MemoryIndex | None = None,
        emoji_store: EmojiStore | None = None,
        memory_config: MemoryConfig | None = None,
        language: LanguageStore | None = None,
        language_config: LanguageConfig | None = None,
        expression_index: ExpressionVectorIndex | None = None,
        people: PeopleDirectory | None = None,
        people_config: PeopleConfig | None = None,
        social_ledger: SocialLedger | None = None,
        session_settings: SessionSettingsStore | None = None,
        working_memory: WorkingMemory | None = None,
        platform_history: PlatformHistory | None = None,
        history_retention: HistoryRetention | None = None,
        inbox_store: InboxStore | None = None,
        vision: VisionConfig | None = None,
        attention_drift: AttentionDriftConfig,
        style_guard: StyleGuardConfig | None = None,
        speech_rules: SpeechRulesConfig | None = None,
    ) -> None:
        self._clock, self._timeline, self._config = clock, timeline, config
        self._monologue = GlobalMonologueBuffer()
        self._last_tool_summary = ""
        self._attention_drift = attention_drift
        self._style_guard = style_guard or StyleGuardConfig()
        self._speech_rules = speech_rules or SpeechRulesConfig()
        self.inbox_store = inbox_store
        self.vision = vision or VisionConfig()
        self.vision_organs: frozenset[str] = frozenset()
        self.chat_plugins = (
            ChatPluginTools(inbox_store, clock, config)
            if inbox_store and not config.roleplay_mode
            else None
        )
        self.qq_actions_enabled = False
        self.qzone: QzonePlatform | None = None
        self._call, self._timezone = call, timezone
        self.inbox_media = InboxMedia(
            call,
            emoji_store,
            inbox_store,
            robot_sender=people.is_robot_account if people else None,
            image_matcher=(
                EmojiImageMatcher(emoji_store, call, config, lambda: ())
                if emoji_store is not None and config.qq_emoji_inbound_match_enabled
                else None
            ),
            image_match_enabled=config.qq_emoji_inbound_match_enabled,
            collect_emojis=config.qq_emoji_collection_enabled,
        )
        self._judge, self._hormones, self._affinity = judge, hormones, affinity
        self._empathy, self._empathy_focus, self._agenda = empathy, empathy_focus, agenda
        self._judge_missing_logged = False
        self._memory = memory
        self._emoji_store = emoji_store
        self.emoji_selector = (
            EmojiSelector(emoji_store, call, clock, config, timezone)
            if config.qq_emoji_selection_enabled and emoji_store is not None
            else None
        )
        self._memory_config = memory_config or MemoryConfig()
        self.heuristic_prefetch = HeuristicRecallPrefetch(clock)
        self.impression_allowed: Callable[[], bool] = lambda: False
        self.has_text_embedding = False
        self.knowledge_space: str | None = None
        self.has_fast_model = False
        self.has_memory_reranker = False
        self._language = language
        self._language_config = language_config or LanguageConfig()
        self.expression_recall = (
            ExpressionRecall(language, expression_index, self._language_config, call)
            if language is not None and expression_index is not None
            else None
        )
        self._people = people
        self._people_config = people_config or PeopleConfig()
        self._social_ledger = social_ledger
        self._session_settings = session_settings
        self._working_memory = working_memory
        self.platform_history = platform_history
        self.history_retention = history_retention
        self.chat_history = ChatHistory(timeline, inbox_store, self._route_allowed)
        if working_memory is not None:
            working_memory.project = self.chat_history.project
            working_memory.revision = self.chat_history.global_revision

    def restore_monologue(self, now: datetime) -> None:
        """醒来时恢复全局最近的角色自白。"""
        if self._config.inner_monologue_enabled:
            self._monologue.restore(
                self._timeline, now, max_age_seconds=self._config.inner_monologue_max_age_seconds
            )

    def _recent_monologues(self, plan: Plan) -> tuple[InnerMonologueEntry, ...]:
        if self._config.inner_monologue_enabled:
            return self._monologue.recent(
                self._clock.now(),
                max_age_seconds=self._config.inner_monologue_max_age_seconds,
                reply_event_id=plan.monologue_event_id,
            )
        return ()

    def _monologue_reference(self, plan: Plan) -> str:
        parts = []
        if self._config.inner_monologue_enabled:
            parts.append(
                self._monologue.format_for_replyer(
                    self._clock.now(),
                    max_age_seconds=self._config.inner_monologue_max_age_seconds,
                    reply_event_id=plan.monologue_event_id,
                )
            )
        if plan.monologue:
            parts.append(
                "【本次回复的内心独白】\n"
                "按这个意思自然说出来，可以自行组织措辞。不要直接复述独白或透露私人细节。\n"
                f"{plan.monologue}"
            )
        return "\n\n".join(filter(None, parts))

    async def record_platform_monologue(
        self, turn_id: str, action: MonologueAction, text: str
    ) -> int | None:
        """QQ 空间沿用对话的同一个独白缓冲。"""
        if self._config.inner_monologue_enabled:
            return await self._write_monologue(turn_id, "QQ空间", action, text)
        return None

    async def _record_monologue(self, job: _ReplyJob, action: MonologueAction, text: str) -> int:
        route = job.history_route
        if route is None:
            label = "网页" if job.messages[-1].metadata.get("channel") == "web" else "本地"
        elif route.kind == "group":
            label = f"群·{route.recipient_id}"
        else:
            label = "私聊"
        turn_id = str(job.round_trace.id if job.round_trace is not None else job.messages[0].id)
        return await self._write_monologue(turn_id, label, action, text)

    async def _write_monologue(
        self, turn_id: str, label: str, action: MonologueAction, text: str
    ) -> int:
        record = await self._timeline.async_append(
            event_type=EVENT_INNER_MONOLOGUE,
            content=text,
            actor_type=ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"turn_id": turn_id, "action_kind": action, "conversation_label": label},
        )
        self._monologue.push(
            InnerMonologueEntry(turn_id, record.timestamp, label, action, text, record.id)
        )
        return record.id

    def _route_allowed(self, key: ConversationKey) -> bool:
        history = self.platform_history
        return history is None or history.allows is None or history.permits(key)

    def prefetch_recall(self, batch: Sequence[_Heard]) -> None:
        """在入队时启动检索；调用方不等待 SQLite 或嵌入器。"""
        last = batch[-1]
        key = last.recall_key()
        profiles = self._can_recall_profiles()
        if not (profiles or self._can_recall()) or not self._route_allowed_for_recall(key):
            return
        target = last.perception
        summary_scope = summary_scope_for(
            target.channel,
            target.sender_id,
            target.trust,
            target.visibility,
            key[0].language_scope_key() if target.route else None,
        )
        legacy_user_extractions = (
            target.channel == "terminal"
            and last.is_user
            and target.visibility is VisibilityScope.USER_ONLY
        )

        async def load(
            words: tuple[str, ...], records: tuple[TimelineRecord, ...]
        ) -> HeuristicRecallPayload:
            impression = (
                await self.heuristic_prefetch.impression(
                    key,
                    records,
                    self._memory_config,
                    lambda: (
                        self.has_fast_model
                        and self.impression_allowed()
                        and self._route_allowed_for_recall(key)
                    ),
                    self._call,
                )
                if self._can_recall() and self._memory_config.heuristic_recall_enabled
                else None
            )
            return await self._load_heuristic(
                words,
                records,
                key,
                tuple(record.id for record in records),
                summary_scope,
                legacy_user_extractions,
                impression=impression,
            )

        self.heuristic_prefetch.start(
            key,
            [heard.record for heard in batch],
            load,
            with_profiles=profiles
            and any(heard.record.actor_type is ActorType.PERSON for heard in batch),
            with_impression=(
                self.has_fast_model
                and self._memory_config.heuristic_impression_enabled
                and self.impression_allowed()
            ),
        )

    def _route_allowed_for_recall(self, key: PrefetchKey) -> bool:
        return key[0].kind == "local" or self._route_allowed(key[0])

    def _can_recall_profiles(self) -> bool:
        return bool(
            self._people is not None
            and self._people_config.history_in_reply_enabled
            and self._memory_config.heuristic_recall_enabled
            and self._memory_config.heuristic_profile_max_results
        )

    def _profile_summaries(
        self, records: Sequence[TimelineRecord], key: PrefetchKey
    ) -> tuple[PersonProfileSummary, ...]:
        if self._people is None:
            return ()
        summaries: list[PersonProfileSummary] = []
        seen: set[int] = set()
        for record in records:
            person_id = _person_id_of(record)
            if (
                record.actor_type is not ActorType.PERSON
                or not record.actor_id
                or record.visibility is not key[1]
                or person_id is None
                or person_id in seen
                or record.metadata.get("qq_social_notice")
                or record.metadata.get("channel") != key[0].platform
                or (key[0].kind != "local" and record_route(record) != key[0])
            ):
                continue
            try:
                result = self._profile_group_for_account(key[0].platform, record.actor_id)
            except Exception as error:
                logger.warning("启发式画像读取失败，原因类型：%s", type(error).__name__)
                continue
            if result is None or result[0].id != person_id:
                continue
            person, group = result
            name = " ".join(person.name.split()).replace("【", "［").replace("】", "］")[:48]
            summary = PersonProfileSummary(
                person_id,
                record.actor_id,
                name or "联系人",
                group.platforms,
                group.common.get("relationship_state", ""),
                self._memory_config.heuristic_profile_chars,
            )
            if not summary.text:
                continue
            summaries.append(summary)
            seen.update(group.person_ids)
            if len(summaries) >= min(
                _PREFETCH_PROFILE_LIMIT, self._memory_config.heuristic_profile_max_results
            ):
                break
        return tuple(summaries)

    def _profile_group_for_account(
        self, platform: str, account_id: str
    ) -> tuple[Person, PersonRecallGroup] | None:
        if self._people is None:
            return None
        return self._people.recall_group_for_account(
            platform,
            account_id,
            use_local_aliases=self._people_config.profile_alias_maintenance_in_reply_enabled,
            use_local_content=self._people_config.profile_content_maintenance_in_reply_enabled,
        )

    def _current_profile_summaries(
        self, key: PrefetchKey, profiles: tuple[PersonProfileSummary, ...]
    ) -> tuple[PersonProfileSummary, ...]:
        """消费前复核已预取的账号和平台原件；绝不借机加入新材料。"""
        verified: list[PersonProfileSummary] = []
        seen: set[int] = set()
        for profile in profiles:
            if profile.person_id in seen:
                continue
            try:
                current = self._profile_group_for_account(key[0].platform, profile.account_id)
            except sqlite3.Error as error:
                logger.warning("启发式画像归属复核失败，原因类型：%s", type(error).__name__)
                continue
            if current is None or current[0].id != profile.person_id:
                continue
            _, group = current
            platforms = tuple(item for item in profile.platforms if item in group.platforms)
            relationship_state = group.common.get("relationship_state", "")
            summary = replace(
                profile,
                platforms=platforms,
                relationship_state=relationship_state
                if relationship_state == profile.relationship_state
                else "",
            )
            if summary.text:
                seen.update(group.person_ids)
                verified.append(summary)
        return tuple(verified)

    async def _load_heuristic(
        self,
        words: tuple[str, ...],
        records: tuple[TimelineRecord, ...],
        key: PrefetchKey,
        exclude_ids: tuple[int, ...],
        summary_scope: tuple[str, str] | None,
        legacy_user_extractions: bool,
        *,
        impression: str | None = None,
    ) -> HeuristicRecallPayload:
        if not self._route_allowed_for_recall(key):
            return HeuristicRecallPayload()

        async def memory() -> tuple[tuple[MemoryHit, ...], tuple[MemoryHit, ...]]:
            if (
                not (words or impression)
                or not self._can_recall()
                or not (
                    self._memory_config.heuristic_recall_enabled
                    or _self_recall(records[-1].content)
                )
            ):
                return (), ()
            person_id = _person_id_of(records[-1])
            if _self_recall(records[-1].content) and any(
                record.actor_id != records[-1].actor_id for record in records
            ):
                return (), ()
            hits = await self._search_memory(
                words,
                self._memory_config.heuristic_max_results,
                exclude_ids,
                person_id,
                records[-1].content,
                summary_scope,
                legacy_user_extractions,
                fact_only=False,
                semantic=impression is not None,
                query=impression,
            )
            facts = None
            if self._memory_config.heuristic_fact_max_results:
                facts = await self._search_memory(
                    words,
                    self._memory_config.heuristic_fact_max_results,
                    exclude_ids,
                    person_id,
                    records[-1].content,
                    summary_scope,
                    legacy_user_extractions,
                    fact_only=True,
                    semantic=impression is not None,
                    query=impression,
                )
            return tuple(hits or ()), tuple(facts or ())

        async def profiles() -> tuple[PersonProfileSummary, ...]:
            return (
                await asyncio.to_thread(self._profile_summaries, records, key)
                if self._can_recall_profiles()
                else ()
            )

        (memories, facts), summaries = await asyncio.gather(memory(), profiles())
        return HeuristicRecallPayload(memories, summaries, facts)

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

    async def _recent_history(self, target: Perception, limit: int) -> Sequence[TimelineRecord]:
        """按会话和可见范围取最近的对话原件投影。"""
        if target.route is None:
            if (
                target.visibility is VisibilityScope.USER_ONLY
                and target.trust is not TrustLevel.VERIFIED_USER
            ):
                return ()
            route_fields = {}
        else:
            key = ConversationKey.from_perception(target)
            route_fields = {
                "channel": key.platform,
                "account_id": key.account_id,
                "message_type": key.kind,
                "recipient_id": key.recipient_id,
                "temporary_group_id": key.temporary_group_id,
            }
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
            (self.vision.enabled and self.vision.max_images_per_request and self.vision_organs)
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
        strategy: ReplyStrategy,
        identity: Identity,
        body: Body | None,
        reading: BodyReading | None,
        downtime: Downtime | None,
        identity_layers: Sequence[IdentityLayer],
        live_identity_changes: list[IdentityLayer],
        interests: InterestStore | None,
        findings: FindingStore | None,
        affinity_for_context: Callable[[int | None], str],
        read_mood: Callable[[datetime, Sequence[HormoneTrigger]], MoodReading] | None,
        agenda_for_context: Callable[[int | None], Awaitable[str]],
        initiative_note: str = "",
        boredom_state: str = "",
        mood_state: str | None = None,
        agenda_state: str | None = None,
        inbox_attention: bool = False,
        can_quote: bool = False,
        frozen_history: _ReplyJob | None = None,
    ) -> _ReplyJob:
        """回复和主动联系共用相同的身份、身体、激素、心情和日程背景（D76）。"""
        batch_ids = {record.id for record in messages}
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
                memory is not None and memory.config.working_memory_enabled and memory.is_ready
            )
            image_limit = self._image_history_limit(target)
            limit = max(
                image_limit + len(batch_ids) if image_limit else 0,
                0 if use_focus else strategy.message_limit,
            )
            recent = await self._recent_history(target, limit) if limit else ()
            image_history = (
                [record for record in recent if record.id not in batch_ids][-image_limit:]
                if image_limit
                else ()
            )
            if use_focus and memory is not None:
                history, working_context, experience_ids = await self._working_context(
                    memory, target, batch_ids, strategy.message_limit
                )
            else:
                history = [
                    record
                    for record in recent[-strategy.message_limit :]
                    if record.id not in batch_ids
                ]
                working_context, experience_ids = "", ()
        body_state = self._body_state_for_context(strategy, body, reading)
        now = self._clock.now()
        identity_changes = (
            [layer.describe() for layer in identity_layers]
            if self._config.identity_changes_in_prompt
            else []
        )
        live_changes = (
            [layer.describe() for layer in live_identity_changes]
            if self._config.identity_changes_in_prompt
            else []
        )
        live_identity_changes.clear()  # 只在刚改完的这一次回复里说

        affinity_state = affinity_for_context(person_id)
        if agenda_state is None:
            agenda_state = await agenda_for_context(person_id)
        interests_state = interest_changes.interest_context(
            interests,
            findings,
            is_user=viewer_is_user,
            visibility=target.visibility,
            timezone=self._timezone,
        )

        def context(
            *,
            include_behavior_style: bool,
            hormone_state: str = "",
            mood_summary: str = "",
            boredom_state: str = "",
        ) -> str:
            return build_system_context(
                identity,
                now,
                downtime,
                self._timezone,
                body_state,
                include_behavior_style=include_behavior_style,
                contact_account=contact_account,
                identity_changes=identity_changes,
                identity_changes_live=live_changes,
                hormone_state=hormone_state,
                boredom_state=boredom_state,
                affinity_state=affinity_state,
                mood_state=mood_summary,
                agenda_state=agenda_state,
                interests_state=interests_state,
                initiative_note=initiative_note if not include_behavior_style else "",
            )

        def build_contexts(
            full_text: str, replyer_text: str, mood_summary: str | None
        ) -> tuple[str, str]:
            summary = mood_summary if mood_summary is not None else mood_state or ""
            return (
                context(
                    include_behavior_style=True,
                    hormone_state=full_text,
                    mood_summary=summary,
                    boredom_state=boredom_state,
                ),
                context(
                    include_behavior_style=False, hormone_state=replyer_text, mood_summary=summary
                ),
            )

        if self._people is not None:
            history = prompt_speakers(history, self._people.is_robot_account)
            messages = prompt_speakers(messages, self._people.is_robot_account)
        judge_count = self._judge.context_messages if self._judge is not None else 0
        judge_history = (
            [record for record in history if _same_judge_source(record, target)][-judge_count:]
            if judge_count > 0
            else []
        )
        people_history = None
        if (
            messages
            and person_id is not None
            and self._people is not None
            and self._people_config.history_in_reply_enabled
        ):
            try:
                people_history = await asyncio.to_thread(
                    self._people.recall_group,
                    person_id,
                    limit=self._people_config.history_in_reply_limit,
                    current_platform=target.channel,
                    use_local_aliases=self._people_config.profile_alias_maintenance_in_reply_enabled,
                    use_local_content=self._people_config.profile_content_maintenance_in_reply_enabled,
                )
            except sqlite3.Error as error:
                logger.warning("读取回复人物资料失败，原因类型：%s", type(error).__name__)
        history_ids = (*experience_ids, *(record.id for record in [*history, *messages]))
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
            read_mood=read_mood,
            empathy_detail_for_all=viewer_is_user
            and target.visibility is VisibilityScope.USER_ONLY,
            with_interests=bool(interests_state),
            history_ids=frozen_history.history_ids if frozen_history is not None else history_ids,
            working_context=working_context,
            people_history=people_history,
            social_context=social_context,
            inbox_attention=inbox_attention,
            can_quote=can_quote,
            history_route=history_route,
            history_visibility=target.visibility,
            boredom_state=boredom_state,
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
                    if record.id not in batch_ids
                ]
                if self.emoji_selector is not None and target.channel == "qq" and target.route
                else None
            ),
        )
        job = await self._apply_hormones(job, (), now=now)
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

    async def _apply_hormones(
        self, job: _ReplyJob, extra: Sequence[HormoneTrigger], *, now: datetime
    ) -> _ReplyJob:
        """把激素的影响放进这次回复：摘要和行为说明进上下文，低落时回复长度降一档（D69 第 3 条）。

        Args:
            job: 回复要用的材料；每次都从 base_strategy 重新算，重复调用不会叠加。
            extra: 刚算出、还没正式记下的触发。后台任务不写状态（D41），回复却要带上这次的情绪，
                所以先拿它们临时算，正式写入在收结果的那一拍。
            now: 本次计算激素影响使用的时钟时间。
        """
        hormones = self._hormones
        empathic = await self._empathy_focus.active(
            trigger for trigger in extra if trigger.is_empathy
        )
        if not job.empathy_detail_for_all:
            visible_ids = set(job.history_ids)
            empathic = tuple(
                trigger
                if trigger.source_record_id in visible_ids
                else replace(trigger, person_id=None, reason="另一段对话里的事")
                for trigger in empathic
            )
        effective_triggers = (*empathic, *(trigger for trigger in extra if not trigger.is_empathy))
        effects = (
            hormones.effects(
                now,
                person_id=job.person_id,
                viewer_is_user=job.viewer_is_user,
                extra=effective_triggers,
            )
            if hormones is not None
            else None
        )
        strategy = job.base_strategy
        length_note = ""
        if effects is not None and effects.shorten_reply:
            current = strategy.length_limit or ReplyLength.LONG
            length = current.lowered()
            strategy = replace(strategy, length_limit=length)
            length_note = f"低落使本轮回复长度上限调整为：{length.describe()}。"

        def hormone_context(*, plan_first: bool) -> str:
            if effects is None:
                return ""
            return "\n".join(
                filter(None, (effects.context_text(plan_first=plan_first), length_note))
            )

        mood = job.read_mood(now, effective_triggers) if job.read_mood is not None else None
        full_context, replyer_context = job.build_contexts(
            hormone_context(plan_first=strategy.plan_first),
            hormone_context(plan_first=False),
            mood.summary if mood is not None else None,
        )
        return replace(
            job,
            strategy=strategy,
            full_context=full_context,
            replyer_context=replyer_context,
            effects=effects,
            mood_reading=mood,
        )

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

    async def _think(
        self,
        job: _ReplyJob,
        register_judgment: Callable[["_PendingJudgment"], None] | None = None,
    ) -> _ThoughtOutcome:
        """普通回复和到期回看共用单轮时限；外部取消不冒充超时（D148）。"""
        token = CURRENT_TRACE.set(job.round_trace)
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
        """在后台规划、回复；判断从同一份材料并行启动，不回写本轮状态（D110）。"""
        originals = job.messages
        with _time_phase(job, "context_ms"):
            if (
                job.history_route is not None
                and self.inbox_store is not None
                and job.round_trace is not None
            ):
                key = job.history_route
                job.round_trace.history_stamp = key, self.inbox_store.history_revision(key)
            if job.target_candidates:
                if not all(self.source_available(heard) for heard in job.target_candidates):
                    return _ThoughtOutcome(declined=True)
                known = {
                    row.metadata["inbox_message_id"]
                    for row in (*job.history, *job.messages)
                    if "inbox_message_id" in row.metadata
                }
                job = replace(
                    job,
                    messages=tuple(
                        self.chat_history.references(row, known) for row in job.messages
                    ),
                )
            if (
                job.history_route
                and self.platform_history
                and self.platform_history.permits(job.history_route)
            ):
                records = await self.inbox_media.cached_descriptions(
                    (*job.history, *job.messages), job.history_route
                )
                if self.platform_history.permits(job.history_route):
                    job = replace(
                        job,
                        history=records[: len(job.history)],
                        messages=records[len(job.history) :],
                    )
            if job.media_sources:
                messages = await self.inbox_media.enrich(
                    job.messages, job.media_sources, job.strategy.model_preference
                )
                job = replace(job, messages=messages)
            if (
                self.vision_organs
                and job.history_route
                and self.platform_history
                and self.inbox_store
                and self.inbox_media.read
            ):
                selected = await select_vision_images(
                    self.vision,
                    self.inbox_store,
                    self.inbox_media.read,
                    self.platform_history.permits,
                    job.history_route,
                    job.history_visibility,
                    job.messages,
                    job.media_sources,
                    job.image_history,
                )
                job = replace(job, selected_images=selected)
            recall = _RoundRecall()
            if job.target_builder is None:
                self._start_judgment(job, register_judgment)
            recall.heuristic = await self._heuristic_for_plan(job, originals)
        try:
            with _time_phase(job, "planner_ms"):
                plan, recalled = await self._plan(job, recall)
            if job.planner_run is not None and job.planner_run.restart_requested:
                return _ThoughtOutcome(declined=True)
            if job.round_trace is not None and plan is not None:
                job.round_trace.suggestion = SuggestionSnapshot.from_plan(plan)
            outcome = (
                await self._reply_with_review(job, plan, recall, recalled, register_judgment)
                if plan is not None and plan.should_reply
                else _ThoughtOutcome(plan=plan, declined=True)
            )
        except _SummaryRecallChangedError:
            if job.round_trace is not None:
                job.round_trace.actions[:] = [
                    action
                    if action.action != "reply" or action.status != "completed"
                    else PlannerAction("reply", "rejected", "记忆来源已变化，丢弃本轮建议")
                    for action in job.round_trace.actions
                ]
            _trace_action(
                job, PlannerAction("query_memory", "rejected", "记忆来源已变化，本轮不发言")
            )
            return _ThoughtOutcome(declined=True, effects=job.effects)
        except CallRejectedError as rejection:
            return _ThoughtOutcome(notice=f"没能调用模型，这次没有回复：{rejection.reason}")
        if outcome.response is not None:
            outcome = await self._finish_reply(job, outcome, outcome.response)
            if outcome.response is None:
                _trace_action(job, PlannerAction("replyer", "failed", "没有可发送的正文"))
            else:
                _trace_action(job, PlannerAction("replyer", "completed", "已生成正文，等待投递"))
        return replace(
            outcome,
            reference_plan=outcome.reference_plan or plan,
            effects=outcome.effects or job.effects,
        )

    async def _with_vision(self, job: _ReplyJob, request: OrganRequest) -> OrganRequest:
        key, history = job.history_route, self.platform_history
        if not (
            request.organ_id in self.vision_organs
            and job.selected_images
            and key
            and history
            and self.inbox_store
            and history.permits(key)
        ):
            return request
        images = await asyncio.to_thread(visible_images, self.inbox_store, key, job.selected_images)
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
            selected_images=job.selected_images,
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

    async def _reply_with_review(
        self,
        job: _ReplyJob,
        plan: Plan,
        recall: _RoundRecall,
        recalled: _Recalled | None,
        register_judgment: Callable[[_PendingJudgment], None] | None = None,
    ) -> _ThoughtOutcome:
        """把有效的驳回理由交给规划器重审一次。"""

        async def reply(
            decision: Plan, memory: _Recalled | None, *, allow_review: bool = True
        ) -> _ThoughtOutcome:
            with _time_phase(job, "context_ms"):
                selected = await self._targeted_job(job, decision)
            if selected is None:
                _trace_action(job, PlannerAction("reply", "rejected", "回复对象已失效"))
                return _ThoughtOutcome(declined=True)
            action = None
            quote_source = self.quote_decision(selected, decision)
            if decision.qq_action is not None:
                heard = next(
                    (
                        item
                        for item in job.target_candidates
                        if item.record.id == decision.target_record_id
                    ),
                    None,
                )
                action = self._qq_action(job, decision, heard)
                if action is None:
                    _trace_action(
                        job, PlannerAction("reply", "rejected", "动作没有获准的原件、成员或素材")
                    )
                    return _ThoughtOutcome(declined=True)
                if action.kind != "at":
                    return _ThoughtOutcome(
                        plan=decision, target_record_id=decision.target_record_id, qq_action=action
                    )
            if decision.reply_mode != "text":
                heard = next(
                    (
                        item
                        for item in job.target_candidates
                        if item.record.id == decision.target_record_id
                    ),
                    None,
                )
                result = await self._play_reply(selected, decision, heard)
                return replace(result, target_record_id=decision.target_record_id)
            target_recall = recall
            if job.target_builder is not None:
                target_recall = _RoundRecall()
                words = heuristic_keywords(selected.messages)
                if (
                    words
                    and self._can_recall()
                    and (
                        self._memory_config.heuristic_recall_enabled
                        or _self_recall(selected.messages[-1].content)
                    )
                ):
                    hits = await self._retrieve(
                        selected, words, self._memory_config.query_default_limit
                    )
                    if hits:
                        target_recall.automatic = words, hits
            with _time_phase(selected, "replyer_ms"):
                result = await self._reply(
                    selected, decision, target_recall, memory, allow_review=allow_review
                )
            if result.response is not None:
                result = replace(result, quote_source=quote_source)
            if job.target_builder is not None and result.response is not None:
                self._start_judgment(selected, register_judgment)
            return replace(
                result,
                effects=selected.effects,
                target_record_id=decision.target_record_id,
                qq_action=action if result.response is not None else None,
                after_text_selection=self._choose_after_text(selected, decision, result, action),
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
                    revised, recalled = await self._plan(
                        job, recall, review_reason=reason, reviewed_monologue=decision.monologue
                    )
            except CallRejectedError:
                return _ThoughtOutcome(declined=True, reference_plan=decision)
            if job.round_trace is not None and revised is not None:
                job.round_trace.suggestion = SuggestionSnapshot.from_plan(revised)
            if revised is None or not revised.should_reply:
                return _ThoughtOutcome(declined=True, reference_plan=revised)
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
            or not self._route_allowed(key)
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
        if heard is None or not self.source_available(heard) or job.history_route is None:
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
            if media is None or not self.source_available(heard):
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
                        if self.has_fast_model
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
                has_embedding=self.has_text_embedding,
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

    def _start_judgment(
        self,
        job: _ReplyJob,
        register_judgment: Callable[["_PendingJudgment"], None] | None,
    ) -> None:
        """把判断放进独立任务，和规划同时出发（D110、D117）；本轮不再等它。"""
        config = self._judge
        if (
            register_judgment is None
            or config is None
            or not config.enabled
            or not judge_allowed(job.strategy.effective_tier)
        ):
            return
        task = asyncio.create_task(self._judge_emotion(job), name="aureus-judgment")
        register_judgment(
            _PendingJudgment(
                task=task,
                messages=job.messages,
                person_id=job.person_id,
                round_trace=job.round_trace,
                residence=job.residence,
                source_key=job.history_route,
            )
        )

    async def _judge_emotion(self, job: _ReplyJob) -> _JudgeAttempt | None:
        """调判断器官（D68），结果交给心跳在后续轮次收取。任何失败都不影响回复。

        为什么都不抛：判断只是参考，它被网关拒绝不代表回复也会被拒（回复算「回应用户」）。
        """
        config = self._judge
        if config is None or not config.enabled or not judge_allowed(job.strategy.effective_tier):
            return None
        request = OrganRequest(
            organ_id=config.organ,
            prompt=build_judge_prompt(
                job.judge_history, job.messages, job.user_name, self._timezone
            ),
            context={"task": "judge", "in_reply_to": [record.id for record in job.messages]},
            purpose=CallPurpose.OPTIONAL,
            system_context=job.judge_context,
            model_preference=job.strategy.model_preference,
        )
        try:
            async with asyncio.timeout(config.timeout_seconds):
                response = await self._call(request)
        except TimeoutError:
            logger.warning(
                "判断器官 %s 超过 %s 秒没有返回，跳过判断", config.organ, config.timeout_seconds
            )
            return _JudgeAttempt(failure="超时")
        except CallRejectedError as rejection:
            return _JudgeAttempt(failure=f"被安全网关拒绝：{rejection.reason}")
        except OrganCallError as failure:
            logger.warning("判断器官调用失败，跳过判断：%s", failure)
            return _JudgeAttempt(failure="调用失败")
        except ValueError:
            # 器官没注册：用户没配这个器官，不算出错，只提醒一次（D68 第 7 条）。
            if not self._judge_missing_logged:
                self._judge_missing_logged = True
                logger.warning("没有配判断器官 %s，跳过判断", config.organ)
            return None
        except Exception:
            logger.exception("调用判断器官 %s 时出错，跳过判断", config.organ)
            return _JudgeAttempt(failure="调用出错")
        judgment = parse_judgment(response.suggestion)
        if judgment is None:
            logger.warning("判断器官的建议看不懂，跳过判断")
            return _JudgeAttempt(failure="返回的内容看不懂")
        return _JudgeAttempt(judgment=judgment)

    async def judgment_triggers(
        self,
        judgment: Judgment,
        messages: Sequence[TimelineRecord],
        person_id: int | None,
    ) -> tuple[HormoneTrigger, ...]:
        """判断被采纳时再算触发（D69 第 2 条、D110）：时钟和最近的触发都按这一刻算。"""
        hormones = self._hormones
        if hormones is None or not messages:
            return ()
        latest = messages[-1]
        now = self._clock.now()
        direct = (
            make_triggers_from_judgment(
                judgment.toward_me,
                person_id=person_id,
                source_record_id=latest.id,
                source_visibility=latest.visibility,
                now=now,
                config=hormones.config,
                recent_triggers=hormones.triggers,
            )
            if person_id is not None
            else []
        )
        return (*direct, *await self._empathy_from(judgment, messages, hormones, now))

    async def _empathy_from(
        self,
        judgment: Judgment,
        messages: Sequence[TimelineRecord],
        hormones: Hormones,
        now: datetime,
    ) -> tuple[HormoneTrigger, ...]:
        empathy = self._empathy
        if empathy is None or not empathy.enabled or not judgment.others:
            return ()
        focus = await self._empathy_focus.source_ids()
        candidates = await self._empathy_focus.candidates(focus)
        sources = {record.id: record for record in messages if record.id in focus}
        used = {
            (trigger.source_record_id, trigger.empathy_for.casefold())
            for trigger in candidates
            if trigger.empathy_for is not None
        }
        empathic: list[HormoneTrigger] = []
        for item in judgment.others:
            source_id = item.source_record_id
            if source_id is None and len(messages) == 1:
                source_id = messages[0].id
            source = sources.get(source_id) if source_id is not None else None
            if source is None or (person_id := _person_id_of(source)) is None:
                continue
            key = (source.id, item.subject.casefold())
            if key in used or (
                item.subject != SENDER_SUBJECT and key[1] not in source.content.casefold()
            ):
                continue
            triggers = make_triggers_from_empathy(
                (item,),
                person_id=person_id,
                affinity_of=lambda subject, sender_id=person_id: self._affinity_of(
                    subject, sender_id
                ),
                source_record_id=source.id,
                source_visibility=source.visibility,
                now=now,
                config=hormones.config,
                empathy=empathy,
                recent_triggers=(*candidates, *empathic),
            )
            if triggers and kind_enabled(triggers[0].kind, hormones.config):
                empathic.extend(triggers)
                used.add(key)
        return tuple(empathic)

    def _affinity_of(self, subject: str, sender_id: int) -> float:
        """共情对象的好感（D72 第 2 条）。

        发消息的人取他的好感；消息里提到的人或动物没有档案，好感账关着时，都按陌生人默认值。
        """
        if self._affinity is None:
            return _DEFAULT_STRANGER_AFFINITY
        if subject == SENDER_SUBJECT:
            return self._affinity.current(sender_id)
        return self._affinity.config.stranger_affinity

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
            agenda=self._agenda is not None,
            interests=interests,
            recall=self._can_recall(),
            expressions=self._can_recall_language(),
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
        source = job.target_candidates[-1].perception if job.target_candidates else None
        writable = len(job.target_candidates) == 1 and not timed and not review_reason

        def planning_current() -> bool:
            return (
                self._session_settings is None or self._session_settings.enabled(job.session_scope)
            ) and (job.planner_run is None or not job.planner_run.restart_requested)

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
            stay_in_conversation=any(
                "inbox_message_id" in record.metadata for record in job.messages
            ),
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
        options = replace(
            options,
            group_play=bool(key and key.kind == "group" and self._config.qq_emoji_play_enabled),
            qq_actions=bool(
                self.qq_actions_enabled
                and key
                and key.temporary_group_id is None
                and source
                and still_authorized()
            ),
        )
        if (
            self._session_settings is not None
            and self._config.session_notes_enabled
            and job.messages
        ):
            options = replace(options, session_notes=True)
        platform = self.qzone
        profile_available = bool(
            platform
            and platform.qq.profile_like_enabled
            and source
            and source.channel == "qq"
            and writable
            and self._route_allowed(job.history_route)
            if job.history_route
            else False
        )
        options = replace(options, qq_profile_like=profile_available)
        tools = planner_tools(options, slimming=True)
        defer_tools = self._config.planner_deferred_tools_enabled
        visible_tools = tuple(tool for tool in tools if not (defer_tools and tool.deferred))
        context_parts = [job.full_context]
        if defer_tools and (directory := tool_directory(tools)):
            context_parts.append(f"低频工具目录（通过 tool_search 查看参数）{directory}")
        if self._last_tool_summary:
            context_parts.append(self._last_tool_summary)
        planner_context = join_prompt(context_parts)
        with_monologue = self._config.inner_monologue_enabled
        schema_tokens = sum(
            estimate_tokens(
                json.dumps(
                    tool.definition(with_monologue=with_monologue).parameters, ensure_ascii=False
                )
            )
            for tool in visible_tools
        )
        jargon = await self._jargon_reference(job)
        heuristic_recall = ""
        pending_hits: Sequence[MemoryHit] = ()
        if (heuristic := recall.heuristic) is not None:
            try:
                facts = await self._verified_memory(job, heuristic.facts)
            except Exception as error:
                logger.warning("启发式事实复核失败，原因类型：%s", type(error).__name__)
                facts = ()
            recall_key = job.recall_key
            profiles = ()
            if recall_key is not None and heuristic.profiles and self._can_recall_profiles():
                verified = await asyncio.to_thread(
                    self._current_profile_summaries, recall_key, heuristic.profiles
                )
                if self._route_allowed_for_recall(recall_key):
                    profiles = verified
            heuristic_recall, memories, shown_facts = format_heuristic_recall(
                heuristic.words,
                HeuristicRecallPayload(heuristic.memories, profiles, tuple(facts)),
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
        prompt = build_plan_prompt(
            job.history,
            job.messages,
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
        additions = [social_context, job.session_context]
        if mention_prompt := _mention_pull_prompt(job):
            additions.append(mention_prompt)
            if trace is not None:
                trace.mention_pull = job.mention_pull
                trace.other_mention_count = job.other_mention_count
        if timed is not None:
            cause = {
                "reminder": "定时提醒到期",
                "wait": "之前决定等待，现在到点回看",
                "followup": "上次回复已送达，现检查有无新内容",
            }[timed.kind]
            additions.append(
                f"\n【定时回看，并非新来信】{cause}。仅当有值得补充的新内容时才开口，"
                "不重复上次答复；可以沉默，不能自行再排回看。意图："
                + json.dumps(timed.note, ensure_ascii=False)
            )
        if trace and trace.owner_nudge:
            trace.used_platform_history = True
            additions.append(
                "\n【主人限时叮嘱·仅供本轮参考】不代发或复述私人原话，不覆盖权限；若当前不适合发言就停。"
                + json.dumps(trace.owner_nudge.note, ensure_ascii=False)
            )
        request = _organ_request(
            job,
            organ_id=organ_id,
            task="plan",
            prompt=join_prompt([prompt, *additions], separator=""),
            system_context=planner_context,
        )
        request = replace(request, stream=self._config.planner_message_steering)
        run = job.planner_run if not review_reason else None
        if run is not None:
            run.is_planning = True

        async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, _Recall] | None:
            nonlocal pending_hits
            hits = await self._retrieve(
                job,
                words,
                self._memory_config.query_default_limit if limit is None else limit,
            )
            if hits is None:
                return None
            content, current_hits = format_recall_hits(
                words,
                await self._verified_memory(job, hits),
                self._timezone,
            )
            pending_hits = (*pending_hits, *current_hits)
            return content, (words, current_hits)

        async def call_planner(request: OrganRequest) -> OrganResponse:
            nonlocal pending_hits
            recall.seen.extend(hit for hit in pending_hits if hit.requires_summary_recheck)
            pending_hits = ()
            await self._require_current_recall(job, recall)
            response = await self._call(await self._with_vision(job, request))
            await self._require_current_recall(job, recall)
            return response

        async def read_history(query: HistoryQuery) -> str:
            assert history is not None and key is not None
            result = await asyncio.to_thread(history.read, key, job.history_visibility, query)
            if trace is not None:
                trace.action_history.update(
                    {
                        row["id"]: row["platform_message_id"]
                        for row in json.loads(result)["messages"]
                        if row["source"] == "inbox" and row["platform_message_id"]
                    }
                )
            return result

        async def chat_lookup(query: ChatRequest) -> str:
            assert chat and source
            return await chat.run(source, query, writable=bool(writable))

        async def submit_platform(action: PlatformAction) -> str:
            assert platform is not None and source is not None
            return await platform.profile_like(
                action.arguments["target_user_id"],
                action.arguments["times"],
                frozenset({source.sender_id}),
            )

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

        async def change_note(note: NoteChange) -> str:
            store = self._session_settings
            assert store is not None
            evidence = {
                f"m{record.id}": record.content
                for record in job.messages
                if record.actor_type in (ActorType.USER, ActorType.PERSON)
            }
            if not planning_current() or not store.enabled(job.session_scope):
                return "会话已失去本轮规划权限。"
            try:
                result = await store.bot_change(
                    job.session_scope, note, evidence, self._call, current=planning_current
                )
            except NoteRejectedError as error:
                return str(error)
            return json.dumps(result, ensure_ascii=False)

        try:
            result = await dispatch_planner_tools(
                request,
                tools,
                call_planner,
                retrieve,
                actions=actions,
                read_history=read_history if options.platform_history else None,
                chat_lookup=chat_lookup if options.chat_operations else None,
                session_note=change_note if options.session_notes else None,
                preview_cleanup=preview_cleanup if options.platform_cleanup else None,
                platform_call=submit_platform if profile_available else None,
                still_authorized=still_authorized
                if options.platform_history or options.chat_operations
                else planning_current,
                history_used=mark_history_used,
                with_monologue=with_monologue,
                slimming=PlannerSlimmingConfig(
                    deferred_tools=defer_tools,
                    preview_chars=self._config.tool_result_preview_chars,
                    compact=self._config.tool_micro_compact_enabled,
                    compact_min_steps=self._config.tool_micro_compact_min_steps,
                    compact_keep_recent=self._config.tool_micro_compact_keep_recent,
                ),
                record_monologue=(
                    (lambda action, text: self._record_monologue(job, action, text))
                    if self._config.inner_monologue_enabled
                    else None
                ),
                tool_timing=trace.timing if trace is not None else None,
                summarize_reply=trace is None or not trace.used_platform_history,
                loop_config=PlannerToolLoopConfig(
                    max_rounds=self._config.planner_max_rounds,
                    max_calls_per_round=self._config.planner_max_calls_per_round,
                    max_total_calls=self._config.planner_max_total_calls,
                    duplicate_call_limit=self._config.planner_duplicate_call_limit,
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

    def _can_recall(self) -> bool:
        return (
            self._memory is not None
            and self._memory_config.enabled
            and self._memory_config.recall_enabled
        )

    def _can_recall_language(self) -> bool:
        return self._language is not None and self._language_config.recall_enabled

    async def _jargon_reference(
        self, job: _ReplyJob, selected_keys: list[str] | None = None
    ) -> str:
        if self._language is None or not self._can_recall_language():
            return ""
        texts = [
            record.content
            for record in reversed([*job.history, *job.messages])
            if record.actor_type in (ActorType.USER, ActorType.PERSON)
        ]
        try:
            return await asyncio.to_thread(
                self._language.jargon_reference,
                texts,
                conversation_key=job.language_scope_key,
                selected_keys=selected_keys,
            )
        except sqlite3.Error:
            logger.exception("读取黑话参考失败")
            return ""

    async def _expression_reference(
        self, job: _ReplyJob, plan: Plan, recall: _RoundRecall, selected_keys: list[str]
    ) -> str:
        if self._language is None or not self._can_recall_language():
            return ""
        if self.expression_recall is not None:
            vector_reference = await self.expression_recall.reference(
                plan,
                job.language_scope_key,
                recheck=lambda: self._require_current_recall(job, recall),
                selected_keys=selected_keys,
                context_hint="\n".join(entry.text for entry in self._recent_monologues(plan)),
                energy_tier=job.strategy.effective_tier,
                model_preference=job.strategy.model_preference,
            )
            if vector_reference is not None:
                return vector_reference
        topic = "\n".join(record.content for record in job.messages)
        intent = " ".join((plan.monologue or plan.intent, *plan.expression_focus))
        try:
            return await asyncio.to_thread(
                self._language.expression_reference,
                topic,
                intent,
                plan.expression_avoid,
                speaker_key(job.messages[-1]),
                conversation_key=job.language_scope_key,
                selected_keys=selected_keys,
            )
        except sqlite3.Error:
            logger.exception("读取习得表达参考失败")
            return ""

    async def _record_reply_language(self, jargon: list[str], expressions: list[str]) -> None:
        """在回复器收到参考后，异步登记其中实际选中的条目。"""
        if self._language is None or not (jargon or expressions):
            return
        now = self._clock.now()
        for kind, keys in ((LanguageKind.JARGON, jargon), (LanguageKind.EXPRESSION, expressions)):
            if keys:
                await asyncio.to_thread(self._language.record_usage, kind, keys, now)

    async def _heuristic_for_plan(
        self, job: _ReplyJob, originals: Sequence[TimelineRecord]
    ) -> HeuristicRecallResult | None:
        if not originals:
            return None
        key = job.recall_key
        ids = tuple(sorted({record.id for record in originals}))
        words = heuristic_keywords(originals)
        if key is not None:
            if not self._route_allowed_for_recall(key):
                self.heuristic_prefetch.cancel(key)
                return None
            started = self.heuristic_prefetch.has(key, ids)
            result = self.heuristic_prefetch.take_ready(key, ids) if started else None
            if result is None and started:
                if self.heuristic_prefetch.has(key, ids):
                    self.heuristic_prefetch.cancel(key)
                else:
                    return HeuristicRecallResult(words, (), (), ids, self._clock.now(), ())
            if result is None:
                self.heuristic_prefetch.cancel(key)
            if not self._route_allowed_for_recall(key):
                return None
            if result is not None:
                excluded = set(job.history_ids)
                memories = tuple(hit for hit in result.memories if hit.record_id not in excluded)
                facts = tuple(hit for hit in result.facts if hit.record_id not in excluded)
                return replace(result, memories=memories, facts=facts)
        if not words and not (key is not None and self._can_recall_profiles()):
            return None
        if key is None:
            if (
                not words
                or job.target_builder is not None
                or not self._can_recall()
                or not (
                    self._memory_config.heuristic_recall_enabled
                    or _self_recall(originals[-1].content)
                )
            ):
                return None
            memories = await self._retrieve(
                job,
                words,
                self._memory_config.heuristic_max_results,
                fact_only=False,
                semantic=False,
            )
            facts = None
            if self._memory_config.heuristic_fact_max_results:
                facts = await self._retrieve(
                    job,
                    words,
                    self._memory_config.heuristic_fact_max_results,
                    fact_only=True,
                    semantic=False,
                )
            return HeuristicRecallResult(
                words, tuple(memories or ()), (), ids, self._clock.now(), tuple(facts or ())
            )
        payload = await self._load_heuristic(
            words,
            tuple(originals),
            key,
            job.history_ids,
            job.summary_scope,
            job.legacy_user_extractions,
        )
        return HeuristicRecallResult(
            words, payload.memories, payload.profiles, ids, self._clock.now(), payload.facts
        )

    async def _retrieve(
        self,
        job: _ReplyJob,
        words: tuple[str, ...],
        limit: int,
        *,
        fact_only: bool | None = None,
        semantic: bool = True,
    ) -> list[MemoryHit] | None:
        return await self._search_memory(
            words,
            limit,
            job.history_ids,
            job.person_id,
            job.messages[-1].content,
            job.summary_scope,
            job.legacy_user_extractions,
            fact_only=fact_only,
            semantic=semantic,
        )

    async def _search_memory(
        self,
        words: tuple[str, ...],
        limit: int,
        history_ids: tuple[int, ...],
        person_id: int | None,
        newest: str,
        summary_scope: tuple[str, str] | None,
        legacy_user_extractions: bool,
        *,
        fact_only: bool | None = None,
        semantic: bool = True,
        query: str | None = None,
    ) -> list[MemoryHit] | None:
        """后台读取有上限的检索结果，保留查询失败与无命中的区别。"""
        if self._memory is None:
            return None
        try:
            person_keys = None
            if _self_recall(newest):
                if person_id is None or self._people is None:
                    return []
                person_keys = self._people.memory_person_keys(person_id)
                words = tuple("喜欢" if "喜欢什么" in term else term for term in words)
            sparse_search = asyncio.to_thread(
                self._memory.search,
                words,
                history_ids,
                limit,
                person_key=person_keys,
                include_user_extractions=legacy_user_extractions,
                summary_scope=summary_scope,
                fact_only=fact_only,
            )
            if query is not None:
                words = (*words, query)
            sparse, vector, graph = await asyncio.gather(
                sparse_search,
                self._vector_recall(
                    (query,) if query else words,
                    limit,
                    fact_only,
                    summary_scope,
                    legacy_user_extractions,
                    person_keys,
                    enabled=semantic,
                ),
                self._graph_recall(words, limit, fact_only, summary_scope, person_keys),
            )
            rerank = semantic and self.has_memory_reranker and self._memory_config.rerank_enabled
            candidates = await asyncio.to_thread(
                self._memory.fuse_recall,
                sparse,
                vector,
                graph,
                limit * 3 if rerank else limit,
            )
            if rerank and len(candidates) > 1:
                candidates = await self._rerank_knowledge(query or " ".join(words), candidates)
            return candidates[:limit]
        except Exception as error:
            logger.warning("记忆检索失败，原因类型：%s", type(error).__name__)
            return None

    async def _rerank_knowledge(self, query: str, hits: list[MemoryHit]) -> list[MemoryHit]:
        """精排使用已融合的候选；可选调用失败时维持原序。"""
        if not query.strip():
            return hits
        try:
            request = RerankRequest(query, tuple(hit.text for hit in hits), len(hits))
            response = RerankResponse.from_organ_response(
                await self._call(request.to_organ_request())
            )
            indices = tuple(score.index for score in response.scores)
            if len(set(indices)) != len(indices) or any(
                not 0 <= index < len(hits) for index in indices
            ):
                raise ValueError("记忆精排返回不合法的条目位置")
        except (CallRejectedError, OrganCallError, ValueError) as error:
            logger.warning("记忆精排未完成，原因类型：%s", type(error).__name__)
            return hits
        selected = set(indices)
        return [
            *(hits[index] for index in indices),
            *(hit for index, hit in enumerate(hits) if index not in selected),
        ]

    async def _graph_recall(
        self,
        words: tuple[str, ...],
        limit: int,
        fact_only: bool | None,
        summary_scope: tuple[str, str] | None,
        person_keys: tuple[str, ...] | None,
    ) -> list[MemoryHit]:
        if (
            self._memory is None
            or fact_only
            or person_keys is not None
            or not self._memory_config.graph_recall_enabled
        ):
            return []
        try:
            return await asyncio.to_thread(
                self._memory.search_graph_recall,
                words,
                limit,
                summary_scope=summary_scope,
            )
        except sqlite3.Error as error:
            logger.warning("关系图召回失败，原因类型：%s", type(error).__name__)
            return []

    async def _embed_knowledge(
        self,
        space: str,
        inputs: tuple[str, ...],
    ) -> tuple[tuple[float, ...], ...]:
        response = await self._call(
            OrganRequest(
                "text_embedding",
                "",
                purpose=CallPurpose.OPTIONAL,
                embedding_space=space,
                embedding_inputs=inputs,
            )
        )
        if response.metadata.get("embedding_space") != space or len(response.embeddings) != len(
            inputs
        ):
            raise ValueError("知识嵌入返回的空间或数量不符")
        return response.embeddings

    async def build_knowledge_batch(self) -> tuple[bool, bool]:
        """在后台为当前嵌入空间补建一批资料。"""
        index, space = self._memory, self.knowledge_space
        if index is None or space is None:
            return False, False
        missing = await asyncio.to_thread(index.knowledge_missing, space)
        size = self._memory_config.knowledge_vector_backfill_batch
        batch = missing[:size]
        if not batch:
            return False, False
        vectors = await self._embed_knowledge(space, tuple(item.memory.text for item in batch))
        if self.knowledge_space != space:
            return False, False
        await index.publish_knowledge_vectors(space, batch, vectors)
        return len(missing) > size, True

    async def _vector_recall(
        self,
        words: tuple[str, ...],
        limit: int,
        fact_only: bool | None,
        summary_scope: tuple[str, str] | None,
        legacy_user_extractions: bool,
        person_keys: tuple[str, ...] | None,
        *,
        enabled: bool = True,
    ) -> list[MemoryHit]:
        index, space = self._memory, self.knowledge_space
        if (
            not enabled
            or index is None
            or space is None
            or person_keys is not None
            or not words
            or not self._memory_config.knowledge_vector_enabled
        ):
            return []
        try:
            (query,) = await self._embed_knowledge(space, (" ".join(words),))
            if self.knowledge_space != space:
                return []
            return await asyncio.to_thread(
                index.search_knowledge_vectors,
                space,
                query,
                limit,
                summary_scope=summary_scope,
                fact_only=fact_only,
                include_user_extractions=legacy_user_extractions,
            )
        except (CallRejectedError, OrganCallError, ValueError, sqlite3.Error) as error:
            logger.warning("知识向量召回失败，原因类型：%s", type(error).__name__)
            return []

    async def _verified_memory(
        self, job: _ReplyJob, hits: Sequence[MemoryHit]
    ) -> Sequence[MemoryHit]:
        if not any(hit.requires_summary_recheck for hit in hits):
            return hits
        if self._memory is None:
            return [hit for hit in hits if not hit.requires_summary_recheck]
        return await asyncio.to_thread(self._memory.recheck_summary_hits, hits, job.summary_scope)

    async def _require_current_recall(self, job: _ReplyJob, recall: _RoundRecall) -> None:
        if self._session_settings is not None and not self._session_settings.enabled(
            job.session_scope
        ):
            raise _SummaryRecallChangedError
        if not self.history_current(job.round_trace) or len(
            await self._verified_memory(job, recall.seen)
        ) != len(recall.seen):
            raise _SummaryRecallChangedError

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
        await self._require_current_recall(job, recall)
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
                inner_monologue=self._monologue_reference(plan),
                intent="" if plan.monologue else plan.intent,
                plan_reason="" if plan.monologue else plan.reason,
                addressed_to_me=plan.addressed_to_me,
                review_sentinel=sentinel,
                with_splits=self._config.split_reply_enabled,
                length=length,
                recall=recall_text,
                jargon=await self._jargon_reference(job, used_jargon),
                expressions=await self._expression_reference(job, plan, recall, used_expressions),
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
        await self._require_current_recall(job, recall)
        emoji_task = self._start_emoji_selection(job, plan)
        handed_off = False
        try:
            try:
                response = await self._call(await self._with_vision(job, request))
            except CallRejectedError as rejection:
                _trace_action(job, PlannerAction("replyer", "rejected", "安全网关拒绝生成回复"))
                return _ThoughtOutcome(notice=f"没能调用模型，这次没有回复：{rejection.reason}")
            except OrganCallError as failure:
                _trace_action(job, PlannerAction("replyer", "failed", "回复器调用失败"))
                if failure.attempts:
                    await self._record_reply_language(used_jargon, used_expressions)
                return _ThoughtOutcome(notice=f"模型调用失败，这次没有回复。{failure}")
            except Exception as error:
                _trace_action(job, PlannerAction("replyer", "failed", "回复器调用失败"))
                # 为什么捕获所有异常：后台任务里的异常没人接住，用户只会看到它一直不说话。
                logger.exception("调用器官 %s 时出错", request.organ_id)
                return _ThoughtOutcome(
                    notice=f"调用模型时出错（{type(error).__name__}），这次没有回复，详情见日志。"
                )
            await self._record_reply_language(used_jargon, used_expressions)
            await self._require_current_recall(job, recall)
            if self.expression_recall is not None:
                self.expression_recall.backfill(job.language_scope_key)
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
