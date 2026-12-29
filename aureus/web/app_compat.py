"""Typed keyword compatibility for existing Web clients (D312)."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypedDict, Unpack

from fastapi import FastAPI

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
from .heartbeat_view import HeartbeatView
from .memory_graph_api import (
    GraphGrants,
)
from .session import SessionStore
from .settings import SettingsService


class _LegacyOptions(TypedDict, total=False):
    """Optional keywords supported by the original public factory."""

    settings: SettingsService | None
    heartbeat: HeartbeatView | None
    clock: Clock | None
    config_files: ConfigService | None
    model_runtime: ModelRuntime | None
    prompt_identity: Callable[[], Identity] | None
    planner_tool_definitions: Callable[[PlannerToolMode], tuple[ToolDefinition, ...]] | None
    open_terminal: Callable[[], Awaitable[None]] | None
    request_shutdown: Callable[[], None] | None
    request_restart: Callable[[], None] | None
    maintenance_paused: Callable[[], bool] | None
    set_maintenance_paused: Callable[[bool], None] | None
    run_model_test: (
        Callable[[Callable[[], Awaitable[OrganResponse]]], Awaitable[OrganResponse]] | None
    )
    qq_link: AccountLink | None
    snowluma: SnowLuma | None
    qq_status: Callable[[], dict[str, bool | str | None]] | None
    inbox_store: InboxStore | None
    inbox_retention: HistoryRetention | None
    image_history: ImageHistory | None
    allows_inbox_conversation: Callable[[ConversationKey], bool] | None
    inbox_archive_account_id: str | None
    read_inbox_attachment: AttachmentReader | None
    qq_desktop: QQDesktop | None
    qq_avatars: QQAvatars | None
    allows_qq_delivery: Callable[[], bool] | None
    resource_language: LanguageStore | None
    learning_language_config: LanguageConfig | None
    resource_memory: MemoryIndex | None
    resource_images: InboxImageIndex | None
    resource_people: PeopleDirectory | None
    resource_memory_dir: Path | None
    resource_emojis: EmojiStore | None
    suggest_emoji_replacement: Callable[[OrganRequest], Awaitable[OrganResponse]] | None
    resource_database: Path | None
    recall_feedback_enabled: bool
    memory_graph_grants: GraphGrants | None
    memory_graph_display: MemoryGraphDisplay | None
    expression_cluster_store: ExpressionClusterStore | None
    expression_cluster_grants: ExpressionClusterGrants | None
    expression_cluster_display: ExpressionClusterDisplay | None
    embedding_progress: EmbeddingProgress | None
    expression_recall: ExpressionRecall | None
    learning_call: Callable[[OrganRequest], Awaitable[OrganResponse]] | None
    live_events: LiveEventHub | None
    ledger: Ledger | None
    log_dir: Path | None
    crash_summary_path: Path | None
    people_affinity: AffinityBook | None
    people_attention: InboxAttention | None
    social_ledger: SocialLedger | None
    session_settings: SessionSettingsStore | None
    memos: MemoStore | None
    workbench_id_backfill: WorkbenchIdBackfill | None
    background_jobs: JobQueue | None
    read_models: ReadModelRegistry | None
    bridge: Bridge | None
    overview_snapshot_cache_enabled: bool | None
    plugins_dir: Path | None
    plugin_data_dir: Path | None
    plugin_backends: PluginBackendHost | None
    marketplace: PluginMarketplace | None
    serve_static: bool


def create_app(
    *,
    config: WebConfig,
    auth: WebAuth,
    sessions: SessionStore,
    channel: WebChannel,
    timeline: TimelineDatabase,
    **options: Unpack[_LegacyOptions],
) -> FastAPI:
    """Keep the original keyword contract while routing through the grouped factory."""
    from .server import create_app_from_context

    for name in options:
        if name not in _LegacyOptions.__optional_keys__:
            raise TypeError(f"create_app() got an unexpected keyword argument {name!r}")
    bridge = options.get("bridge")
    live_events = options.get("live_events")
    return create_app_from_context(
        WebAppContext(
            core=WebCoreDeps(
                config=config,
                auth=auth,
                clock=options.get("clock"),
                bridge=bridge if bridge is not None else SameLoopBridge(),
                live_hub=live_events if live_events is not None else LiveEventHub(),
                channel=channel,
                heartbeat=options.get("heartbeat"),
            ),
            stores=WebStoreDeps(
                timeline_db=timeline,
                session_store=sessions,
                inbox_store=options.get("inbox_store"),
                resource_language=options.get("resource_language"),
                resource_memory=options.get("resource_memory"),
                resource_images=options.get("resource_images"),
                people_directory=options.get("resource_people"),
                resource_emojis=options.get("resource_emojis"),
                resource_database=options.get("resource_database"),
                resource_memory_dir=options.get("resource_memory_dir"),
                expression_cluster_store=options.get("expression_cluster_store"),
                ledger=options.get("ledger"),
                log_dir=options.get("log_dir"),
                crash_summary_path=options.get("crash_summary_path"),
                people_affinity=options.get("people_affinity"),
                social_ledger=options.get("social_ledger"),
                session_settings=options.get("session_settings"),
                memos=options.get("memos"),
                plugins_dir=options.get("plugins_dir"),
                plugin_data_dir=options.get("plugin_data_dir"),
                background_jobs=options.get("background_jobs"),
                read_models=options.get("read_models"),
            ),
            services=WebServiceDeps(
                settings_service=options.get("settings"),
                config_service=options.get("config_files"),
                model_runtime=options.get("model_runtime"),
                prompt_identity=options.get("prompt_identity"),
                planner_tool_definitions=options.get("planner_tool_definitions"),
                open_terminal=options.get("open_terminal"),
                request_shutdown=options.get("request_shutdown"),
                request_restart=options.get("request_restart"),
                maintenance_paused=options.get("maintenance_paused"),
                set_maintenance_paused=options.get("set_maintenance_paused"),
                run_model_test=options.get("run_model_test"),
                qq_link=options.get("qq_link"),
                snowluma=options.get("snowluma"),
                qq_status=options.get("qq_status"),
                inbox_retention=options.get("inbox_retention"),
                image_history=options.get("image_history"),
                allows_inbox_conversation=options.get("allows_inbox_conversation"),
                inbox_archive_account_id=options.get("inbox_archive_account_id"),
                read_inbox_attachment=options.get("read_inbox_attachment"),
                qq_desktop=options.get("qq_desktop"),
                qq_avatars=options.get("qq_avatars"),
                allows_qq_delivery=options.get("allows_qq_delivery"),
                learning_language_config=options.get("learning_language_config"),
                suggest_emoji_replacement=options.get("suggest_emoji_replacement"),
                memory_graph_grants=options.get("memory_graph_grants"),
                memory_graph_display=options.get("memory_graph_display"),
                expression_cluster_grants=options.get("expression_cluster_grants"),
                expression_cluster_display=options.get("expression_cluster_display"),
                embedding_progress=options.get("embedding_progress"),
                expression_recall=options.get("expression_recall"),
                learning_call=options.get("learning_call"),
                people_attention=options.get("people_attention"),
                workbench_id_backfill=options.get("workbench_id_backfill"),
                plugin_backends=options.get("plugin_backends"),
                marketplace=options.get("marketplace"),
            ),
            flags=WebFeatureFlags.from_config(
                config,
                recall_feedback_enabled=options.get("recall_feedback_enabled", False),
                overview_snapshot_cache_enabled=options.get("overview_snapshot_cache_enabled"),
                serve_static=options.get("serve_static", True),
            ),
        )
    )
