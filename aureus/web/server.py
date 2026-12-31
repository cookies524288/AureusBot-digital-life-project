"""网页服务端：登录、改密码、历史对话、WebSocket、设置页和首页（路线图 1.10，D63）。

只做翻译和登录检查：消息交给 WebChannel，密码和登录状态交给 WebAuth。没登录什么都看不到；
还在用默认密码时，登录后只能进改密码接口（D63 第 6 条）。网页路由跑在独立线程的循环里；
访问心跳、器官网关、QQ 连接等核心对象一律经 bridge（D203），只有逐项确认线程安全的
存储（会话库、时间线读池、写门闩保护的 SQLite）可以在工作线程直接使用。
cookie 设成 HttpOnly 加 SameSite=Strict，别的网站发来的请求带不上它；局域网里是明文 HTTP，
所以不加 Secure（D53 第 5 条）。
"""

import asyncio
import logging
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import JSONResponse

from aureus.common import SystemClock
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.heartbeat import EVENT_MESSAGE
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.live import (
    TOPIC_CHAT,
    TOPIC_CONSOLE,
    TOPIC_INBOX,
    TOPIC_RESOURCES,
    TOPIC_TIMELINE,
    LiveEvent,
)
from aureus.heartbeat.memory_summary_source import VISIBLE_SUMMARY_SCOPES, WEB_PRIVATE_SCOPE
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.memory.imported_messages import ImportedPlatformHistory
from aureus.timeline import (
    TimelineRecord,
    VisibilityScope,
)

from .api_contracts import (
    IndexProgressResponse,
)
from .app_compat import create_app as create_app
from .app_context import WebAppContext
from .chat_api import history_message_key, register_chat_routes
from .chat_socket import register_chat_socket
from .config_api import register_config_routes
from .console_assets import register_console_assets, register_shared_assets
from .core_bridge import (
    CoreBusy,
    CoreNotRunning,
    CoreTimeout,
)
from .curation_report_api import register_curation_report_routes
from .data_management_api import TransferFiles, register_data_management_routes
from .expression_cluster_api import (
    register_expression_cluster_grants,
    register_expression_cluster_routes,
)
from .expression_quality_api import register_expression_quality_routes
from .expression_vector_api import register_expression_vector_routes
from .image_memory_access import ImageMemoryAccess
from .inbox_api import (
    InboxHistorySources,
    InboxLiveCallbacks,
    InboxMediaServices,
    register_inbox_routes,
)
from .inbox_operations import register_inbox_operations
from .inbox_retention_api import register_inbox_retention_routes
from .language_package_api import register_language_package_routes
from .learning_scopes import build_learning_workbench
from .learning_workbench_api import register_learning_workbench_routes
from .live_round_api import register_live_round_route
from .meme_wiki_api import register_meme_wiki_routes
from .memo_api import register_memo_routes
from .memory_evidence_api import register_evidence_route
from .memory_graph_api import (
    register_memory_graph_grant_routes,
    register_memory_graph_routes,
)
from .memory_history_api import HistoryAccess
from .memory_inspection_api import register_memory_inspection_routes
from .memory_lifecycle_api import (
    register_memory_lifecycle_routes,
    register_profile_lifecycle_routes,
)
from .memory_transfer_api import register_memory_transfer_routes
from .memory_work_api import register_memory_work_routes
from .monitor_api import register_monitor_routes
from .overview_api import register_overview_route
from .people_api import PeopleServices, ThreadSources, register_people_routes
from .plugin_ui import register_plugin_manifest_routes
from .profile_sources import ProfileSources
from .prompt_api import register_prompt_routes
from .pseudo_cli_api import register_pseudo_cli_routes
from .recall_feedback_api import register_recall_feedback_routes
from .recall_preview import PreviewAccess
from .recall_tuning_api import register_recall_tuning_routes
from .request_timing import RequestTimingMiddleware
from .resource_api import ResourceOperations, ResourceStores, register_resource_routes
from .session_api import (
    SESSION_COOKIE,
    register_config_folder_route,
    register_power_route,
    register_session_routes,
)
from .session_settings_api import register_session_settings_routes
from .settings_api import register_settings_routes
from .text_learning import register_text_learning_routes
from .theme_pack_api import register_theme_pack_routes
from .timeline_api import register_timeline_routes

logger = logging.getLogger(__name__)

STATIC_ROOT = Path(__file__).parent / "static"


def _same_http_origin(request: Request) -> bool:
    return request.headers.get("origin") == f"{request.url.scheme}://{request.url.netloc}"


CORE_BUSY_DETAIL = "核心正忙，未开始执行，可以稍后重试"
CORE_NOT_RUNNING_DETAIL = "核心没有运行，暂时无法处理这个请求"
CORE_TIMEOUT_DETAIL = "已提交，结果未确认，请稍后查看"


async def _core_busy(_request: Request, _error: Exception) -> JSONResponse:
    """核心循环被卡住、请求还没开始执行：可以重试（D203）。"""
    return JSONResponse({"detail": CORE_BUSY_DETAIL}, status_code=503)


async def _core_not_running(_request: Request, _error: Exception) -> JSONResponse:
    """核心循环没有运行或已关闭：明确报错，不在网页循环里退回直接调用（D78）。"""
    return JSONResponse({"detail": CORE_NOT_RUNNING_DETAIL}, status_code=503)


async def _core_timeout(_request: Request, _error: Exception) -> JSONResponse:
    """核心已经开始执行但结果未知：不能当失败重试（D203）。"""
    return JSONResponse({"detail": CORE_TIMEOUT_DETAIL}, status_code=504)


def create_app_from_context(context: WebAppContext) -> FastAPI:
    """用已装配的依赖注册网页服务，不在这里打开存储。"""
    config = context.core.config
    auth = context.core.auth
    clock = context.core.clock
    bridge = context.core.bridge
    live = context.core.live_hub
    channel = context.core.channel
    heartbeat = context.core.heartbeat
    timeline = context.stores.timeline_db
    sessions = context.stores.session_store
    inbox_store = context.stores.inbox_store
    resource_language = context.stores.resource_language
    resource_memory = context.stores.resource_memory
    resource_images = context.stores.resource_images
    resource_people = context.stores.people_directory
    resource_emojis = context.stores.resource_emojis
    resource_database = context.stores.resource_database
    resource_memory_dir = context.stores.resource_memory_dir
    expression_cluster_store = context.stores.expression_cluster_store
    ledger = context.stores.ledger
    log_dir = context.stores.log_dir
    people_affinity = context.stores.people_affinity
    social_ledger = context.stores.social_ledger
    session_settings = context.stores.session_settings
    memos_store = context.stores.memos
    plugins_dir = context.stores.plugins_dir
    plugin_data_dir = context.stores.plugin_data_dir
    read_models = context.stores.read_models
    settings = context.services.settings_service
    config_files = context.services.config_service
    model_runtime = context.services.model_runtime
    prompt_identity = context.services.prompt_identity
    planner_tool_definitions = context.services.planner_tool_definitions
    maintenance_paused = context.services.maintenance_paused
    set_maintenance_paused = context.services.set_maintenance_paused
    run_model_test = context.services.run_model_test
    inbox_retention = context.services.inbox_retention
    allows_inbox_conversation = context.services.allows_inbox_conversation
    inbox_archive_account_id = context.services.inbox_archive_account_id
    read_inbox_attachment = context.services.read_inbox_attachment
    qq_desktop = context.services.qq_desktop
    qq_avatars = context.services.qq_avatars
    allows_qq_delivery = context.services.allows_qq_delivery
    learning_language_config = context.services.learning_language_config
    suggest_emoji_replacement = context.services.suggest_emoji_replacement
    memory_graph_grants = context.services.memory_graph_grants
    memory_graph_display = context.services.memory_graph_display
    expression_cluster_grants = context.services.expression_cluster_grants
    expression_cluster_display = context.services.expression_cluster_display
    embedding_progress = context.services.embedding_progress
    expression_recall = context.services.expression_recall
    learning_call = context.services.learning_call
    people_attention = context.services.people_attention
    workbench_id_backfill = context.services.workbench_id_backfill
    plugin_backends = context.services.plugin_backends
    marketplace = context.services.marketplace
    recall_feedback_enabled = context.flags.recall_feedback_enabled
    overview_snapshot_cache_enabled = context.flags.overview_snapshot_cache_enabled
    serve_static = context.flags.serve_static

    # 接口文档会把所有接口列给没登录的人看，关掉。
    transfers = TransferFiles(config_files.paths, clock or SystemClock()) if config_files else None
    app = FastAPI(
        title="AureusBot",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=transfers.lifespan if transfers else None,
    )
    # 慢请求只记方法、路由模板、状态码和毫秒数，不含实际编号和查询串（D207）。
    app.add_middleware(RequestTimingMiddleware)
    app.add_exception_handler(CoreBusy, _core_busy)
    app.add_exception_handler(CoreNotRunning, _core_not_running)
    app.add_exception_handler(CoreTimeout, _core_timeout)
    last_chat_delivery = 0

    def publish_timeline_event(record: TimelineRecord) -> None:
        """发布最小游标；聊天回执有独立的前一条序号，不能用全局序号判断遗漏。"""
        nonlocal last_chat_delivery
        if not context.flags.incremental_updates_enabled:
            # Ordinary reads still need a wakeup in other tabs. Do not send cursors.
            live.publish(LiveEvent(TOPIC_TIMELINE, {"event_type": record.event_type}))
            if record.visibility is VisibilityScope.USER_ONLY and (
                record.event_type == EVENT_REPLY_DELIVERED
                or (
                    record.event_type == EVENT_MESSAGE
                    and INTERNAL_REPLY_RECORD not in record.metadata
                )
            ):
                live.publish(LiveEvent(TOPIC_CHAT))
            return
        live.publish(LiveEvent(TOPIC_TIMELINE, {"id": record.id, "event_type": record.event_type}))
        if record.event_type == EVENT_REPLY_DELIVERED and record.metadata.get("channel") == "qq":
            fields = {
                "platform": "qq",
                "account_id": record.metadata.get("account_id"),
                "kind": record.metadata.get("message_type"),
                "recipient_id": record.metadata.get("recipient_id"),
                "temporary_group_id": record.metadata.get("temporary_group_id"),
            }
            if all(fields[name] for name in ("account_id", "kind", "recipient_id")):
                live.publish(LiveEvent(TOPIC_INBOX, {"conversation": fields}))
        if (
            record.event_type == EVENT_REPLY_DELIVERED
            and record.visibility is VisibilityScope.USER_ONLY
        ):
            previous = last_chat_delivery
            last_chat_delivery = record.id
            live.publish(
                LiveEvent(
                    TOPIC_CHAT,
                    {"id": record.id, "previous_id": previous, **history_message_key(record)},
                )
            )
        if (
            record.event_type == EVENT_MESSAGE
            and record.visibility is VisibilityScope.USER_ONLY
            and INTERNAL_REPLY_RECORD not in record.metadata
        ):
            # 用户私聊消息不属于回执链，不带 previous_id，网页只按 id 去重补拉（3.151）。
            live.publish(LiveEvent(TOPIC_CHAT, {"id": record.id, **history_message_key(record)}))

    def publish_console(section: str) -> None:
        """控制台写操作成功后通知其他标签页刷新该分区；载荷只带分区名（D202）。"""
        live.publish(LiveEvent(TOPIC_CONSOLE, {"section": section}))

    def publish_resource(resource: str) -> None:
        """资源写操作成功后通知网页刷新；载荷只带资源名（D202）。"""
        live.publish(LiveEvent(TOPIC_RESOURCES, {"resource": resource}))

    timeline.add_append_listener(publish_timeline_event)
    # 网页服务在独立线程时，钩子必须回到核心循环执行（D203）；同循环测试不改变原行为。
    bridge.add_bind_listener(timeline.bind_listener_loop)

    # 同步依赖会被 FastAPI 放进工作线程，不能和事件循环并发使用同一个 SQLite 连接。
    async def require_session(request: Request) -> str:
        token = request.cookies.get(SESSION_COOKIE, "")
        if not await sessions.touch(token):
            raise HTTPException(401, detail="请先登录。")
        return token

    async def require_ready(token: Annotated[str, Depends(require_session)]) -> str:
        if auth.password_is_default:
            raise HTTPException(403, detail="请先修改默认密码。")
        return token

    async def require_inspection_access(request: Request) -> str:
        token = request.cookies.get(SESSION_COOKIE, "")
        if not await asyncio.to_thread(sessions.is_active, token):
            raise HTTPException(401, detail="请先登录。")
        if auth.password_is_default:
            raise HTTPException(403, detail="请先修改默认密码。")
        return token

    @app.get("/api/organs/{organ}/index-progress", response_model=IndexProgressResponse)
    async def read_index_progress(
        organ: str, token: Annotated[str, Depends(require_inspection_access)], response: Response
    ) -> dict[str, object]:
        if organ not in {"text_embedding", "image_embedding"}:
            raise HTTPException(404, "该器官没有嵌入统计。")
        service = embedding_progress
        if service is None:
            raise HTTPException(503, "当前运行未接入嵌入统计。")
        try:
            spaces = await bridge.run(
                lambda: service.models.embedding_spaces, name="embedding.binding"
            )
            progress = await bridge.call(lambda: service.read(organ), name="embedding.read")
        except (sqlite3.Error, OSError, ValueError) as error:
            logger.warning("嵌入统计读取失败（%s）", type(error).__name__)
            raise HTTPException(503, "暂时无法读取嵌入统计。") from None
        if not await asyncio.to_thread(sessions.is_active, token):
            raise HTTPException(401, "请先登录。")
        if progress is None or not await bridge.run(
            lambda: spaces is service.models.embedding_spaces, name="embedding.binding"
        ):
            raise HTTPException(409, "模型路线已切换，请重新打开配置。")
        response.headers["Cache-Control"] = "no-store"
        return {"items": progress}

    register_session_routes(
        app, context, require_session, require_ready, _same_http_origin, publish_console
    )

    register_chat_routes(
        app,
        require_ready,
        timeline,
        channel,
        bridge,
        heartbeat,
        inbox=inbox_store,
        people=resource_people,
        allows=allows_inbox_conversation,
    )
    register_chat_socket(
        app,
        channel,
        sessions,
        live,
        bridge,
        allows_inbox_conversation,
        inbox=inbox_store,
        password_is_default=lambda: auth.password_is_default,
    )

    # ---------- 设置页接口 ----------

    if settings is not None:
        register_settings_routes(app, settings, require_ready, on_change=publish_console)

    def is_replying_to(conversation: ConversationKey) -> bool:
        assert heartbeat is not None
        return heartbeat.is_replying_to(conversation=conversation)

    files = None
    assets = None
    if config_files is not None:
        runtime = config_files.runtime
        if runtime.qq.inbox_media_enabled:
            files = InboxMediaFiles(
                config_files.paths.inbox_media_dir, runtime.qq.inbox_media_max_bytes
            )
        if runtime.heartbeat.chat_assets_enabled:
            assets = ApprovedAssets(config_files.paths.chat_assets_dir)

    register_inbox_routes(
        app,
        inbox_store,
        require_ready,
        allows_inbox_conversation,
        sources=InboxHistorySources(
            timeline=timeline.platform_history,
            imported=ImportedPlatformHistory(resource_database)
            if resource_database is not None
            else None,
            archive_account_id=inbox_archive_account_id,
        ),
        media_services=InboxMediaServices(
            read_attachment=read_inbox_attachment,
            emojis=resource_emojis,
            avatars=qq_avatars,
            files=files,
            assets=assets,
            caption_index=resource_images,
        ),
        is_active=sessions.is_active,
        callbacks=InboxLiveCallbacks(
            is_replying=is_replying_to if heartbeat is not None else None,
            vlm_configured=(lambda: "vlm" in model_runtime.available_organs)
            if model_runtime
            else None,
        ),
        clock=clock,
        bridge=bridge,
    )
    register_inbox_operations(
        app,
        require_ready,
        sessions.is_active,
        _same_http_origin,
        inbox_store,
        qq_desktop,
        clock,
        allows_qq_delivery,
        sessions.is_revoked,
        bridge=bridge,
    )
    register_inbox_retention_routes(
        app,
        require_ready,
        sessions.is_active,
        _same_http_origin,
        auth,
        inbox_retention,
        allows_inbox_conversation,
        lambda key: live.publish(LiveEvent(TOPIC_INBOX, {"conversation": asdict(key)})),
    )
    if resource_database is not None:
        register_meme_wiki_routes(
            app,
            resource_database,
            clock or SystemClock(),
            require_ready,
            _same_http_origin,
        )
    register_language_package_routes(
        app, require_ready, _same_http_origin, resource_language, clock
    )
    register_expression_quality_routes(
        app,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        resource_language,
        timeline,
        inbox_store,
        allows_inbox_conversation,
        clock,
    )
    register_memory_graph_routes(
        app,
        require_ready,
        resource_memory,
        memory_graph_grants,
        sessions.is_active,
        display=memory_graph_display,
    )
    register_memory_graph_grant_routes(
        app,
        require_ready,
        sessions.is_active,
        _same_http_origin,
        auth,
        memory_graph_display,
        publish_resource,
    )

    async def emoji_coverage() -> dict[str, object] | None:
        service = embedding_progress
        assert service is not None
        return await bridge.call(lambda: service.emoji_coverage(), name="embedding.emoji_coverage")

    async def expression_scopes() -> frozenset[str]:
        service = embedding_progress
        assert service is not None
        return await bridge.call(lambda: service.expression_scopes(), name="embedding.scopes")

    workbench = build_learning_workbench(
        resource_language=resource_language,
        resource_emojis=resource_emojis,
        clock=clock or SystemClock(),
        inbox_store=inbox_store,
        allows_inbox_conversation=allows_inbox_conversation,
        session_settings=session_settings,
        learning_language_config=learning_language_config,
        emoji_coverage=emoji_coverage if embedding_progress is not None else None,
        invalidate=read_models.mark_dirty if read_models is not None else None,
    )

    async def expression_space() -> str | None:
        service = embedding_progress
        if service is None:
            return None
        return await bridge.run(
            lambda: (
                service.models.embedding_spaces.expression
                if service.expression_index is not None
                else None
            ),
            name="embedding.expression_space",
        )

    # The worker-safe store is wired once. Requests check its active space on the core loop.
    cluster_store = expression_cluster_store
    if cluster_store is None and embedding_progress is not None:
        cluster_store = embedding_progress.expression_index
    register_expression_cluster_routes(
        app,
        require_ready,
        resource_language,
        cluster_store,
        expression_cluster_grants,
        sessions.is_active,
        display=expression_cluster_display,
        scopes=expression_scopes if embedding_progress is not None else None,
        workbench=workbench,
        active_space=expression_space,
    )
    register_expression_cluster_grants(
        app,
        require_ready,
        sessions.is_active,
        _same_http_origin,
        auth,
        expression_cluster_display,
        expression_scopes if embedding_progress is not None else None,
    )
    register_expression_vector_routes(
        app,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        embedding_progress,
        expression_recall,
        bridge=bridge,
    )
    register_memory_inspection_routes(
        app, require_inspection_access, resource_memory, channel.user_visibility
    )

    def can_show_summary(scope: tuple[str, str]) -> bool:
        if scope == WEB_PRIVATE_SCOPE:
            return channel.user_visibility is VisibilityScope.USER_ONLY
        route, visibility = scope
        return (
            allows_inbox_conversation is not None
            and inbox_store is not None
            and visibility in VISIBLE_SUMMARY_SCOPES
            and route.startswith("[")
            and allows_inbox_conversation(ConversationKey.from_scope_key(route))
        )

    register_evidence_route(
        app,
        require_inspection_access,
        _same_http_origin,
        sessions.is_active,
        resource_memory,
        can_show_summary,
        inbox_store,
        timeline,
    )
    register_memory_transfer_routes(
        app,
        require_ready,
        _same_http_origin,
        resource_memory,
        clock,
        require_preview_access=require_inspection_access,
        can_show_summary=can_show_summary,
        people=resource_people,
        on_change=publish_resource,
    )

    async def memory_work_status(purpose: str) -> tuple[str, bool]:
        heartbeat = context.core.heartbeat
        if heartbeat is None:
            return "未连接记忆整理服务", False
        return await bridge.run(
            lambda: heartbeat.memory_work_status(purpose), name="memory.work_status"
        )

    history_access = HistoryAccess(
        resource_people, inbox_store, config_files, can_show_summary, clock or SystemClock()
    )
    register_memory_work_routes(
        app,
        require_inspection_access,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        resource_memory,
        history_access,
        memory_work_status,
        publish_resource,
    )
    profile_refresh = (
        ProfileRefresh(resource_memory, clock)
        if resource_memory is not None and clock is not None
        else None
    )
    profile_sources = ProfileSources(
        people=resource_people, refresh=profile_refresh, can_show_summary=can_show_summary
    )
    register_resource_routes(
        app,
        require_ready,
        ResourceStores(
            language=resource_language,
            memory=resource_memory,
            images=resource_images,
            memory_dir=resource_memory_dir,
            emojis=resource_emojis,
            database=resource_database,
            inbox=inbox_store,
        ),
        same_origin=_same_http_origin,
        clock=clock,
        profiles=profile_sources,
        operations=ResourceOperations(
            image_memory=ImageMemoryAccess(
                context.services.image_history,
                history_access,
                sessions.is_active,
                lambda: channel.user_visibility is VisibilityScope.USER_ONLY,
            ),
            suggest_emoji_replacement=(
                (
                    lambda request: bridge.call(
                        lambda: suggest_emoji_replacement(request), name="gateway.emoji_suggestion"
                    )
                )
                if suggest_emoji_replacement is not None
                else None
            ),
            emoji_vector_coverage=emoji_coverage if embedding_progress is not None else None,
            on_change=publish_resource,
        ),
    )

    register_learning_workbench_routes(
        app,
        workbench,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        workbench_id_backfill=workbench_id_backfill,
    )
    register_text_learning_routes(
        app, require_ready, _same_http_origin, sessions.is_active, learning_call, bridge=bridge
    )
    register_curation_report_routes(
        app, require_ready, resource_database, _same_http_origin, sessions.is_active
    )
    register_memory_lifecycle_routes(
        app,
        require_ready,
        resource_memory,
        _same_http_origin,
        sessions.is_active,
        can_show_summary,
        publish_resource,
    )
    register_recall_tuning_routes(
        app,
        require_inspection_access,
        _same_http_origin,
        sessions.is_active,
        resource_memory,
        config_files,
        can_show_summary,
        publish_console,
        bridge=bridge,
        preview_access=PreviewAccess(resource_people, memory_graph_display, memory_graph_grants),
    )
    register_profile_lifecycle_routes(
        app,
        require_ready,
        resource_people,
        _same_http_origin,
        sessions.is_active,
        publish_console,
    )

    if maintenance_paused is not None and set_maintenance_paused is not None:
        register_power_route(
            app,
            require_ready,
            _same_http_origin,
            bridge,
            maintenance_paused,
            set_maintenance_paused,
            publish_console,
        )

    if heartbeat is not None and clock is not None:
        register_timeline_routes(
            app,
            timeline=timeline,
            heartbeat=heartbeat,
            clock=clock,
            visibility=channel.user_visibility,
            require_ready=require_ready,
            recall_feedback_enabled=recall_feedback_enabled,
            allows_conversation=allows_inbox_conversation,
            bridge=bridge,
        )
        register_overview_route(
            app,
            timeline=timeline,
            heartbeat=heartbeat,
            clock=clock,
            require_ready=require_ready,
            bridge=bridge,
            restart_required=lambda: config_files.restart_required if config_files else False,
            maintenance_paused=maintenance_paused,
            allows_conversation=allows_inbox_conversation,
            overview_snapshot_cache_enabled=overview_snapshot_cache_enabled,
            memos_store=memos_store,
        )
        register_pseudo_cli_routes(
            app, heartbeat=heartbeat, clock=clock, require_ready=require_ready, bridge=bridge
        )
        register_live_round_route(
            app,
            heartbeat=heartbeat,
            require_ready=require_ready,
            is_active=sessions.is_active,
            allows_conversation=allows_inbox_conversation,
            bridge=bridge,
        )
        register_memo_routes(
            app,
            require_ready=require_ready,
            same_origin=_same_http_origin,
            store=memos_store,
            on_change=publish_console,
        )
        register_recall_feedback_routes(
            app,
            timeline,
            require_ready,
            _same_http_origin,
            enabled=recall_feedback_enabled,
            memory=resource_memory,
        )

    if config_files is not None and transfers is not None:
        register_data_management_routes(
            app, transfers, config_files, auth, require_ready, _same_http_origin, sessions.is_active
        )
        config_files.memos = memos_store
        register_config_folder_route(app, config_files, require_ready, _same_http_origin)
        register_config_routes(
            app,
            config_files,
            auth,
            require_ready,
            model_runtime,
            run_model_test,
            planner_tool_definitions=planner_tool_definitions,
            require_active=require_inspection_access,
            same_origin=_same_http_origin,
            active_session=sessions.is_active,
            bridge=bridge,
            on_change=publish_console,
        )
        if (
            model_runtime is not None
            and model_runtime.prompts is not None
            and prompt_identity is not None
            and clock is not None
        ):
            register_prompt_routes(
                app,
                store=model_runtime.prompts,
                files=config_files,
                runtime=config_files.runtime,
                identity=prompt_identity,
                clock=clock,
                require_ready=require_ready,
                bridge=bridge,
                on_change=publish_console,
            )

    # ---------- 网页本身 ----------
    # 和 API 一起加载，避免更新磁盘文件后旧进程提供依赖新接口的页面。
    register_monitor_routes(
        app,
        require_ready=require_ready,
        timeline=timeline,
        ledger=ledger,
        log_dir=log_dir,
        clock=clock or SystemClock(),
    )
    register_session_settings_routes(
        app,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        session_settings,
        lambda key: live.publish(
            LiveEvent(TOPIC_INBOX, {"conversation": asdict(key), "session_settings": True})
        ),
        bridge=bridge,
    )
    register_people_routes(
        app,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        profile_sources,
        services=PeopleServices(
            affinity=people_affinity,
            attention=people_attention,
            memory=resource_memory,
            social_ledger=social_ledger,
        ),
        bridge=bridge,
        sources=ThreadSources(timeline, inbox_store, allows_inbox_conversation),
        on_change=publish_console,
    )
    register_plugin_manifest_routes(
        app,
        plugins_dir,
        require_ready,
        _same_http_origin,
        clock,
        plugin_backends,
        plugin_data_dir,
        marketplace,
        publish_console,
    )

    async def may_preview_theme(request: Request) -> bool:
        token = request.cookies.get(SESSION_COOKIE, "")
        return (
            bool(token)
            and not auth.password_is_default
            and await asyncio.to_thread(sessions.is_active, token)
        )

    register_theme_pack_routes(
        app,
        config_files,
        config.theme_pack,
        require_ready,
        _same_http_origin,
        may_preview_theme,
        publish_console,
    )
    if not serve_static:
        return app

    register_console_assets(app, STATIC_ROOT / "console")
    register_shared_assets(app, STATIC_ROOT)
    return app
