"""控制台试点接口的请求与响应契约（D317）。"""

from datetime import datetime
from typing import Annotated, Any, Literal, NotRequired

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator
from typing_extensions import TypedDict

from aureus.agenda.memos import MAX_MEMO_CONTENT
from aureus.agenda.thoughts import ThoughtKind
from aureus.core.crash_report import CrashSummary
from aureus.core.embedding_progress import ProgressKind, ProgressState
from aureus.heartbeat.impulse_arbiter import ImpulseKind
from aureus.heartbeat.media_context import MediaAvailability
from aureus.heartbeat.media_description import MediaOrigin
from aureus.memory.emoji import MAX_EMOJI_DESCRIPTION

from .auth import MAX_PASSWORD_LENGTH
from .theme_packs import InvalidThemePack, ThemeIcon


class LoginRequest(BaseModel):
    """登录请求。密码长度有上限，超长的请求在算哈希之前就被拒绝。"""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class ChangePasswordRequest(BaseModel):
    """改密码请求。"""

    model_config = ConfigDict(extra="forbid")

    old_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class LoginResponse(BaseModel):
    """登录后是否需要先修改默认密码。"""

    must_change_password: bool


class OkResponse(BaseModel):
    """操作成功回执。"""

    ok: bool


class InboxConversationKeyResponse(BaseModel):
    """会话的完整平台地址。"""

    platform: str
    account_id: str
    kind: str
    recipient_id: str
    temporary_group_id: str | None


class InboxConversationResponse(BaseModel):
    """会话目录中一条已授权的会话摘要。"""

    key: InboxConversationKeyResponse
    name: str
    unread_count: int
    last_message_id: int
    last_timestamp: datetime
    conversation_affinity: int = Field(ge=0, le=100)
    last_message_preview: str | None = None
    avatar_message_id: int | None = None


class InboxArchiveResponse(BaseModel):
    """无法归类到平台会话的历史来源。"""

    archive: Literal["timeline", "imported"]
    name: str


class InboxCatalogResponse(BaseModel):
    """已启用的会话目录和可选原件档案。"""

    enabled: bool
    conversations: list[InboxConversationResponse]
    archives: list[InboxArchiveResponse] = Field(default_factory=list)


class InboxSentMediaResponse(BaseModel):
    """Current meaning of a confirmed image. Its source identity stays inside Inbox."""

    model_config = ConfigDict(extra="forbid")

    position: int = Field(ge=0)
    kind: Literal["sticker", "image"]
    description: str | None = Field(max_length=MAX_EMOJI_DESCRIPTION)
    origin: MediaOrigin
    availability: MediaAvailability


class InboxThreadMessageResponse(BaseModel):
    """会话页中的平台原件或旧时间线消息。"""

    model_config = ConfigDict(extra="allow")

    id: int
    source: Literal["inbox", "timeline"]
    content: str
    sender_group_title: str | None = None
    sender_group_level: str | None = None
    sent_media: list[InboxSentMediaResponse] = Field(default_factory=list)


class InboxThreadResponse(BaseModel):
    """按从新到旧排列的会话消息及下一页游标。"""

    messages: list[InboxThreadMessageResponse]
    next_before_id: int | None
    next_before_source: Literal["timeline"] | None = None


class InboxImageDescriptionResponse(TypedDict):
    """The saved caption or the reason it is unavailable for view=description."""

    description: str | None
    source: Literal["vlm", "emoji_catalog"] | None
    reason: Literal["missing", "failed"] | None
    vlm_available: NotRequired[bool]
    origin: NotRequired[MediaOrigin]


class SessionStatusResponse(LoginResponse):
    """当前会话，以及在当前运行模式可用的控制台能力。"""

    incremental_updates: bool = False
    bot_pronoun: str = ""
    qq_link: bool = False
    restart_instance: str = ""
    can_open_terminal: bool = False
    last_crash: CrashSummary | None = None


class ReplyReferenceResponse(BaseModel):
    """总览显示的最近回复参考。"""

    content: str
    time: str
    visibility: str
    channel: Any


class VitalSignsSnapshot(BaseModel):
    """状态摘要的活动与心流读数。"""

    daily_quota: int | None = None
    optional_ceiling: int | None = None
    month_remaining: int | None = None
    flow_level: float | None = None
    flow_high: bool = False
    expression_pace: float | None = None
    global_boredom: float | None = None
    global_boredom_high: bool = False
    last_boredom_relief: str | None = None


class SubagentStatusItem(BaseModel):
    """操作台允许显示的单项后台任务信息。"""

    task_id: str
    status: Literal["running", "completed", "failed", "timeout", "cancelled"]
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int
    tool_calls: int
    rounds: int


class SubagentsSnapshot(BaseModel):
    """运行中数量和近期任务。"""

    active_count: int
    recent: list[SubagentStatusItem]


class PlannerUiState(BaseModel):
    """聊天界面的可公开状态。"""

    mode: Literal["lobby", "in_conversation", "idle"]
    platform: str | None
    kind: str | None
    conversation_name: str | None
    unread_total: int


class ThoughtSummary(BaseModel):
    """Short-term active thought summary displayed in overview and monitor cards."""

    id: int
    title: str
    kind: ThoughtKind
    passion: float
    due_at: datetime | None


class LastImpulseSnapshot(BaseModel):
    """最近一次空闲冲动的公开仲裁结果。"""

    kind: ImpulseKind
    label: str
    score: float
    runner_up_kind: ImpulseKind | None
    decided_at: datetime
    reason: str


class MemoSummary(BaseModel):
    """Persistent manually maintained memo displayed in the monitor card."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    revision: int = Field(ge=1)
    content: str
    created_at: datetime
    updated_at: datetime


class MemoCreateBody(BaseModel):
    """Request body for adding a memo from the console."""

    model_config = ConfigDict(extra="forbid", strict=True)
    content: str = Field(min_length=1, max_length=MAX_MEMO_CONTENT)


class MemoUpdateBody(MemoCreateBody):
    """Request body for updating a memo from the console."""

    revision: int = Field(ge=1, le=2**63 - 1)


class MemoListResponse(BaseModel):
    """Response for listing persistent memos and capacity metadata."""

    enabled: bool
    max_items: int
    over_capacity: bool
    items: list[MemoSummary] = Field(default_factory=list)


class OverviewResponse(BaseModel):
    """总览的核心状态快照。"""

    version: str
    state_text: str
    thinking: bool
    energy_level: float | None
    energy_tier: str
    current_task: str
    working_memory_capacity: int | None
    maintenance_paused: bool
    restart_required: bool
    built_at: str
    stale: bool
    background_images_running: bool = False
    reply_reference: ReplyReferenceResponse | None
    vital_signs: VitalSignsSnapshot | None = None
    subagents: SubagentsSnapshot | None = None
    planner_ui_state: PlannerUiState | None = None
    thoughts: list[ThoughtSummary] = Field(default_factory=list)
    memos: list[MemoSummary] = Field(default_factory=list)
    memos_enabled: bool = True
    memos_max_items: int
    memos_over_capacity: bool
    last_impulse: LastImpulseSnapshot | None = None


class RuntimeFieldMetadata(BaseModel):
    """设置界面读取的 JSON Schema 扩展。"""

    model_config = ConfigDict(extra="allow")

    title: str
    hint: str
    tab: str
    group: str = ""
    effect: Literal["live", "restart"] = "restart"
    choice_labels: dict[str, str] | None = None
    order: int = 100
    hidden: bool = False
    readonly_reason: str | None = None
    depends_on: str | None = None


# 设置界面消费的 JSON Schema 字段。别名含有 Python 标识符不能使用的字符。
RuntimeSchemaNode = TypedDict(
    "RuntimeSchemaNode",
    {
        "x-aureus-meta": RuntimeFieldMetadata,
        "$ref": str,
        "properties": dict[str, "RuntimeSchemaNode"],
        "$defs": dict[str, "RuntimeSchemaNode"],
        "type": str,
        "description": str,
        "required": list[str],
        "anyOf": list["RuntimeSchemaNode"],
        "enum": list[str | int | float],
        "const": str | int | float,
        "minimum": int | float,
        "maximum": int | float,
        "exclusiveMinimum": int | float,
        "exclusiveMaximum": int | float,
        "default": Any,
    },
    total=False,
)
RuntimeSchemaNode.__pydantic_config__ = ConfigDict(extra="allow")  # pyright: ignore[reportAttributeAccessIssue]


class RuntimeConfigResponse(BaseModel):
    """配置值、设置界面使用的 Schema 和编辑权限。"""

    exists: bool
    config: dict[str, Any]
    schema_document: RuntimeSchemaNode = Field(alias="schema")
    readonly: list[str]
    password_sections: list[str]
    no_default: list[str]
    chat_meme_glossary_count: int
    biochemical_sources: dict[str, str]
    roleplay_mode: bool = False
    pending_runtime: dict[str, Any] = Field(default_factory=dict)
    protected_resets: list[str] = Field(default_factory=list)
    retention_warnings: dict[str, str] = Field(default_factory=dict)


class MemoCapacityRequest(BaseModel):
    """Preview a typed limit or use the server's current default."""

    model_config = ConfigDict(extra="forbid", strict=True)
    max_items: int | None = Field(default=None, ge=1, le=100)
    restore_default: bool = False


class MemoCapacityReview(BaseModel):
    """Saved and effective limits plus the ordered versions subject to removal."""

    saved_limit: int
    active_limit: int
    target_limit: int
    count: int
    candidates: list[MemoSummary]
    snapshot: str


class RuntimePasswordRequest(BaseModel):
    """配置操作的可选确认密码，缺失和非字符串仍按未提供处理。"""

    password: str | None = None

    @field_validator("password", mode="before")
    @classmethod
    def normalize_password(cls, value: object) -> str | None:
        """沿用配置接口对非字符串密码的处理。"""
        return value if isinstance(value, str) else None


class RuntimeEditRequest(RuntimePasswordRequest):
    """按运行配置节提交的改动。"""

    changes: dict[str, Any]
    expected: dict[str, Any] | None = None
    confirm_retention: bool = False
    memo_capacity_snapshot: str | None = None


class RuntimeResetScope(RuntimePasswordRequest):
    """A section supplies its member keys. An omitted list selects the site."""

    fields: list[str] | None = None
    protected: bool = False


class RuntimeResetRequest(RuntimeResetScope):
    """The review token binds a batch operation to its source and scope."""

    snapshot: str
    memo_capacity_snapshot: str | None = None


class RuntimeResetChange(BaseModel):
    """One reviewed override and its activation baseline."""

    key: str
    before: Any
    after: Any
    running: Any


class RuntimeResetPreview(BaseModel):
    """Reviewed effective changes and the matching confirmation token."""

    snapshot: str
    changes: list[RuntimeResetChange]
    memo_capacity: MemoCapacityReview | None = None


class RuntimeRestoreRequest(RuntimePasswordRequest):
    """一项要恢复默认值的配置路径。"""

    field: str
    expected: dict[str, Any] | None = None
    memo_capacity_snapshot: str | None = None


class RuntimeEditResponse(OkResponse):
    """成功保存的配置项和重启状态。"""

    changed: list[str]
    restart_required: bool
    memos_removed: int = Field(default=0, ge=0)


class RuntimeRestoreResponse(BaseModel):
    """单个配置恢复后的有效值。"""

    value: Any
    changed: bool
    restart_required: bool
    memos_removed: int = Field(default=0, ge=0)


class RuntimeRestoreAllResponse(BaseModel):
    """批量恢复后的配置和发生变化的项。"""

    config: dict[str, Any]
    changed: list[str]
    restart_required: bool
    memos_removed: int = Field(default=0, ge=0)


class ThemePackMetadata(BaseModel):
    """对外公布的材质包清单，资源使用同源 URL。"""

    schema_version: Literal[1]
    id: str
    name: str
    version: str
    author: str
    description: str
    modes: list[Literal["light", "dark"]]
    entry_css: list[str]
    motion_presets: dict[str, str]
    icons: dict[str, ThemeIcon]


class ActiveThemePackResponse(BaseModel):
    """当前材质、版本和回退原因。"""

    active_id: str
    pack: ThemePackMetadata
    fallback_to_default: bool
    fallback_reason: str | None
    revision: str


class ThemePackCatalogResponse(BaseModel):
    """可选择的材质包与无效包的诊断。"""

    active_id: str
    packs: list[ThemePackMetadata]
    invalid_packs: list[InvalidThemePack]


class IndexProgressItemResponse(BaseModel):
    """一种器官索引的公开统计。"""

    model_config = ConfigDict(from_attributes=True)

    kind: ProgressKind
    state: ProgressState
    route: int | None
    established: int | None
    eligible: int | None


class IndexProgressResponse(BaseModel):
    """器官的索引覆盖情况。"""

    items: list[IndexProgressItemResponse]


class PlannerToolResponse(BaseModel):
    """工具的名称、说明与参数契约。"""

    model_config = ConfigDict(from_attributes=True)

    name: str
    description: str
    parameters: RuntimeSchemaNode


type PlannerToolMode = Literal["lobby", "in_conversation", "qq_group", "qq_private", "subagent"]


class PlannerToolGroup(BaseModel):
    """按规划器界面聚合工具。"""

    mode: PlannerToolMode
    tools: tuple[PlannerToolResponse, ...]


class PlannerToolsResponse(BaseModel):
    """器官可以使用的规划工具。"""

    tools: tuple[PlannerToolResponse, ...]
    planner_tool_groups: tuple[PlannerToolGroup, ...]


class PromptImagePart(BaseModel):
    """预览中的图片占位。"""

    type: Literal["image"]
    label: str


class PromptTextPart(BaseModel):
    """带有图片的消息中的文字部分。"""

    type: Literal["text"]
    text: str


class PromptMessageResponse(BaseModel):
    """带角色的文字或多模态预览消息。"""

    role: str
    content: str | list[PromptImagePart | PromptTextPart]


class PromptSceneResponse(BaseModel):
    """一个提示词预览场景及发送给模型的消息。"""

    id: str
    label: str
    note: str
    messages: list[PromptMessageResponse]


class PromptPreviewResponse(BaseModel):
    """可供查看的器官提示词场景。"""

    scenes: list[PromptSceneResponse]


# FastAPI 的旧 JSON 编码用 ISO 8601 的 +00:00，继续保留相同格式。
MonitorTimestamp = Annotated[datetime, PlainSerializer(datetime.isoformat, return_type=str)]
MonitorLevel = Literal["error", "warn"]
MonitorSource = Literal["model", "channel", "background", "startup"]


class MonitorWindow(BaseModel):
    """监控问题查询的时间范围。"""

    hours: int
    start: MonitorTimestamp = Field(alias="from")
    end: MonitorTimestamp = Field(alias="to")


class MonitorIssueResponse(BaseModel):
    """同一类问题的公开汇总信息。"""

    key: str
    source: MonitorSource
    level: MonitorLevel
    category: str
    title: str
    impact: str
    suggestion: str
    module: str
    function: str
    count: int
    first_seen: MonitorTimestamp
    last_seen: MonitorTimestamp
    samples: list[str]


class MonitorIssuesResponse(BaseModel):
    """只读监控汇总及日志读取状态。"""

    window: MonitorWindow
    enabled: bool
    items: list[MonitorIssueResponse]
    truncated: bool
    log_readable: bool


class FocusMemoryItemResponse(BaseModel):
    """观察页展示的单条精选工作记忆。"""

    source_kind: Literal["timeline", "inbox"] = "timeline"
    record_id: int
    scope: str
    source: str
    why: str
    content: str


class FocusActivityResponse(BaseModel):
    """观察页展示的单条自我行为轨迹。"""

    timestamp: datetime
    kind: str
    summary: str


class ExperienceResponse(BaseModel):
    """One visible projection. Never return the raw receipt payload."""

    kind: str
    status: str
    observed_at: datetime
    occurred_at: datetime | None
    attribution: str
    text: str
    source_label: str
    reason: str
    timeline_id: int | None


class ExperienceGroupResponse(BaseModel):
    """A complete, ordered group occupying one short-term slot."""

    key: str
    protected: bool
    members: list[ExperienceResponse]


class ShortTermResponse(BaseModel):
    """One page of short-term memory with totals for this snapshot."""

    as_of: datetime
    capacity: int
    retain: int
    pending_groups: int
    visible_groups: int
    source_count: int
    groups: list[ExperienceGroupResponse]
    activities: list[FocusActivityResponse]
    has_older: bool
    next_before: str | None


class MidTermResponse(BaseModel):
    """Rolling summary and reflection have independent provenance."""

    state: Literal["empty", "pending", "ready", "stale", "cleared", "error"]
    rolling_text: str
    updated_at: datetime | None
    source_count: int
    reflection_text: str


class PseudoCliWorkingMemoryResponse(BaseModel):
    """伪 CLI 当前关联的精选记忆和近期自述。"""

    summary: str
    items: list[FocusMemoryItemResponse]
    activities: list[FocusActivityResponse]
    monologues: list[str]
    short_term: ShortTermResponse | None = None
    mid_term: MidTermResponse | None = None
    index_available: bool | None = None


class PseudoCliToolResponse(BaseModel):
    """伪 CLI 当前分类工具的简要描述。"""

    name: str
    brief: str


class PlannerImageResponse(BaseModel):
    """One submitted image, available only while its originating request remains current."""

    position: int
    label: str
    mime: str
    image_ref: str
    tier: Literal["high", "thumbnail"] | None = None
    width: int | None = None
    height: int | None = None


class RecallDispatchResponse(BaseModel):
    """Opaque IDs for fitted spans sent to a main Planner or Replyer."""

    task: Literal["plan", "reply"]
    sources: list[str]
    natural: list[str]
    explicit: list[str]


class PseudoCliSnapshotResponse(BaseModel):
    """观察页使用的 Planner 伪 CLI 屏幕快照。"""

    mode: Literal["lobby", "in_conversation", "idle"]
    page_kind: Literal["lobby", "conversation", "qzone", "idle"] | None = None
    updated_at: datetime
    active_scope: str | None
    page_index: int
    has_older: bool
    has_newer: bool
    pending_newer_count: int
    title_bar: str
    body_text: str
    status_bar: str
    full_screen_text: str
    model_context_text: str
    request_source: str = ""
    request_started_at: datetime | None = None
    request_status: Literal["completed", "failed", "cancelled"] | None = None
    request_dispatched: bool = False
    request_images: list[PlannerImageResponse] = Field(default_factory=list)
    recall_dispatches: list[RecallDispatchResponse] = Field(default_factory=list)
    tools_by_category: dict[str, list[PseudoCliToolResponse]]
    working_memory: PseudoCliWorkingMemoryResponse
    layers: list[str] = Field(default_factory=list)
