"""兼容既有网页装配入口（D312）。"""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI

from aureus.background import JobQueue, ReadModelRegistry
from aureus.channels import QQAvatars, QQDesktop, WebChannel
from aureus.common import Clock, LanguageConfig, WebConfig
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.history_retention import HistoryRetention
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
from aureus.people import (
    AccountLink,
    AffinityBook,
    PeopleDirectory,
)
from aureus.people.social_ledger import SocialLedger
from aureus.plugins import PluginBackendHost
from aureus.plugins.marketplace import PluginMarketplace
from aureus.safety import Ledger
from aureus.timeline import TimelineDatabase

from .api_contracts import PlannerToolMode
from .app_context import WebAppContext, WebCoreDeps, WebFeatureFlags, WebServiceDeps, WebStoreDeps
from .auth import WebAuth
from .config_files import ConfigService
from .core_bridge import (
    Bridge,
    SameLoopBridge,
)
from .expression_cluster_api import (
    ExpressionClusterGrants,
)
from .expression_cluster_grants import ExpressionClusterDisplay
from .memory_graph_api import (
    GraphGrants,
)
from .session import SessionStore
from .settings import SettingsService
from .timeline_api import HeartbeatView


def create_app(
    *,
    config: WebConfig,
    auth: WebAuth,
    sessions: SessionStore,
    channel: WebChannel,
    timeline: TimelineDatabase,
    settings: SettingsService | None = None,
    heartbeat: HeartbeatView | None = None,
    clock: Clock | None = None,
    config_files: ConfigService | None = None,
    model_runtime: ModelRuntime | None = None,
    prompt_identity: Callable[[], Identity] | None = None,
    planner_tool_definitions: Callable[[PlannerToolMode], tuple[ToolDefinition, ...]] | None = None,
    open_terminal: Callable[[], Awaitable[None]] | None = None,
    request_shutdown: Callable[[], None] | None = None,
    request_restart: Callable[[], None] | None = None,
    maintenance_paused: Callable[[], bool] | None = None,
    set_maintenance_paused: Callable[[bool], None] | None = None,
    run_model_test: Callable[[Callable[[], Awaitable[OrganResponse]]], Awaitable[OrganResponse]]
    | None = None,
    qq_link: AccountLink | None = None,
    qq_status: Callable[[], dict[str, bool | str | None]] | None = None,
    inbox_store: InboxStore | None = None,
    inbox_retention: HistoryRetention | None = None,
    allows_inbox_conversation: Callable[[ConversationKey], bool] | None = None,
    inbox_archive_account_id: str | None = None,
    read_inbox_attachment: AttachmentReader | None = None,
    qq_desktop: QQDesktop | None = None,
    qq_avatars: QQAvatars | None = None,
    allows_qq_delivery: Callable[[], bool] | None = None,
    resource_language: LanguageStore | None = None,
    learning_language_config: LanguageConfig | None = None,
    resource_memory: MemoryIndex | None = None,
    resource_images: InboxImageIndex | None = None,
    resource_people: PeopleDirectory | None = None,
    resource_memory_dir: Path | None = None,
    resource_emojis: EmojiStore | None = None,
    suggest_emoji_replacement: Callable[[OrganRequest], Awaitable[OrganResponse]] | None = None,
    resource_database: Path | None = None,
    recall_feedback_enabled: bool = False,
    memory_graph_grants: GraphGrants | None = None,
    memory_graph_display: MemoryGraphDisplay | None = None,
    expression_cluster_store: ExpressionClusterStore | None = None,
    expression_cluster_grants: ExpressionClusterGrants | None = None,
    expression_cluster_display: ExpressionClusterDisplay | None = None,
    embedding_progress: EmbeddingProgress | None = None,
    expression_recall: ExpressionRecall | None = None,
    learning_call: Callable[[OrganRequest], Awaitable[OrganResponse]] | None = None,
    live_events: LiveEventHub | None = None,
    ledger: Ledger | None = None,
    log_dir: Path | None = None,
    crash_summary_path: Path | None = None,
    people_affinity: AffinityBook | None = None,
    people_attention: InboxAttention | None = None,
    social_ledger: SocialLedger | None = None,
    session_settings: SessionSettingsStore | None = None,
    workbench_id_backfill: WorkbenchIdBackfill | None = None,
    background_jobs: JobQueue | None = None,
    read_models: ReadModelRegistry | None = None,
    bridge: Bridge | None = None,
    overview_snapshot_cache_enabled: bool | None = None,
    plugins_dir: Path | None = None,
    plugin_data_dir: Path | None = None,
    plugin_backends: PluginBackendHost | None = None,
    marketplace: PluginMarketplace | None = None,
    serve_static: bool = True,
) -> FastAPI:
    """兼容既有关键字调用，新装配使用 create_app_from_context（D312）。"""
    from .server import create_app_from_context

    return create_app_from_context(
        WebAppContext(
            core=WebCoreDeps(
                config=config,
                auth=auth,
                clock=clock,
                bridge=bridge if bridge is not None else SameLoopBridge(),
                live_hub=live_events if live_events is not None else LiveEventHub(),
                channel=channel,
                heartbeat=heartbeat,
            ),
            stores=WebStoreDeps(
                timeline_db=timeline,
                session_store=sessions,
                inbox_store=inbox_store,
                resource_language=resource_language,
                resource_memory=resource_memory,
                resource_images=resource_images,
                people_directory=resource_people,
                resource_emojis=resource_emojis,
                resource_database=resource_database,
                resource_memory_dir=resource_memory_dir,
                expression_cluster_store=expression_cluster_store,
                ledger=ledger,
                log_dir=log_dir,
                crash_summary_path=crash_summary_path,
                people_affinity=people_affinity,
                social_ledger=social_ledger,
                session_settings=session_settings,
                plugins_dir=plugins_dir,
                plugin_data_dir=plugin_data_dir,
                background_jobs=background_jobs,
                read_models=read_models,
            ),
            services=WebServiceDeps(
                settings_service=settings,
                config_service=config_files,
                model_runtime=model_runtime,
                prompt_identity=prompt_identity,
                planner_tool_definitions=planner_tool_definitions,
                open_terminal=open_terminal,
                request_shutdown=request_shutdown,
                request_restart=request_restart,
                maintenance_paused=maintenance_paused,
                set_maintenance_paused=set_maintenance_paused,
                run_model_test=run_model_test,
                qq_link=qq_link,
                qq_status=qq_status,
                inbox_retention=inbox_retention,
                allows_inbox_conversation=allows_inbox_conversation,
                inbox_archive_account_id=inbox_archive_account_id,
                read_inbox_attachment=read_inbox_attachment,
                qq_desktop=qq_desktop,
                qq_avatars=qq_avatars,
                allows_qq_delivery=allows_qq_delivery,
                learning_language_config=learning_language_config,
                suggest_emoji_replacement=suggest_emoji_replacement,
                memory_graph_grants=memory_graph_grants,
                memory_graph_display=memory_graph_display,
                expression_cluster_grants=expression_cluster_grants,
                expression_cluster_display=expression_cluster_display,
                embedding_progress=embedding_progress,
                expression_recall=expression_recall,
                learning_call=learning_call,
                people_attention=people_attention,
                workbench_id_backfill=workbench_id_backfill,
                plugin_backends=plugin_backends,
                marketplace=marketplace,
            ),
            flags=WebFeatureFlags(
                recall_feedback_enabled=recall_feedback_enabled,
                overview_snapshot_cache_enabled=(
                    config.overview_snapshot_cache_enabled
                    if overview_snapshot_cache_enabled is None
                    else overview_snapshot_cache_enabled
                ),
                serve_static=serve_static,
                qq_avatars_enabled=config.qq_avatars_enabled,
                incremental_updates_enabled=config.incremental_updates_enabled,
            ),
        )
    )
