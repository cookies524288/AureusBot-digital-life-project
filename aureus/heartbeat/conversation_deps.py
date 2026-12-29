"""对话流程分组依赖及运行能力。"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import tzinfo

from aureus.agenda import AgendaStore
from aureus.attention import WorkingMemory
from aureus.attention.focus_memory import FocusMemory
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
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.platform_history import PlatformHistory
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.heartbeat.subagent import SubagentWeb
from aureus.heartbeat.subagent_manager import SubagentManager
from aureus.hormones import (
    Hormones,
)
from aureus.memory import (
    EmojiStore,
    ExpressionVectorIndex,
    LanguageStore,
    MemoryIndex,
)
from aureus.organs import (
    OrganRequest,
    OrganResponse,
    PromptStore,
)
from aureus.organs.context_window import ContextAllowance
from aureus.people import AffinityBook, PeopleDirectory
from aureus.people.social_ledger import SocialLedger
from aureus.timeline import (
    TimelineDatabase,
)

type OrganCall = Callable[[OrganRequest], Awaitable[OrganResponse]]


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationCoreDeps:
    """对话时钟、时间线与核心调用设置。"""

    clock: Clock
    timeline: TimelineDatabase
    config: HeartbeatConfig
    call: OrganCall
    timezone: tzinfo | None
    attention_drift: AttentionDriftConfig
    style_guard: StyleGuardConfig | None = None
    speech_rules: SpeechRulesConfig | None = None
    subagent_web: SubagentWeb | None = None
    prompts: PromptStore | None = None
    context_allowances: dict[str, ContextAllowance] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationSocialDeps:
    """人物、情绪与日程依赖。"""

    judge: JudgeConfig | None
    hormones: Hormones | None
    affinity: AffinityBook | None
    empathy: EmpathyConfig | None
    empathy_focus: EmpathyFocus
    agenda: AgendaStore | None
    people: PeopleDirectory | None = None
    people_config: PeopleConfig | None = None
    social_ledger: SocialLedger | None = None
    session_settings: SessionSettingsStore | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationMemoryDeps:
    """长期记忆、语言与工作记忆依赖。"""

    memory: MemoryIndex | None = None
    memory_config: MemoryConfig | None = None
    language: LanguageStore | None = None
    language_config: LanguageConfig | None = None
    expression_index: ExpressionVectorIndex | None = None
    working_memory: WorkingMemory | None = None
    focus_memory: FocusMemory | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationChannelDeps:
    """渠道媒体、权限与历史依赖。"""

    emoji_store: EmojiStore | None = None
    platform_history: PlatformHistory | None = None
    history_retention: HistoryRetention | None = None
    inbox_store: InboxStore | None = None
    vision: VisionConfig | None = None


@dataclass(frozen=True, slots=True)
class ConversationDeps:
    """一处组装对话所需的构造依赖。"""

    core: ConversationCoreDeps
    social: ConversationSocialDeps
    memory: ConversationMemoryDeps
    channels: ConversationChannelDeps
    subagent_manager: SubagentManager | None = None


@dataclass(slots=True)
class ConversationCapabilities:
    """由心跳更新的器官及平台能力，协作器在使用时读取。"""

    vision_organs: frozenset[str] = frozenset()
    has_text_embedding: bool = False
    has_fast_model: bool = False
    has_memory_reranker: bool = False
    knowledge_space: str | None = None
    qq_actions_enabled: bool = False
    qzone: QzonePlatform | None = None
    exploration_available: Callable[[], bool] = lambda: False
    impression_allowed: Callable[[], bool] = lambda: False
    expression_recall: ExpressionRecall | None = None
    _language: LanguageStore | None = None
