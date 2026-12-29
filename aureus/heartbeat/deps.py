"""心跳装配的核心、记忆、社交、通道与配置依赖（D312）。"""

from collections.abc import Callable
from dataclasses import dataclass, fields
from datetime import tzinfo
from random import random
from typing import Any, Required, TypedDict

from aureus.actions.search import SearchProvider
from aureus.actions.web import WebReader
from aureus.agenda import AgendaStore
from aureus.agenda.findings import FindingStore
from aureus.agenda.interests import InterestStore
from aureus.agenda.memos import MemoStore
from aureus.agenda.thoughts import ThoughtStore
from aureus.attention import WorkingMemory
from aureus.body import Body, BodySampleStore
from aureus.common import (
    AttentionDriftConfig,
    BudgetCalendar,
    Clock,
    EmpathyConfig,
    ExplorationConfig,
    HeartbeatConfig,
    IndexingConfig,
    InitiativeConfig,
    JudgeConfig,
    LanguageConfig,
    MemoryConfig,
    PeopleConfig,
    PersonaGrowthConfig,
    StyleGuardConfig,
    VisionConfig,
)
from aureus.common.config import DEFAULT_WEB_INBOUND_QUEUE_LIMIT, CortisolConfig, SpeechRulesConfig
from aureus.feedback import FeedbackStore
from aureus.heartbeat.conversation_deps import ConversationDeps as ConversationDeps
from aureus.heartbeat.diary_runner import DiaryTracker
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.round_trace import OrganCaller
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.heartbeat.typo_generator import ChineseTypoGenerator
from aureus.hormones import Hormones
from aureus.identity import Identity, IdentityHistory
from aureus.memory import EmojiStore, ExpressionVectorIndex, LanguageStore, MemoryIndex
from aureus.mood import Mood
from aureus.organs import PromptStore
from aureus.people import AffinityBook, PeopleDirectory
from aureus.people.social_ledger import SocialLedger
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase


@dataclass(frozen=True, slots=True, kw_only=True)
class HeartbeatCoreDeps:
    """核心时钟、时间线、器官与运行状态。"""

    clock: Clock
    timeline: TimelineDatabase
    organs: OrganCaller
    identity: Identity
    permissions: PermissionChecker
    emergency_stop: EmergencyStop
    serial_organ_calls: bool = False
    timezone: tzinfo | None = None
    body: Body | None = None
    identity_history: IdentityHistory | None = None
    samples: BodySampleStore | None = None
    feedback: FeedbackStore | None = None
    hormones: Hormones | None = None
    mood: Mood | None = None
    prompts: PromptStore | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HeartbeatMemoryDeps:
    """记忆、表达、日记及工作记忆的依赖。"""

    memory: MemoryIndex | None = None
    emoji_store: EmojiStore | None = None
    language: LanguageStore | None = None
    expression_index: ExpressionVectorIndex | None = None
    diary: DiaryTracker | None = None
    working_memory: WorkingMemory | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HeartbeatSocialDeps:
    """人际、议程及兴趣探索的依赖。"""

    people: PeopleDirectory | None = None
    affinity: AffinityBook | None = None
    agenda: AgendaStore | None = None
    calendar: BudgetCalendar | None = None
    interests: InterestStore | None = None
    findings: FindingStore | None = None
    thoughts: ThoughtStore | None = None
    memos: MemoStore | None = None
    search: SearchProvider | None = None
    reader: WebReader | None = None
    social_random: Callable[[], float] = random
    social_ledger: SocialLedger | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HeartbeatChannelDeps:
    """网页与平台收件箱的依赖。"""

    inbox_store: InboxStore | None = None
    session_settings: SessionSettingsStore | None = None
    web_inbound_queue_limit: int = DEFAULT_WEB_INBOUND_QUEUE_LIMIT


@dataclass(frozen=True, slots=True, kw_only=True)
class HeartbeatConfigDeps:
    """心跳及各可选行为的配置。"""

    config: HeartbeatConfig
    indexing: IndexingConfig | None = None
    vision: VisionConfig | None = None
    people_config: PeopleConfig | None = None
    judge: JudgeConfig | None = None
    empathy: EmpathyConfig | None = None
    initiative: InitiativeConfig | None = None
    cortisol: CortisolConfig | None = None
    exploration: ExplorationConfig | None = None
    has_exploration_organ: bool = True
    memory_config: MemoryConfig | None = None
    language_config: LanguageConfig | None = None
    persona_growth: PersonaGrowthConfig | None = None
    has_persona_organ: bool = True
    attention_drift: AttentionDriftConfig | None = None
    style_guard: StyleGuardConfig | None = None
    speech_rules: SpeechRulesConfig | None = None
    typo_generator: ChineseTypoGenerator | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HeartbeatDeps:
    """生产与分组构造入口的显式依赖。"""

    core: HeartbeatCoreDeps
    memory: HeartbeatMemoryDeps
    social: HeartbeatSocialDeps
    channels: HeartbeatChannelDeps
    options: HeartbeatConfigDeps


class LegacyHeartbeatOptions(TypedDict, total=False):
    """原关键字构造入口，供已有调用者过渡。"""

    clock: Required[Clock]
    timeline: Required[TimelineDatabase]
    organs: Required[OrganCaller]
    identity: Required[Identity]
    config: Required[HeartbeatConfig]
    indexing: IndexingConfig | None
    vision: VisionConfig | None
    permissions: Required[PermissionChecker]
    emergency_stop: Required[EmergencyStop]
    serial_organ_calls: bool
    timezone: tzinfo | None
    body: Body | None
    people: PeopleDirectory | None
    people_config: PeopleConfig | None
    identity_history: IdentityHistory | None
    samples: BodySampleStore | None
    feedback: FeedbackStore | None
    judge: JudgeConfig | None
    hormones: Hormones | None
    affinity: AffinityBook | None
    empathy: EmpathyConfig | None
    mood: Mood | None
    agenda: AgendaStore | None
    initiative: InitiativeConfig | None
    cortisol: CortisolConfig | None
    calendar: BudgetCalendar | None
    interests: InterestStore | None
    findings: FindingStore | None
    thoughts: ThoughtStore | None
    memos: MemoStore | None
    exploration: ExplorationConfig | None
    search: SearchProvider | None
    reader: WebReader | None
    has_exploration_organ: bool
    memory: MemoryIndex | None
    emoji_store: EmojiStore | None
    memory_config: MemoryConfig | None
    language: LanguageStore | None
    language_config: LanguageConfig | None
    expression_index: ExpressionVectorIndex | None
    diary: DiaryTracker | None
    persona_growth: PersonaGrowthConfig | None
    has_persona_organ: bool
    inbox_store: InboxStore | None
    working_memory: WorkingMemory | None
    web_inbound_queue_limit: int
    attention_drift: AttentionDriftConfig | None
    style_guard: StyleGuardConfig | None
    speech_rules: SpeechRulesConfig | None
    typo_generator: ChineseTypoGenerator | None
    social_random: Callable[[], float]
    social_ledger: SocialLedger | None
    session_settings: SessionSettingsStore | None


def group_legacy_options(options: LegacyHeartbeatOptions) -> HeartbeatDeps:
    """把旧关键字归入依赖组，缺省值由各组初始化。"""
    remaining = dict(options)

    def take(group: Any) -> dict[str, Any]:
        return {
            field.name: remaining.pop(field.name)
            for field in fields(group)
            if field.name in remaining
        }

    groups = HeartbeatDeps(
        core=HeartbeatCoreDeps(**take(HeartbeatCoreDeps)),
        memory=HeartbeatMemoryDeps(**take(HeartbeatMemoryDeps)),
        social=HeartbeatSocialDeps(**take(HeartbeatSocialDeps)),
        channels=HeartbeatChannelDeps(**take(HeartbeatChannelDeps)),
        options=HeartbeatConfigDeps(**take(HeartbeatConfigDeps)),
    )
    if remaining:
        raise TypeError(f"未知的心跳依赖：{', '.join(remaining)}")
    return groups
