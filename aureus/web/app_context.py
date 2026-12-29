"""网页服务装配所用的依赖组（D312）。"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from aureus.agenda.memos import MemoStore
from aureus.background import JobQueue, ReadModelRegistry
from aureus.channels import QQAvatars, QQDesktop, WebChannel
from aureus.common import Clock, LanguageConfig, WebConfig
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import ModelRuntime
from aureus.core.snowluma import SnowLuma
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.image_history import ImageHistory
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import AttachmentReader
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.live import LiveEventHub
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.identity import Identity
from aureus.memory import (
    EmojiStore,
    ExpressionClusterStore,
    LanguageStore,
    MemoryGraphDisplay,
    MemoryIndex,
)
from aureus.memory.workbench_id_backfill import WorkbenchIdBackfill
from aureus.organs import OrganRequest, OrganResponse, ToolDefinition
from aureus.people import AccountLink, AffinityBook, PeopleDirectory
from aureus.people.social_ledger import SocialLedger
from aureus.plugins import PluginBackendHost
from aureus.plugins.marketplace import PluginMarketplace
from aureus.safety import Ledger
from aureus.timeline import TimelineDatabase

from .api_contracts import PlannerToolMode
from .auth import WebAuth
from .config_files import ConfigService
from .core_bridge import Bridge
from .expression_cluster_api import ExpressionClusterGrants
from .expression_cluster_grants import ExpressionClusterDisplay
from .heartbeat_view import HeartbeatView
from .memory_graph_api import GraphGrants
from .session import SessionStore
from .settings import SettingsService


@dataclass(frozen=True, slots=True, kw_only=True)
class WebCoreDeps:
    """核心运行依赖和网页使用的跨循环桥。"""

    config: WebConfig
    auth: WebAuth
    clock: Clock | None
    bridge: Bridge
    live_hub: LiveEventHub
    channel: WebChannel
    heartbeat: HeartbeatView | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class WebStoreDeps:
    """网页路由读取或写入的数据存储及目录。"""

    timeline_db: TimelineDatabase
    session_store: SessionStore
    inbox_store: InboxStore | None = None
    resource_language: LanguageStore | None = None
    resource_memory: MemoryIndex | None = None
    resource_images: InboxImageIndex | None = None
    people_directory: PeopleDirectory | None = None
    resource_emojis: EmojiStore | None = None
    resource_database: Path | None = None
    resource_memory_dir: Path | None = None
    expression_cluster_store: ExpressionClusterStore | None = None
    ledger: Ledger | None = None
    log_dir: Path | None = None
    crash_summary_path: Path | None = None
    people_affinity: AffinityBook | None = None
    social_ledger: SocialLedger | None = None
    session_settings: SessionSettingsStore | None = None
    memos: MemoStore | None = None
    plugins_dir: Path | None = None
    plugin_data_dir: Path | None = None
    background_jobs: JobQueue | None = None
    read_models: ReadModelRegistry | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class WebServiceDeps:
    """按路由能力提供的可选操作与已装配的服务。"""

    settings_service: SettingsService | None = None
    config_service: ConfigService | None = None
    model_runtime: ModelRuntime | None = None
    prompt_identity: Callable[[], Identity] | None = None
    planner_tool_definitions: Callable[[PlannerToolMode], tuple[ToolDefinition, ...]] | None = None
    open_terminal: Callable[[], Awaitable[None]] | None = None
    request_shutdown: Callable[[], None] | None = None
    request_restart: Callable[[], None] | None = None
    maintenance_paused: Callable[[], bool] | None = None
    set_maintenance_paused: Callable[[bool], None] | None = None
    run_model_test: (
        Callable[[Callable[[], Awaitable[OrganResponse]]], Awaitable[OrganResponse]] | None
    ) = None
    qq_link: AccountLink | None = None
    snowluma: SnowLuma | None = None
    qq_status: Callable[[], dict[str, bool | str | None]] | None = None
    inbox_retention: HistoryRetention | None = None
    image_history: ImageHistory | None = None
    allows_inbox_conversation: Callable[[ConversationKey], bool] | None = None
    inbox_archive_account_id: str | None = None
    read_inbox_attachment: AttachmentReader | None = None
    qq_desktop: QQDesktop | None = None
    qq_avatars: QQAvatars | None = None
    allows_qq_delivery: Callable[[], bool] | None = None
    learning_language_config: LanguageConfig | None = None
    suggest_emoji_replacement: Callable[[OrganRequest], Awaitable[OrganResponse]] | None = None
    memory_graph_grants: GraphGrants | None = None
    memory_graph_display: MemoryGraphDisplay | None = None
    expression_cluster_grants: ExpressionClusterGrants | None = None
    expression_cluster_display: ExpressionClusterDisplay | None = None
    embedding_progress: EmbeddingProgress | None = None
    expression_recall: ExpressionRecall | None = None
    learning_call: Callable[[OrganRequest], Awaitable[OrganResponse]] | None = None
    people_attention: InboxAttention | None = None
    workbench_id_backfill: WorkbenchIdBackfill | None = None
    plugin_backends: PluginBackendHost | None = None
    marketplace: PluginMarketplace | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class WebFeatureFlags:
    """由外层装配时决定的网页功能开关。"""

    recall_feedback_enabled: bool = False
    overview_snapshot_cache_enabled: bool = False
    serve_static: bool = True
    qq_avatars_enabled: bool = True
    incremental_updates_enabled: bool = True

    @classmethod
    def from_config(
        cls,
        config: WebConfig,
        *,
        recall_feedback_enabled: bool = False,
        overview_snapshot_cache_enabled: bool | None = None,
        serve_static: bool = True,
    ) -> Self:
        """Apply per-app overrides while retaining configured feature switches."""
        return cls(
            recall_feedback_enabled=recall_feedback_enabled,
            overview_snapshot_cache_enabled=(
                config.overview_snapshot_cache_enabled
                if overview_snapshot_cache_enabled is None
                else overview_snapshot_cache_enabled
            ),
            serve_static=serve_static,
            qq_avatars_enabled=config.qq_avatars_enabled,
            incremental_updates_enabled=config.incremental_updates_enabled,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class WebAppContext:
    """创建网页应用所需的完整依赖和功能配置。"""

    core: WebCoreDeps
    stores: WebStoreDeps
    services: WebServiceDeps
    flags: WebFeatureFlags
