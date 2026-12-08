"""心跳 heartbeat：常驻主循环（02 号文档第 3 节，03 号文档“心跳”一节，D41）。

每一拍按顺序做：收感知（写进时间线）→ 对结果（想法有结果了就说出来）→ 量身体 →
定焦点、想一想（有没回复的消息就在后台调用器官）→ 广播认知状态。
想一想的做法由精力档位定（D59）：正常档先调规划器、再调回复器，低档位合并成一次调用。
急停中（D54）照常收感知、记时间线，但不调用器官、不回复，只发系统通知。

拍内等待读写时让出事件循环。慢的器官调用放进后台任务，同一时间只想一件事
（D34：前额叶是串行的）。所有状态写入都在拍里完成，后台任务只负责等器官的建议，
有了结果就叫醒心跳，由下一拍处理。
"""

import asyncio
import logging
import sqlite3
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, cast

from aureus.actions.web import WebReader
from aureus.attention import (
    Inbox,
    PeopleAttention,
)
from aureus.attention.focus_memory import FocusMemory
from aureus.attention.working_memory import TASK as WORKING_MEMORY_TASK
from aureus.body import BodyReading, EnergyTier
from aureus.common import (
    AttentionDriftConfig,
    BudgetCalendar,
    DiaryConfig,
    ExplorationConfig,
    IndexingConfig,
    InitiativeConfig,
    LanguageConfig,
    MemoryConfig,
    PersonaGrowthConfig,
)
from aureus.common.web_identity import WEB_CHANNEL_NAME
from aureus.core import CognitiveObserver, CognitiveState
from aureus.heartbeat import (
    exploration_runner,
    heartbeat_channels,
    heartbeat_controls,
    heartbeat_delivery,
    heartbeat_idle_tasks,
    heartbeat_inbox,
    heartbeat_indexing,
    heartbeat_judgments,
    heartbeat_learning,
    heartbeat_lifecycle,
    heartbeat_navigation,
    heartbeat_observation,
    heartbeat_outcomes,
    heartbeat_rounds,
    heartbeat_social,
    heartbeat_trace,
    language_runner,
    subagent_callbacks,
)
from aureus.heartbeat import persona_growth_runner as growth
from aureus.heartbeat.agenda_hooks import AgendaHooks
from aureus.heartbeat.boredom_drive import BoredomDriveCoordinator
from aureus.heartbeat.boredom_stimulation import BoredomStimulation
from aureus.heartbeat.conversation import (
    _Heard,
    _PendingJudgment,
    _Thought,
)
from aureus.heartbeat.conversation_deps import (
    ConversationChannelDeps,
    ConversationCoreDeps,
    ConversationDeps,
    ConversationMemoryDeps,
    ConversationSocialDeps,
)
from aureus.heartbeat.cortisol import CortisolTiming
from aureus.heartbeat.debounce import MessageDebouncer
from aureus.heartbeat.deps import HeartbeatDeps, LegacyHeartbeatOptions, group_legacy_options
from aureus.heartbeat.dialogue_feedback import DialogueFeedback
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.emoji_followups import (
    FollowupPolicy,
    StickerFollowups,
)
from aureus.heartbeat.emoji_maintenance import EmojiMaintenance
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.heartbeat_lifecycle import (
    SHUTDOWN_INTERRUPTED as SHUTDOWN_INTERRUPTED,
)
from aureus.heartbeat.heartbeat_lifecycle import (
    SHUTDOWN_REQUESTED as SHUTDOWN_REQUESTED,
)
from aureus.heartbeat.heartbeat_lifecycle import (
    _Phase,
)
from aureus.heartbeat.heartbeat_observation import (
    TASK_IDLE as TASK_IDLE,
)
from aureus.heartbeat.heartbeat_observation import (
    TASK_REPLYING as TASK_REPLYING,
)
from aureus.heartbeat.heartbeat_routing import (
    _debounce_shape as _debounce_shape,
)
from aureus.heartbeat.heuristic_recall import impression_allowed
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.idle_coordinator import IdleCoordinator
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.inbox_attention import (
    InboxAttention,
    InboxResidence,
)
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.initiative_runner import InitiativeTracker
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.heartbeat.language_maintenance import LanguageMaintenance
from aureus.heartbeat.live import (
    TOPIC_VIEWPORT,
    LiveEvent,
    LiveEventHub,
)
from aureus.heartbeat.memory_consolidation import MemoryConsolidator
from aureus.heartbeat.memory_summary_source import PlatformSummarySource
from aureus.heartbeat.nightly_coordinator import NightlyCoordinator
from aureus.heartbeat.perception import (
    MessageRoute,
    MessageSink,
    Perception,
)
from aureus.heartbeat.platform_history import PlatformHistory
from aureus.heartbeat.proactive_coordinator import ProactiveCoordinator
from aureus.heartbeat.profile_memory_coordinator import ProfileMemoryCoordinator
from aureus.heartbeat.qq_social import QQSocialReceipts
from aureus.heartbeat.quote_distance import QuoteReceipts
from aureus.heartbeat.recall import MemoryTracker
from aureus.heartbeat.reply_outbox import (
    ReplyOutbox,
)
from aureus.heartbeat.round_trace import BackgroundImageTrace, observed_organ_call
from aureus.heartbeat.session_notes import SessionSettings, normalize_session_scope
from aureus.heartbeat.social_observer import SocialObserver
from aureus.heartbeat.subagent import SubagentWeb
from aureus.heartbeat.subagent_manager import SubagentManager, SubagentTaskRecord
from aureus.heartbeat.weariness import ConversationWearinessTracker
from aureus.identity import (
    Identity,
    IdentityLayer,
)
from aureus.organs import (
    OrganRequest,
    OrganResponse,
)
from aureus.organs.topology import resolve_task_organ
from aureus.people.social_ledger import SocialLedger
from aureus.safety import (
    ACTION_CALL_ORGAN,
    HaltStatus,
)
from aureus.timeline import (
    ActorType,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.timeline.focus_memory import FocusMemoryStore

logger = logging.getLogger(__name__)


class Heartbeat:
    """常驻主循环。用法：`await heartbeat.run()`，要停时调用 `request_stop()`。

    wake_up()、beat()、shut_down() 也单独公开，测试可以一拍一拍地驱动。
    """

    @classmethod
    def from_deps(cls, deps: HeartbeatDeps) -> "Heartbeat":
        """用显式分组依赖组装心跳。"""
        return cls(deps)

    _subagent_callbacks: deque[SubagentTaskRecord]
    _subagent_manager: SubagentManager | None
    _navigation: heartbeat_navigation.PlannerNavigation
    _flow: heartbeat_rounds.ConversationFlowState

    def __init__(self, deps: HeartbeatDeps | None = None, **legacy: Any) -> None:
        """创建心跳；调用者先打开时间线。"""
        if deps is None:
            deps = group_legacy_options(cast(LegacyHeartbeatOptions, legacy))
        elif legacy:
            raise TypeError("分组依赖和旧版关键字不能同时传入")
        clock = deps.core.clock
        timeline = deps.core.timeline
        organs = deps.core.organs
        identity = deps.core.identity
        permissions = deps.core.permissions
        emergency_stop = deps.core.emergency_stop
        timezone = deps.core.timezone
        body = deps.core.body
        identity_history = deps.core.identity_history
        samples = deps.core.samples
        feedback = deps.core.feedback
        hormones = deps.core.hormones
        mood = deps.core.mood
        memory = deps.memory.memory
        emoji_store = deps.memory.emoji_store
        language = deps.memory.language
        expression_index = deps.memory.expression_index
        diary = deps.memory.diary
        working_memory = deps.memory.working_memory
        people = deps.social.people
        affinity = deps.social.affinity
        agenda = deps.social.agenda
        calendar = deps.social.calendar
        interests = deps.social.interests
        findings = deps.social.findings
        search = deps.social.search
        reader = deps.social.reader
        social_random = deps.social.social_random
        social_ledger = deps.social.social_ledger
        inbox_store = deps.channels.inbox_store
        session_settings = deps.channels.session_settings
        web_inbound_queue_limit = deps.channels.web_inbound_queue_limit
        config = deps.options.config
        indexing = deps.options.indexing
        vision = deps.options.vision
        people_config = deps.options.people_config
        judge = deps.options.judge
        empathy = deps.options.empathy
        initiative = deps.options.initiative
        cortisol = deps.options.cortisol
        exploration = deps.options.exploration
        has_exploration_organ = deps.options.has_exploration_organ
        memory_config = deps.options.memory_config
        language_config = deps.options.language_config
        persona_growth = deps.options.persona_growth
        has_persona_organ = deps.options.has_persona_organ
        attention_drift = deps.options.attention_drift
        style_guard = deps.options.style_guard
        speech_rules = deps.options.speech_rules
        typo_generator = deps.options.typo_generator

        self._clock = clock
        self._timeline = timeline
        self._working_memory = working_memory
        self.focus_memory_store = FocusMemoryStore(timeline._db_path)
        self.focus_memory_store.open()
        self._pseudo_cli_snapshot = None
        self._focus_memory = FocusMemory(self.focus_memory_store, timeline)
        self._focus_tasks: set[asyncio.Task[None]] = set()
        self._focus_compaction_task: asyncio.Task[None] | None = None
        self._organs = organs
        self._identity = identity
        self._config = config
        self._attention_drift = attention_drift or AttentionDriftConfig()
        self._indexing = indexing or IndexingConfig()
        self._indexing_task: asyncio.Task[None] | None = None
        self._indexing_retry_at: datetime | None = None
        self._text_spaces: tuple[tuple[int, str], ...] = ()
        self._image_spaces: tuple[tuple[int, str], ...] = ()
        self._inbox_image_index: InboxImageIndex | None = None
        self._permissions = permissions
        self._emergency_stop = emergency_stop
        self._halt_status = HaltStatus(halted=False)  # 最近一拍看到的急停状态
        self._timezone = timezone
        self._body = body
        self._boredom_stimulation = BoredomStimulation(
            timeline,
            clock,
            enabled=bool(body and body.config.boredom_enabled and not config.roleplay_mode),
        )
        self._people = people
        self._social_ledger = social_ledger
        self.session_settings = session_settings
        self._platform_route_allowed: Callable[[ConversationKey], bool] = lambda _: True
        self._social_observer = (
            SocialObserver(social_ledger, clock, self._call_organ)
            if social_ledger is not None
            else None
        )
        self._people_attention = (
            PeopleAttention(
                people,
                timeline,
                special_enabled=config.inbox_attention_enabled and not config.roleplay_mode,
            )
            if people is not None
            else None
        )
        self._platform_inbox = (
            InboxAttention(
                inbox_store,
                timeline,
                people,
                ((account.platform, account.id) for account in identity.user.accounts),
                enabled=config.inbox_attention_enabled and not config.roleplay_mode,
                read_limit=config.inbox_read_limit,
                clock=clock,
                residence_seconds=config.inbox_residence_seconds,
                mention_pull_enabled=config.mention_pull_enabled,
                idle_priority_handoff_enabled=config.idle_priority_handoff_enabled,
                people_attention=self._people_attention,
            )
            if inbox_store is not None
            else None
        )
        self._weariness = ConversationWearinessTracker(config)
        self._weariness_stay: tuple[InboxResidence, datetime] | None = None
        self._identity_history = identity_history
        self._samples = samples
        self._last_sample_at: datetime | None = None  # 上一次记样本的时刻
        self._identity_changes: list[IdentityLayer] = []  # 这次醒来前用户改了哪几层
        self._live_identity_changes: list[IdentityLayer] = []  # 运行中刚改的，只说一次
        self._reading: BodyReading | None = None  # 最近一次读到的身体信号
        self._stress_alarmed = False  # 这一轮压力偏高的自检通知发过了
        self._stress_lowering = False  # 压力偏高，回复做法降一档中（D70），回落有滞后
        self._last_user_contact: Perception | None = None  # 自检通知发往的地方
        self._last_conversation_at: datetime | None = None  # 用户说了、它实际回了才更新（D76）
        self._observer = CognitiveObserver(clock, feedback)
        self._judge = judge
        self._hormones = hormones
        self._affinity = affinity
        self._empathy_focus = EmpathyFocus(
            timeline,
            working_memory,
            (
                hormones.config
                if hormones is not None and empathy is not None and empathy.enabled
                else None
            ),
        )
        self._mood = mood
        self._agenda = agenda
        self._feedback = feedback
        feedback_hormones = FeedbackHormones(hormones, mood, timeline, clock)
        self._dialogue_feedback = (
            DialogueFeedback(feedback, timeline, clock, feedback_hormones) if feedback else None
        )
        self._agenda_hooks = AgendaHooks(
            agenda, timeline, clock, feedback, timezone, feedback_hormones
        )
        self._language = language
        self._language_config = language_config or LanguageConfig()
        self._language_learners: dict[
            tuple[str, language_runner.LanguageKind], language_runner.TrimmedLearner
        ] = {}
        self._language_last_status = "等待新样本"
        if self._language is not None and self.session_settings is not None:
            self._language.set_learning_source_filter(self._session_learning_enabled)
        if self.session_settings is not None:
            self.session_settings.on_change = self._handle_session_settings_changed
        # 模型热重载提供当前路线；清空备用器官的模型即可关闭其路由。
        self._available_organs: frozenset[str] = frozenset()
        self._emoji_maintenance = (
            EmojiMaintenance(emoji_store, self._call_organ, self._can_label_emoji)
            if config.qq_emoji_maintenance_enabled and emoji_store is not None
            else None
        )
        self._language_curation = (
            LanguageCuration(
                language,
                expression_index,
                clock,
                self._language_config,
                lambda: self._identity,
                self._call_organ,
                timeline=timeline,
                robot=people.is_robot_account if people is not None else None,
                emoji=emoji_store,
            )
            if language is not None and self._language_config.curation_enabled
            else None
        )
        self._language_maintenance = (
            LanguageMaintenance(
                language,
                clock,
                self._language_config.cleanup_enabled,
                timedelta(hours=self._language_config.cleanup_interval_hours),
                self._language_config.cleanup_batch_limit,
                self._language_curation,
            )
            if language is not None
            else None
        )
        self._conversation = heartbeat_rounds.build_conversation(
            self,
            ConversationDeps(
                core=ConversationCoreDeps(
                    clock=clock,
                    timeline=timeline,
                    config=config,
                    call=self._call_organ,
                    timezone=timezone,
                    attention_drift=self._attention_drift,
                    style_guard=style_guard,
                    speech_rules=speech_rules,
                    subagent_web=SubagentWeb(permissions, search, reader),
                ),
                social=ConversationSocialDeps(
                    judge=judge,
                    hormones=hormones,
                    affinity=affinity,
                    empathy=empathy,
                    empathy_focus=self._empathy_focus,
                    agenda=agenda,
                    people=people,
                    people_config=people_config,
                    social_ledger=social_ledger,
                    session_settings=session_settings,
                ),
                memory=ConversationMemoryDeps(
                    memory=memory,
                    memory_config=memory_config,
                    language=language,
                    language_config=self._language_config,
                    expression_index=expression_index,
                    working_memory=working_memory,
                    focus_memory=self._focus_memory,
                ),
                channels=ConversationChannelDeps(
                    emoji_store=emoji_store,
                    vision=vision,
                    platform_history=(
                        PlatformHistory(inbox_store, timeline.platform_history)
                        if inbox_store
                        else None
                    ),
                    history_retention=(
                        HistoryRetention(inbox_store, timeline.platform_history, clock, timezone)
                        if inbox_store is not None
                        else None
                    ),
                    inbox_store=inbox_store,
                ),
            ),
        )
        vision_config = self._conversation.vision
        self._background_image_worker = (
            ImageDescriptionWorker(
                inbox_store,
                self._read_background_image,
                describe=self._describe_background_image,
                index_image=self._index_background_image,
                on_update=self._record_background_images,
                max_images=vision_config.background_description_limit,
                history_limit=vision_config.history_scan_limit,
            )
            if inbox_store is not None
            else None
        )
        self._background_image_scope: tuple[ConversationKey, VisibilityScope] | None = None
        if self._conversation.expression_recall is not None:
            self._conversation.expression_recall.set_scope_provider(self._expression_scopes)
        self._conversation.impression_allowed = lambda: impression_allowed(self._reading)
        self._memory = MemoryTracker(memory, memory_config or MemoryConfig(), people, findings)
        self._memory_consolidator = (
            MemoryConsolidator(memory, self._memory.config)
            if memory is not None
            and self._memory.config.consolidation_enabled
            and not config.roleplay_mode
            else None
        )
        profile_refresh_enabled = people is not None and self._memory.config.auto_correction_enabled
        self._platform_summary_source: PlatformSummarySource | None = None
        if (
            memory is not None
            and (
                self._memory_consolidator is not None
                or config.nightly_reflection_enabled
                or profile_refresh_enabled
            )
            and not config.roleplay_mode
        ):
            source = PlatformSummarySource(inbox_store, memory, timeline)
            self._platform_summary_source = source
            source.web_enabled = lambda: WEB_CHANNEL_NAME in self._sinks
            if self._memory_consolidator is not None:
                self._memory_consolidator.source = source
            memory.summary_evidence = source.check_evidence
            memory.summary_scope_allowed = source.allows_scope
            if people is not None:

                def claim_person(
                    connection: sqlite3.Connection,
                    scope: tuple[str, str],
                    account: str,
                ) -> int | None:
                    if not scope[0].startswith("["):
                        return None
                    person = people.find("qq", account, connection=connection)
                    return person.id if person is not None else None

                memory.summary_person_for_claim = claim_person
        self._profile_memory = ProfileMemoryCoordinator(
            clock, memory, enabled=profile_refresh_enabled and not config.roleplay_mode
        )
        self._diary = diary
        self._persona_growth: growth.PersonaGrowthTracker | None = None
        if identity_history is not None:
            self._persona_growth = growth.PersonaGrowthTracker(
                timeline,
                identity_history,
                persona_growth or PersonaGrowthConfig(),
                calendar or BudgetCalendar(timezone),
                has_persona_organ,
                clock,
                affinity=affinity.current if affinity is not None else None,
                diary_config=diary.config if diary is not None else DiaryConfig(enabled=False),
            )
        initiative_config = initiative or InitiativeConfig()
        if config.roleplay_mode:
            initiative_config = initiative_config.model_copy(update={"enabled": False})
        calendar = calendar or BudgetCalendar(timezone)
        self._nightly = NightlyCoordinator(
            clock=clock,
            timeline=timeline,
            body=body,
            calendar=calendar,
            memory_index=memory,
            working_memory=working_memory,
            agenda=agenda,
            diary=diary,
            persona_growth=self._persona_growth,
            call=self._call_organ,
            reflection_enabled=config.nightly_reflection_enabled,
        )
        self._initiative = InitiativeTracker(
            initiative_config,
            timeline,
            feedback,
            calendar,
            feedback_hormones=feedback_hormones,
            clock=clock,
        )
        self._boredom_drive = BoredomDriveCoordinator()
        self._open_loop_runtime, self._impulses = heartbeat_rounds.build_idle_choices(
            config,
            deps.social.open_loops,
        )
        self._cortisol = (
            CortisolTiming(cortisol, calendar.timezone, feedback)
            if cortisol is not None and cortisol.enabled and initiative_config.enabled
            else None
        )
        self._proactive = ProactiveCoordinator(
            self._initiative,
            config,
            self._timezone,
            self._attention_drift,
            call=self._call_organ,
            finish_reply=self._conversation._finish_reply,
            people=self._people,
            agenda=self._agenda,
            ledger=self._social_ledger,
            affinity=self._affinity,
            cortisol=self._cortisol,
        )
        self._sinks: dict[str, MessageSink] = {}
        self._receipt_channels: set[str] = set()
        self._quote_receipts = QuoteReceipts()
        self._typos = typo_generator
        self._typo_due: list[tuple[datetime, Callable[[], Awaitable[None]]]] = []
        self._quote_routes: dict[str, Callable[[MessageRoute], bool]] = {}
        self._sticker_followups = StickerFollowups(clock)
        self._social_receipts = QQSocialReceipts(config)
        self._social_random = social_random
        self._random_images_in_flight: set[ConversationKey] = set()
        self._pending_social: dict[tuple[ConversationKey, str], asyncio.Task[None]] = {}
        self._random_reactions_in_flight: set[ConversationKey] = set()
        self._followup_policy = FollowupPolicy(
            config.qq_emoji_followup_enabled,
            config.qq_emoji_followup_quiet_seconds,
            config.qq_emoji_followup_cooldown_seconds,
            config.qq_emoji_followup_round_window_seconds,
            config.qq_emoji_had_emoji_window_seconds,
        )
        self._reply_outbox = ReplyOutbox(
            clock,
            config,
            self._send_reply_part,
            self._record_discarded_reply,
            lambda: self._wake.set(),
            conversation_pace=self._conversation_pace,
        )
        self._interests = None if config.roleplay_mode else interests
        self._findings = findings
        exploration = exploration or ExplorationConfig()
        self._idle = IdleCoordinator(clock, self._call_organ, permissions)
        self._exploration = exploration_runner.ExplorationTracker(
            timeline,
            calendar,
            self._interests,
            findings,
            exploration,
            search,
            reader or WebReader(exploration),
            has_exploration_organ,
        )
        self._conversation._capabilities.exploration_available = lambda: (
            self._exploration.config.enabled
            and self._exploration.search is not None
            and self._exploration.has_organ
        )
        self._pending: deque[tuple[Perception, InboxMessage | None]] = deque()
        self._beat_lock = asyncio.Lock()
        self._deferred_records: deque[Callable[[], Awaitable[None]]] = deque()
        self._background_images: BackgroundImageTrace | None = None
        self._bound_arrivals = 0
        self._unanswered: Inbox[_Heard] = Inbox()  # 记进时间线了、还没开始回复；用户先回（1.8）
        self._web_inbound_queue_limit = web_inbound_queue_limit
        self._thought: _Thought | None = None
        # 判断与回复分开持有：回复交付后仍在跑、等后续拍收取（D110）。
        self._pending_judgments: list[_PendingJudgment] = []
        self._planner_restarts: dict[ConversationKey, int] = {}
        self._inbox_followups: dict[ConversationKey, bool] = {}
        self._debouncers: dict[ConversationKey, MessageDebouncer] = {}
        self._wake = asyncio.Event()
        self._phase = _Phase.NOT_STARTED
        self._shutdown_reason: str | None = None
        self._stop_requested = False
        self._maintenance_paused = False
        self._initiative_handoff_generation = 0
        self._maintenance_task: asyncio.Task[Any] | None = None
        self._downtime: Downtime | None = None
        self._cognitive_state: CognitiveState | None = None
        self._last_broadcast: str | None = None
        # 网页实时事件（3.43）：第一拍读到急停状态之前先不推送，免得停机中漏出事件。
        self.live_events = LiveEventHub()
        self.live_events.pause()
        self._last_round_state: tuple[bool, bool, ConversationKey | None] | None = None

    # ---------- 给通道用的接口 ----------

    @property
    def emoji_selector(self) -> EmojiSelector | None:
        """返回当前负责表情选择的实例，读取的是同一份内存缓存。"""
        return self._conversation.emoji_selector

    update_available_organs = heartbeat_channels.update_available_organs
    _inbox_attention_enabled = heartbeat_channels._inbox_attention_enabled
    planner_tool_definitions = heartbeat_channels.planner_tool_definitions

    @property
    def people_attention(self) -> InboxAttention | None:
        """网页使用运行中的同一份关注名单。"""
        return self._platform_inbox if self._inbox_attention_enabled() else None

    @property
    def social_ledger(self) -> SocialLedger | None:
        """网页人物详情使用运行中的同一份关系账本。"""
        return self._social_ledger

    @property
    def history_retention(self) -> HistoryRetention | None:
        """网页只读待确认范围，并在额外认证后执行确定性清理。"""
        return self._conversation.history_retention

    async def _call_organ(self, request: OrganRequest) -> OrganResponse:
        """在安全网关检查和记账之前选择实际承担该任务的器官。"""
        task = request.context.get("task")
        if task == "emoji":
            organ = resolve_task_organ("replyer", task, self._available_organs)
        else:
            organ = resolve_task_organ(request.organ_id, task, self._available_organs)
        if organ != request.organ_id:
            request = replace(request, organ_id=organ)
        return await observed_organ_call(self._organs, request)

    @property
    def expression_recall(self) -> ExpressionRecall | None:
        """网页维护与心跳共用同一个表达索引补建器。"""
        return self._conversation.expression_recall

    attach_channel = heartbeat_channels.attach_channel
    _can_quote_reply = heartbeat_channels._can_quote_reply
    submit = heartbeat_channels.submit
    _web_inbound_full = heartbeat_channels._web_inbound_full
    set_inbox_route_filter = heartbeat_channels.set_inbox_route_filter
    attach_qzone = heartbeat_channels.attach_qzone
    qzone_status = heartbeat_channels.qzone_status
    set_chat_group_reader = heartbeat_channels.set_chat_group_reader
    set_chat_asset_names = heartbeat_channels.set_chat_asset_names
    enable_qq_actions = heartbeat_channels.enable_qq_actions
    idle_choices_snapshot = heartbeat_rounds.idle_choices_snapshot
    _qzone_ready = heartbeat_idle_tasks._qzone_ready
    on_social_notice = heartbeat_social.on_social_notice

    set_inbox_attachment_reader = heartbeat_channels.set_inbox_attachment_reader
    set_inbox_image_indexer = heartbeat_channels.set_inbox_image_indexer
    _read_background_image = heartbeat_trace._read_background_image
    _describe_background_image = heartbeat_trace._describe_background_image
    _index_background_image = heartbeat_trace._index_background_image
    _cancel_background_images = heartbeat_trace._cancel_background_images
    _wait_for_background_images = heartbeat_trace._wait_for_background_images
    _start_background_images = heartbeat_trace._start_background_images

    on_inbox_message = heartbeat_channels.on_inbox_message
    _schedule_chat_write = staticmethod(heartbeat_social._schedule_chat_write)
    _cancel_chat_rechecks = heartbeat_social._cancel_chat_rechecks
    _observe_qq_social = heartbeat_social._observe_qq_social
    _start_social_task = heartbeat_social._start_social_task
    _social_observation_allowed = heartbeat_social._social_observation_allowed
    _cancel_social_tasks = heartbeat_social._cancel_social_tasks
    _cancel_social_conversation = heartbeat_social._cancel_social_conversation
    _cancel_random_actions = heartbeat_social._cancel_random_actions
    _social_route_current = heartbeat_social._social_route_current
    _social_original_current = staticmethod(heartbeat_social._social_original_current)
    _choose_reaction = heartbeat_social._choose_reaction
    _choose_duel = heartbeat_social._choose_duel
    _deliver_random_social = heartbeat_social._deliver_random_social

    apply_identity_edit = heartbeat_controls.apply_identity_edit
    halt = heartbeat_controls.halt
    resume = heartbeat_controls.resume
    describe_state = heartbeat_observation.describe_state
    async_describe_state = heartbeat_observation.async_describe_state
    _describe_state = heartbeat_observation._describe_state

    def context_message_limit(self) -> int:
        """此刻回复会带多少条最近对话，与实际回复共用档位和压力降档规则（D84）。"""
        return self._current_strategy().message_limit

    async def working_memory_summaries(self) -> dict[str, str]:
        """读取本次运行仍有效的总摘要，供管理网页展示。"""
        return await self._working_memory.summaries() if self._working_memory is not None else {}

    def pseudo_cli_snapshot(self):
        """返回最近一次由心跳构造的模型视野快照。"""
        return self._pseudo_cli_snapshot

    async def pseudo_cli_memory_snapshot(self) -> dict[str, object]:
        """读取观察页需要的精选记忆、摘要、轨迹与最近独白。"""
        items = await self._timeline.async_read(self.focus_memory_store.items, 200)
        activities = await self._timeline.async_read(
            self.focus_memory_store.activities, self._config.focus_activity_retain
        )
        focus_summaries = await self._timeline.async_read(self.focus_memory_store.summaries)
        monologues = await self._timeline.async_query(
            TimelineQuery(
                event_type="inner_monologue", actor_type=ActorType.ME, latest=True, limit=3
            )
        )
        records = await self._timeline.async_read(
            lambda: [self._timeline.get(int(item["record_id"])) for item in items]
        )
        content_by_id = {record.id: record.content for record in records if record is not None}
        enriched_items = [
            {
                **item,
                "content": content_by_id.get(int(item["record_id"]), ""),
                "scope": item.get("scope_label", ""),
            }
            for item in items
        ]
        return {
            "summary": focus_summaries[-1]["content"] if focus_summaries else "",
            "items": enriched_items,
            "activities": [
                {"timestamp": item["timestamp"], "kind": item["kind"], "summary": item["summary"]}
                for item in activities
            ],
            "monologues": [record.content for record in monologues],
        }

    async def _summarize_focus_memory(self) -> None:
        if (
            not self._config.focus_working_memory_enabled
            or not self._config.working_memory_enabled
            or "utils" not in self._available_organs
            or self._current_strategy().effective_tier is EnergyTier.OVERDRAFT
            or self._stop_requested
            or self._maintenance_paused
            or self._thought is not None
            or self._pending
            or self._unanswered
            or not self._permissions.check(ACTION_CALL_ORGAN).allowed
        ):
            return
        if self._focus_compaction_task is not None and not self._focus_compaction_task.done():
            return

        async def compact() -> None:
            await self._focus_memory.compact(
                self._config.working_memory_capacity,
                self._config.working_memory_retain,
                self._clock.now(),
                self._call_organ,
                self._current_strategy().model_preference,
            )
            self._publish_pseudo_cli_change()

        self._focus_compaction_task = asyncio.create_task(
            compact(), name="aureus-focus-memory-compaction"
        )
        self._focus_compaction_task.add_done_callback(self._on_focus_task_done)
        self._focus_tasks.add(self._focus_compaction_task)

    def _publish_pseudo_cli_change(self) -> None:
        self.live_events.publish(LiveEvent(TOPIC_VIEWPORT))

    def _on_focus_task_done(self, task: asyncio.Task[None]) -> None:
        self._focus_tasks.discard(task)
        if task.cancelled():
            return
        try:
            task.result()
        except Exception:
            logger.exception("精选工作记忆后台任务失败")

    async def _record_focus_rule_message(self, record: TimelineRecord) -> None:
        if not self._config.focus_working_memory_enabled:
            return
        scope = record.metadata.get("recipient_id") or record.metadata.get("channel", "")
        await asyncio.to_thread(
            self._focus_memory.record_rule_items,
            (record,),
            reason="自己发出的消息",
            scope_label=str(scope),
            now=self._clock.now(),
        )
        self._publish_pseudo_cli_change()

    def set_pseudo_cli_snapshot(self, snapshot) -> None:
        """更新心跳当前视野并发布轻量观察事件。"""
        self._pseudo_cli_snapshot = snapshot
        self._publish_pseudo_cli_change()

    def language_learning_status(self) -> dict[str, object]:
        """只读的后台学习状态；不包含消息正文或会话标识。"""
        return {
            "pending": self._language_pending(),
            "dropped": sum(
                learner.pending.dropped_count for learner in self._language_learners.values()
            ),
            "status": self._language_last_status,
            "next_at": next_at.isoformat() if (next_at := self._language_due_at()) else None,
        }

    def working_memory_capacity(self) -> int | None:
        """工作记忆启用时返回生效的配置容量。"""
        return self._config.working_memory_capacity if self._config.working_memory_enabled else None

    async def working_memory_focus(self) -> tuple[int, int | None] | None:
        """管理网页所见的工作记忆容量和最早焦点；停用时沿用对话窗口。"""
        if (
            self._working_memory is None
            or not self._config.working_memory_enabled
            or not self._working_memory.is_ready
        ):
            return None
        return self._config.working_memory_capacity, await self._working_memory.focus_boundary()

    _describe_signals = heartbeat_observation._describe_signals

    @property
    def downtime(self) -> Downtime | None:
        """这次醒来前停了多久；还没醒来时是 None。"""
        return self._downtime

    @property
    def identity(self) -> Identity:
        """此刻生效的身份；用户在网页上改了设定后，这里就是改过之后的（D63）。"""
        return self._identity

    def bot_names(self) -> tuple[str, ...]:
        """当前身份的全名和昵称；通道据此判断正文是否点名（D137）。"""
        return (self._identity.facts.name, *self._identity.facts.alias_names)

    @property
    def bot_pronoun(self) -> str:
        """显示当前身份的称谓。"""
        return self._identity.facts.pronoun

    @property
    def cognitive_state(self) -> CognitiveState | None:
        """最近一拍广播的认知状态；还没跳过时是 None。"""
        return self._cognitive_state

    @property
    def is_thinking(self) -> bool:
        """是否有进行中的想法（结果还没被处理）。"""
        return self._thought is not None

    is_replying_to = heartbeat_observation.is_replying_to

    # ---------- 生命周期 ----------

    run = heartbeat_lifecycle.run
    request_stop = heartbeat_lifecycle.request_stop

    @property
    def maintenance_paused(self) -> bool:
        """网页总览是否已请求关机。"""
        return self._maintenance_paused

    set_maintenance_paused = heartbeat_controls.set_maintenance_paused
    wake_up = heartbeat_lifecycle.wake_up
    _restore_hormones = heartbeat_lifecycle._restore_hormones
    _restore_last_conversation = heartbeat_lifecycle._restore_last_conversation
    _record_identity_changes = heartbeat_lifecycle._record_identity_changes
    _announced_version = heartbeat_lifecycle._announced_version

    async def beat(self) -> None:
        """跳一拍；等待读写时让出循环，但不让另一拍并行改状态。

        Raises:
            RuntimeError: 心跳没有在运行。
        """
        async with self._beat_lock:
            if self._phase is not _Phase.RUNNING:
                raise RuntimeError("心跳没有在运行，不能跳")
            await self._beat()

    async def _beat(self) -> None:
        self._collect_indexing_error()
        await self._flush_deferred_records()
        if self._stop_requested:
            return
        pending_cancel = self._maintenance_task
        if pending_cancel is not None and pending_cancel.done():
            if not pending_cancel.cancelled():
                pending_cancel.exception()
            self._maintenance_task = None
        if self._maintenance_paused or self._maintenance_task is not None:
            return
        self._initiative.begin_beat(self._clock.now())
        self._exploration.begin_beat(self._clock.now())
        await self._watch_emergency_stop()
        inbox = self._platform_inbox
        if inbox is not None:
            self._sync_conversation_weariness(inbox)
            await self._take_inbox_priority(inbox)
        # D76：先收下已到的来信，不能把发送前排队的消息算作发送后的回应。
        await self._take_in_perceptions()
        if self._dialogue_feedback is not None:
            await self._dialogue_feedback.settle()
        if inbox is not None:
            await self._take_inbox_followups(inbox)
        if self._stop_requested or self._maintenance_paused:
            return
        self._sticker_followups.tick()
        self._social_receipts.prune(self._clock.now())
        self._reply_outbox.deliver_due()
        await self._deliver_due_typo_corrections()
        await self._flush_deferred_records()
        had_thought = self._thought is not None
        diary_running = bool(self._thought and self._thought.task.get_name() == "aureus-diary")
        await self._collect_finished_thought()
        await self._nightly.refresh_reflection()
        await self._flush_deferred_records()
        await self._collect_finished_judgments()
        await heartbeat_rounds.take_active_inbox(self, inbox)
        await self._memory.index_more()
        self._maybe_start_indexing()
        await self._boredom_drive.finish(self)
        await self._read_body()
        await self._check_stress()
        await self._agenda_hooks.check_agenda()
        expired = inbox is not None and self._expire_inbox_residence(inbox)
        await self._maybe_recheck_chat()
        await heartbeat_rounds.browse_idle_inbox(self, had_thought and not expired)
        thought = self._thought
        if (
            self._unanswered
            and thought is not None
            and thought.task.get_name() == WORKING_MEMORY_TASK
            and any(self._is_bound_user(heard.perception) for heard in self._unanswered)
        ):
            thought.task.cancel()
        if (
            self._unanswered
            and self._thought is not None
            and self._thought.task.get_name() == "aureus-qzone-visit"
        ):
            self._thought.task.cancel()
        await heartbeat_rounds.start_round_tasks(self)
        self._maybe_start_nightly_reflection()
        if not diary_running:
            await self._maybe_start_persona_review()
        self._maybe_consolidate_memory()
        self._maybe_refresh_profiles()
        if self._social_observer is not None:
            self._social_observer.tick(
                can_use_model="fast_model" in self._available_organs
                and self._current_strategy().effective_tier
                not in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
                and not self._halt_status.halted,
                allows=self._social_observation_allowed,
            )
        if self._emoji_maintenance is not None:
            self._emoji_maintenance.maybe_start(self._clock.now())
            if not self._can_label_emoji():
                self._cancel_emoji_label()
        if self._language_maintenance is not None:
            self._language_maintenance.maybe_start(
                self._clock.now(), available=self._can_maintain_language()
            )
        self._publish_round_state()
        await self._broadcast_cognitive_state()
        await self._record_body_sample()

    _sync_conversation_weariness = heartbeat_rounds._sync_conversation_weariness
    _conversation_pace = heartbeat_rounds._conversation_pace

    async def wait_for_thought(self) -> None:
        """等进行中的想法有结果（结果由下一拍处理）。没有在想就立即返回。"""
        thought = self._thought
        if thought is not None:
            await asyncio.wait({thought.task})

    shut_down = heartbeat_lifecycle.shut_down
    _finish_shutdown = heartbeat_lifecycle._finish_shutdown
    _shut_down = heartbeat_lifecycle._shut_down
    finalize_shutdown = heartbeat_lifecycle.finalize_shutdown
    _finalize_shutdown = heartbeat_lifecycle._finalize_shutdown
    # ---------- 每一拍的步骤 ----------

    _watch_emergency_stop = heartbeat_controls._watch_emergency_stop
    _collect_finished_thought = heartbeat_outcomes._collect_finished_thought
    _collect_outcome = heartbeat_outcomes._collect_outcome
    _register_sticker_followup = heartbeat_delivery._register_sticker_followup
    _after_sticker_receipt = heartbeat_delivery._after_sticker_receipt
    allows_emoji_delivery = heartbeat_delivery.allows_emoji_delivery
    _send_reply_part = heartbeat_delivery._send_reply_part
    _typo_receipt = heartbeat_delivery._typo_receipt
    _deliver_due_typo_corrections = heartbeat_delivery._deliver_due_typo_corrections
    _deliver_typo_correction = heartbeat_delivery._deliver_typo_correction
    _after_reply_delivery = heartbeat_delivery._after_reply_delivery
    subagents_snapshot = subagent_callbacks.subagents_snapshot
    planner_ui_snapshot = heartbeat_navigation.planner_ui_snapshot
    _record_discarded_reply = heartbeat_delivery._record_discarded_reply
    _deliver_reply = heartbeat_delivery._deliver_reply

    _register_judgment = heartbeat_judgments._register_judgment
    _collect_finished_judgments = heartbeat_judgments._collect_finished_judgments
    _adopt_judgment = heartbeat_judgments._adopt_judgment
    _record_adopted_judgment = heartbeat_judgments._record_adopted_judgment
    _judgment_source_allowed = heartbeat_judgments._judgment_source_allowed
    _discard_judgment_result = staticmethod(heartbeat_judgments._discard_judgment_result)
    _invalidate_judgments = heartbeat_judgments._invalidate_judgments
    _invalidate_all_judgments = heartbeat_judgments._invalidate_all_judgments
    _record_affinity = heartbeat_judgments._record_affinity
    _affinity_for_context = heartbeat_judgments._affinity_for_context
    _record_triggers = heartbeat_judgments._record_triggers
    _async_read_mood = heartbeat_judgments._async_read_mood
    _async_prepare_mood = heartbeat_judgments._async_prepare_mood
    _mood_outcomes = heartbeat_judgments._mood_outcomes
    _prepare_mood = heartbeat_judgments._prepare_mood
    _record_reply_reference = heartbeat_delivery._record_reply_reference

    _round_metadata = staticmethod(heartbeat_trace._round_metadata)
    live_round_snapshot = heartbeat_trace.live_round_snapshot
    _record_background_images = heartbeat_trace._record_background_images
    _append_background_image_trace = heartbeat_trace._append_background_image_trace
    live_background_image_snapshot = heartbeat_trace.live_background_image_snapshot
    _record_interrupted_round = heartbeat_trace._record_interrupted_round
    _record_round_delivery_block = heartbeat_trace._record_round_delivery_block
    _record_declined = heartbeat_trace._record_declined
    _defer_record = heartbeat_trace._defer_record
    _defer_timeline = heartbeat_trace._defer_timeline
    _flush_deferred_records = heartbeat_trace._flush_deferred_records
    flush_channel_records = heartbeat_trace.flush_channel_records
    _submit_inbox = heartbeat_inbox._submit_inbox
    _thought_conversation = heartbeat_inbox._thought_conversation
    _accepts_inbox_followup = heartbeat_inbox._accepts_inbox_followup
    _debouncer_for = heartbeat_inbox._debouncer_for
    _observe_debounce = heartbeat_inbox._observe_debounce
    _take_inbox_priority = heartbeat_inbox._take_inbox_priority
    _preempt_inbox = heartbeat_inbox._preempt_inbox
    _interrupt_inbox = heartbeat_inbox._interrupt_inbox
    _release_residence_batches = heartbeat_inbox._release_residence_batches
    _discard_residence_batches = heartbeat_inbox._discard_residence_batches
    _discard_inbox_thought = heartbeat_inbox._discard_inbox_thought
    _take_inbox_followups = heartbeat_inbox._take_inbox_followups
    _take_active_inbox = heartbeat_inbox._take_active_inbox
    _restart_planner = heartbeat_inbox._restart_planner
    _requeue_reply = heartbeat_inbox._requeue_reply
    _is_bound_user = heartbeat_inbox._is_bound_user
    _session_enabled = heartbeat_inbox._session_enabled
    _reply_priority = heartbeat_inbox._reply_priority
    _clear_planner_restarts = heartbeat_inbox._clear_planner_restarts
    _maybe_select_inbox = heartbeat_inbox._maybe_select_inbox
    _take_in_perceptions = heartbeat_inbox._take_in_perceptions
    _enqueue_reply = heartbeat_inbox._enqueue_reply
    _peek_reply_batch = heartbeat_inbox._peek_reply_batch
    _identify = heartbeat_inbox._identify
    _chat_round_current = heartbeat_inbox._chat_round_current
    _maybe_recheck_chat = heartbeat_inbox._maybe_recheck_chat
    _residence_waiting_for_delivery = heartbeat_inbox._residence_waiting_for_delivery
    _expire_inbox_residence = heartbeat_inbox._expire_inbox_residence

    _maybe_start_thought = heartbeat_rounds._maybe_start_thought

    def _session_learning_enabled(self, scope: str) -> bool:
        """默认关闭学习；仅会话设置显式开启时允许采集与学习。"""
        return self.session_settings is None or self.session_settings.learning_enabled(scope)

    def _clear_session_learning_buffer(self, scope: str) -> None:
        """关闭会话学习时清空该会话尚未学习的缓冲并取消进行中的任务。"""
        target = normalize_session_scope(scope)
        for key in [
            item_key
            for item_key in self._language_learners
            if normalize_session_scope(item_key[0]) == target
        ]:
            del self._language_learners[key]
        if (
            self._thought is not None
            and self._thought.task.get_name() == language_runner.TASK_NAME
            and not self._session_learning_enabled(scope)
        ):
            self._cancel_language_task()

    def _handle_session_settings_changed(self, scope: str, settings: SessionSettings) -> None:
        """同步静音唤醒与学习开关关闭时的待学缓冲清理。"""
        if (
            not settings.enabled
            and self._platform_inbox is not None
            and self._platform_inbox.residence is not None
        ):
            self._wake.set()
        if not settings.learning_enabled:
            self._clear_session_learning_buffer(scope)

    _has_language_organ = heartbeat_learning._has_language_organ
    _language_pending = heartbeat_learning._language_pending
    _collect_trimmed_learning = heartbeat_learning._collect_trimmed_learning
    _maybe_learn_language = heartbeat_learning._maybe_learn_language
    _finish_language_task = heartbeat_learning._finish_language_task
    _cancel_language_task = heartbeat_learning._cancel_language_task
    _language_due_at = heartbeat_learning._language_due_at
    _maybe_start_initiative = heartbeat_idle_tasks._maybe_start_initiative
    _read_initiative_body = heartbeat_idle_tasks._read_initiative_body
    _maybe_start_exploration = heartbeat_idle_tasks._maybe_start_exploration
    _maybe_start_nightly_reflection = heartbeat_idle_tasks._maybe_start_nightly_reflection
    _maybe_visit_qzone = heartbeat_idle_tasks._maybe_visit_qzone
    _maybe_start_diary = heartbeat_idle_tasks._maybe_start_diary
    _finish_persona_review = heartbeat_idle_tasks._finish_persona_review
    _maybe_start_persona_review = heartbeat_idle_tasks._maybe_start_persona_review
    _maybe_summarize_working_memory = heartbeat_learning._maybe_summarize_working_memory
    _maybe_consolidate_memory = heartbeat_learning._maybe_consolidate_memory
    _profile_refresh_allowed = heartbeat_learning._profile_refresh_allowed
    _maybe_refresh_profiles = heartbeat_learning._maybe_refresh_profiles
    # ---------- 自动建索引（D125） ----------

    _can_label_emoji = heartbeat_indexing._can_label_emoji
    _can_maintain_language = heartbeat_indexing._can_maintain_language
    _cancel_language_maintenance = heartbeat_indexing._cancel_language_maintenance
    _cancel_emoji_label = heartbeat_indexing._cancel_emoji_label
    _maybe_start_indexing = heartbeat_indexing._maybe_start_indexing
    _expression_scopes = heartbeat_indexing._expression_scopes
    _index_builders = heartbeat_indexing._index_builders
    _image_backfill_available = heartbeat_indexing._image_backfill_available
    _build_expression_batch = heartbeat_indexing._build_expression_batch
    _build_emoji_batch = heartbeat_indexing._build_emoji_batch
    _build_image_batch = heartbeat_indexing._build_image_batch
    _build_indexes = heartbeat_indexing._build_indexes
    _indexing_allowed = heartbeat_indexing._indexing_allowed
    _cancel_indexing = heartbeat_indexing._cancel_indexing
    _wait_for_indexing = heartbeat_indexing._wait_for_indexing
    _indexing_finished = heartbeat_indexing._indexing_finished
    _collect_indexing_error = heartbeat_indexing._collect_indexing_error

    _collect_initiative = heartbeat_delivery._collect_initiative

    _decline_unanswered = heartbeat_rounds._decline_unanswered
    _read_body = heartbeat_observation._read_body
    vital_signs = heartbeat_observation.vital_signs
    _record_body_sample = heartbeat_observation._record_body_sample
    _check_stress = heartbeat_observation._check_stress

    _batch_wait_remaining = heartbeat_rounds._batch_wait_remaining
    _describe_agenda_counts = heartbeat_observation._describe_agenda_counts
    _hormone_levels = heartbeat_observation._hormone_levels
    _surprised = heartbeat_observation._surprised

    seconds_until_next_beat = heartbeat_rounds.seconds_until_next_beat
    _debounce_remaining = heartbeat_rounds._debounce_remaining
    _broadcast_cognitive_state = heartbeat_observation._broadcast_cognitive_state
    # ---------- 网页实时事件（3.43） ----------

    _update_live_pause = heartbeat_observation._update_live_pause
    _publish_round_state = heartbeat_observation._publish_round_state
    _round_state = heartbeat_observation._round_state
    # ---------- 想法（后台任务） ----------

    _current_strategy = heartbeat_rounds._current_strategy
    _reply_job = heartbeat_rounds._reply_job
    _conversation_job = heartbeat_rounds._conversation_job
    _agenda_for_context = heartbeat_rounds._agenda_for_context
    _downtime_for_context = heartbeat_rounds._downtime_for_context

    def _on_thought_done(self, _task: asyncio.Task[Any]) -> None:
        # 想法有结果了：立即跳一拍去处理，不等下一个定时拍。
        self._wake.set()

    # ---------- 其他 ----------

    _wait_for_next_beat = heartbeat_lifecycle._wait_for_next_beat
    _settle_thought_before_shutdown = heartbeat_lifecycle._settle_thought_before_shutdown
    _settle_judgments_before_shutdown = heartbeat_lifecycle._settle_judgments_before_shutdown
    _record_abandoned = heartbeat_lifecycle._record_abandoned

    _deliver = heartbeat_delivery._deliver
