"""网页服务端：登录、改密码、历史对话、WebSocket、设置页和首页（路线图 1.10，D63）。

只做翻译和登录检查：消息交给 WebChannel，密码和登录状态交给 WebAuth。没登录什么都看不到；
还在用默认密码时，登录后只能进改密码接口（D63 第 6 条）。网页路由跑在独立线程的循环里；
访问心跳、器官网关、QQ 连接等核心对象一律经 bridge（D203），只有逐项确认线程安全的
存储（会话库、时间线读池、写门闩保护的 SQLite）可以在工作线程直接使用。
cookie 设成 HttpOnly 加 SameSite=Strict，别的网站发来的请求带不上它；局域网里是明文 HTTP，
所以不加 Secure（D53 第 5 条）。
"""

import asyncio
import json
import logging
import math
import os
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.staticfiles import NotModifiedResponse

from aureus.common import SystemClock
from aureus.common.config import QzoneConfig
from aureus.core.crash_report import acknowledge_crash_summary, read_crash_summary
from aureus.heartbeat import EVENT_MESSAGE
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
from aureus.heartbeat.session_notes import normalize_session_scope
from aureus.memory.imported_messages import ImportedPlatformHistory
from aureus.people import (
    PeopleError,
)
from aureus.timeline import (
    ActorType,
    TimelineRecord,
    VisibilityScope,
)

from .api_contracts import (
    ChangePasswordRequest,
    IndexProgressResponse,
    LoginRequest,
    LoginResponse,
    OkResponse,
    SessionStatusResponse,
)
from .app_compat import create_app as create_app
from .app_context import WebAppContext
from .auth import (
    LoginLockedError,
    LoginRejectedError,
    PasswordPolicyError,
    is_loopback,
)
from .background_api import register_background_routes
from .chat_api import history_message_key, register_chat_routes
from .chat_socket import register_chat_socket
from .config_api import register_config_routes
from .console_assets import SHARED_ASSET_MEDIA_TYPES, register_console_assets
from .core_bridge import (
    CoreBusy,
    CoreNotRunning,
    CoreTimeout,
)
from .curation_report_api import register_curation_report_routes
from .expression_cluster_api import (
    register_expression_cluster_grants,
    register_expression_cluster_routes,
)
from .expression_quality_api import register_expression_quality_routes
from .expression_vector_api import register_expression_vector_routes
from .inbox_api import (
    InboxHistorySources,
    InboxLiveCallbacks,
    InboxMediaServices,
    register_inbox_routes,
)
from .inbox_operations import register_inbox_operations
from .inbox_retention_api import register_inbox_retention_routes
from .language_package_api import register_language_package_routes
from .learning_workbench_api import register_learning_workbench_routes
from .learning_workbench_service import LearningWorkbench
from .meme_wiki_api import register_meme_wiki_routes
from .memory_graph_api import (
    register_memory_graph_grant_routes,
    register_memory_graph_routes,
)
from .memory_inspection_api import register_memory_inspection_routes
from .memory_lifecycle_api import (
    register_memory_lifecycle_routes,
    register_profile_lifecycle_routes,
)
from .memory_transfer_api import register_memory_transfer_routes
from .monitor_api import register_monitor_routes
from .people_api import PeopleServices, ThreadSources, register_people_routes
from .plugin_ui import register_plugin_manifest_routes
from .profile_sources import ProfileSources
from .prompt_api import register_prompt_routes
from .recall_feedback_api import register_recall_feedback_routes
from .recall_tuning_api import register_recall_tuning_routes
from .request_timing import RequestTimingMiddleware
from .resource_api import ResourceOperations, ResourceStores, register_resource_routes
from .session_settings_api import register_session_settings_routes
from .settings_api import register_settings_routes
from .text_learning import register_text_learning_routes
from .theme_pack_api import register_theme_pack_routes
from .timeline_api import register_timeline_routes

logger = logging.getLogger(__name__)

STATIC_ROOT = Path(__file__).parent / "static"

SESSION_COOKIE = "aureus_session"
SECONDS_PER_DAY = 86400
# 可条件请求复用的共用资源；其余共用资源仍是 no-store。
REVALIDATED_SHARED_ASSETS = frozenset({"ark-pixel.woff2", "organ-tile.png"})


class OwnerConfirmation(BaseModel):
    """Confirm the reviewed account and transfer, even across multiple tabs."""

    challenge_id: str = Field(min_length=1, max_length=64)


class QQLinkRequest(BaseModel):
    """网页发起绑定时提供的 QQ 账号"""

    account_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")


def _remote_address(request: Request) -> str:
    """来源 IP；拿不到时是空串，is_loopback 会把它当作不是本机（朝安全方向倒）。"""
    return request.client.host if request.client else ""


def _local_terminal_request(request: Request) -> bool:
    host = request.url.hostname or ""
    return is_loopback(_remote_address(request)) and (host == "localhost" or is_loopback(host))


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


def _http_error(error: Exception) -> HTTPException:
    """把登录和密码的错误换成 HTTP 错误；消息都是中文，不回显密码。"""
    if isinstance(error, LoginLockedError):
        seconds = max(1, math.ceil(error.retry_after.total_seconds()))
        return HTTPException(429, detail=str(error), headers={"Retry-After": str(seconds)})
    if isinstance(error, LoginRejectedError):
        return HTTPException(401, detail=str(error))
    return HTTPException(422, detail=str(error))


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
    crash_summary_path = context.stores.crash_summary_path
    people_affinity = context.stores.people_affinity
    social_ledger = context.stores.social_ledger
    session_settings = context.stores.session_settings
    plugins_dir = context.stores.plugins_dir
    plugin_data_dir = context.stores.plugin_data_dir
    background_jobs = context.stores.background_jobs
    read_models = context.stores.read_models
    settings = context.services.settings_service
    config_files = context.services.config_service
    model_runtime = context.services.model_runtime
    prompt_identity = context.services.prompt_identity
    planner_tool_definitions = context.services.planner_tool_definitions
    open_terminal = context.services.open_terminal
    request_shutdown = context.services.request_shutdown
    request_restart = context.services.request_restart
    maintenance_paused = context.services.maintenance_paused
    set_maintenance_paused = context.services.set_maintenance_paused
    run_model_test = context.services.run_model_test
    qq_link = context.services.qq_link
    qq_status = context.services.qq_status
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
    app = FastAPI(title="AureusBot", docs_url=None, redoc_url=None, openapi_url=None)
    # 慢请求只记方法、路由模板、状态码和毫秒数，不含实际编号和查询串（D207）。
    app.add_middleware(RequestTimingMiddleware)
    app.add_exception_handler(CoreBusy, _core_busy)
    app.add_exception_handler(CoreNotRunning, _core_not_running)
    app.add_exception_handler(CoreTimeout, _core_timeout)
    max_age = config.session_days * SECONDS_PER_DAY
    instance = uuid4().hex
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

    # ---------- 登录、退出、改密码 ----------

    @app.post("/api/login", response_model=LoginResponse)
    async def login(body: LoginRequest, request: Request, response: Response) -> dict[str, bool]:
        try:
            result = await asyncio.to_thread(auth.login, body.password, _remote_address(request))
        except (LoginLockedError, LoginRejectedError) as error:
            raise _http_error(error) from None
        response.set_cookie(
            SESSION_COOKIE,
            result.token,
            max_age=max_age,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return {"must_change_password": result.must_change_password}

    @app.post("/api/logout", response_model=OkResponse)
    async def logout(
        token: Annotated[str, Depends(require_session)], response: Response
    ) -> dict[str, bool]:
        await asyncio.to_thread(sessions.revoke, token)
        if qq_link is not None:
            link_service = qq_link
            await bridge.run(lambda: link_service.revoke(token), name="qq_link.revoke")
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/qzone/status")
    async def read_qzone_status(
        response: Response, _token: Annotated[str, Depends(require_session)]
    ) -> dict[str, object]:
        response.headers["Cache-Control"] = "no-store"
        status = getattr(heartbeat, "qzone_status", None)
        state = await asyncio.to_thread(status) if status is not None else None
        if state is not None:
            return state
        active = config_files.runtime.qzone if config_files is not None else QzoneConfig()
        return {
            "available": False,
            "enabled": active.enabled,
            "connected": False,
            "post_enabled": active.post_enabled,
            "comment_enabled": active.comment_enabled,
            "browse_cooldown_seconds": active.browse_cooldown_seconds,
            "feeds": [],
            "actions": [],
        }

    @app.get("/api/qq/status")
    async def read_qq_status(
        response: Response, _token: Annotated[str, Depends(require_session)]
    ) -> dict[str, bool | str | None]:
        response.headers["Cache-Control"] = "no-store"
        return (
            await bridge.run(qq_status, name="qq.status")
            if qq_status is not None
            else {"available": False, "enabled": False, "connected": False, "last_error": None}
        )

    if request_shutdown is not None:

        @app.post("/api/shutdown", response_model=OkResponse)
        async def shutdown(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not _same_http_origin(request):
                raise HTTPException(403, detail="请在当前网页上确认退出。")
            await bridge.run(request_shutdown, name="core.request_shutdown")
            return {"ok": True}

    if qq_link is not None:
        links = qq_link

        async def require_link_session(
            request: Request, token: Annotated[str, Depends(require_ready)]
        ) -> str:
            if not _same_http_origin(request):
                raise HTTPException(403, detail="请在当前网页上操作 QQ 绑定。")
            return token

        @app.post("/api/qq-link")
        async def issue_link(
            body: QQLinkRequest,
            token: Annotated[str, Depends(require_link_session)],
            response: Response,
        ) -> dict[str, str | int]:
            try:
                preview = await bridge.run(
                    lambda: links.issue_preview(token, body.account_id), name="qq_link.issue"
                )
            except PeopleError as error:
                raise HTTPException(409, detail=str(error)) from None
            response.headers["Cache-Control"] = "no-store"
            return preview

        @app.post("/api/qq-link/confirm")
        async def confirm_link(
            token: Annotated[str, Depends(require_link_session)],
            body: OwnerConfirmation | None = None,
        ) -> dict[str, str]:
            try:
                if body is None:
                    raise PeopleError("请核对并确认授予此账号主人权限。")
                account_id = await bridge.call(
                    lambda: links.confirm(token, challenge_id=body.challenge_id),
                    name="qq_link.confirm",
                )
            except PeopleError as error:
                raise HTTPException(409, detail=str(error)) from None
            await bridge.call(
                lambda: timeline.async_append(
                    "account_linked",
                    "已通过网页会话和 QQ 私聊验证关联账号。",
                    ActorType.USER,
                    visibility=VisibilityScope.USER_ONLY,
                    metadata={"platform": "qq", "account_id": account_id},
                ),
                name="timeline.append",
            )
            publish_console("persona")
            publish_console("people")
            return {"account_id": account_id}

        @app.delete("/api/qq-link")
        async def revoke_link(
            token: Annotated[str, Depends(require_link_session)],
        ) -> dict[str, bool]:
            await bridge.run(lambda: links.revoke(token), name="qq_link.revoke")
            return {"ok": True}

    if request_restart is not None:

        @app.post("/api/restart")
        async def restart(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, str]:
            if not _same_http_origin(request):
                raise HTTPException(403, detail="请在当前网页上确认重启。")
            await bridge.run(request_restart, name="core.request_restart")
            return {"instance": instance}

    @app.get("/api/status", response_model=SessionStatusResponse, response_model_exclude_unset=True)
    async def status(
        request: Request, _token: Annotated[str, Depends(require_session)]
    ) -> dict[str, Any]:
        must_change_password = auth.password_is_default
        result: dict[str, Any] = {"must_change_password": must_change_password}
        if not must_change_password:
            result["incremental_updates"] = context.flags.incremental_updates_enabled
        if settings is not None and not auth.password_is_default:
            settings_service = settings
            result["bot_pronoun"] = await bridge.run(
                lambda: settings_service.heartbeat.identity.facts.pronoun,
                name="heartbeat.pronoun",
            )
        if qq_link is not None and not auth.password_is_default:
            result["qq_link"] = True
        if request_restart is not None and not auth.password_is_default:
            result["restart_instance"] = instance
        if open_terminal is not None and not auth.password_is_default:
            result["can_open_terminal"] = _local_terminal_request(request)
        if crash_summary_path is not None and not auth.password_is_default:
            summary = await asyncio.to_thread(read_crash_summary, crash_summary_path)
            if summary is not None:
                result["last_crash"] = summary.as_dict()
        return result

    if background_jobs is not None:
        register_background_routes(app, require_ready, background_jobs, read_models)

    if crash_summary_path is not None:

        @app.post("/api/crash/ack")
        async def acknowledge_crash(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not _same_http_origin(request):
                raise HTTPException(403, detail="请在当前网页上确认。")
            await asyncio.to_thread(acknowledge_crash_summary, crash_summary_path)
            return {"ok": True}

    if open_terminal is not None:

        @app.post("/api/terminal/open")
        async def show_terminal(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not _local_terminal_request(request) or not _same_http_origin(request):
                raise HTTPException(403, detail="请从本机网页打开 CLI 窗口。")
            try:
                await open_terminal()
            except OSError:
                logger.exception("启动 CLI 窗口失败")
                raise HTTPException(500, detail="无法打开 CLI 窗口，请查看日志。") from None
            return {"ok": True}

    @app.post("/api/password", response_model=OkResponse)
    async def change_password(
        body: ChangePasswordRequest,
        request: Request,
        response: Response,
        _token: Annotated[str, Depends(require_session)],
    ) -> dict[str, bool]:
        try:
            await asyncio.to_thread(
                auth.change_password,
                body.old_password,
                body.new_password,
                _remote_address(request),
            )
        except (LoginLockedError, LoginRejectedError, PasswordPolicyError) as error:
            raise _http_error(error) from None
        # 改密码会让所有设备的登录失效，包括这一台：清掉 cookie，让页面回到登录。
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    register_chat_routes(app, require_ready, timeline, channel, bridge, heartbeat)
    register_chat_socket(
        app,
        channel,
        sessions,
        live,
        bridge,
        allows_inbox_conversation,
        password_is_default=lambda: auth.password_is_default,
    )

    # ---------- 设置页接口 ----------

    if settings is not None:
        register_settings_routes(app, settings, require_ready, on_change=publish_console)

    def is_replying_to(conversation: ConversationKey) -> bool:
        assert heartbeat is not None
        return heartbeat.is_replying_to(conversation=conversation)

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
        ),
        is_active=sessions.is_active,
        live=InboxLiveCallbacks(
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
    register_memory_transfer_routes(
        app,
        require_ready,
        _same_http_origin,
        resource_memory,
        clock,
        require_preview_access=require_inspection_access,
        people=resource_people,
        on_change=publish_resource,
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

    def learning_targets() -> dict[str, dict[str, Any]]:
        language_config = learning_language_config
        recall = (
            resource_language is not None
            and language_config is not None
            and language_config.recall_enabled
        )
        targets = {
            json.dumps((platform, "local"), separators=(",", ":")): {
                "chat_name": name,
                "platform": platform,
                "is_group": False,
            }
            for platform, name in (("web", "网页私聊"), ("terminal", "本机终端"))
        }
        if inbox_store is not None and allows_inbox_conversation is not None:
            for conversation in inbox_store.list_conversations(visible_to_user=True):
                key = conversation.key
                if allows_inbox_conversation(key):
                    targets[key.language_scope_key()] = {
                        "chat_name": conversation.name,
                        "platform": key.platform,
                        "is_group": key.kind == "group",
                        "account_id": key.account_id,
                        "target_id": key.recipient_id,
                    }
        for scope, target in targets.items():
            if session_settings is not None:
                target["settings_scope"] = normalize_session_scope(scope)
                target["learning_enabled"] = session_settings.learning_enabled(scope)
            target["enable_learning"] = (
                resource_language is not None
                and resource_language.learning_source_allowed(scope)
                and (session_settings is None or target["learning_enabled"])
            )
            target["use_expression"] = recall
        return targets

    def learning_scopes() -> dict[str, str]:
        return {key: target["chat_name"] for key, target in learning_targets().items()}

    def jargon_scopes(scope_keys: set[str]) -> dict[str, str]:
        local_names = {'["web","local"]': "网页私聊", '["terminal","local"]': "本机终端"}
        names = {key: name for key, name in local_names.items() if key in scope_keys}
        if inbox_store is None or allows_inbox_conversation is None:
            return names
        keys = []
        for scope in scope_keys - local_names.keys():
            try:
                key = ConversationKey.from_scope_key(scope)
            except ValueError:
                continue
            if all(isinstance(item, str) for item in key.parameters()) and (
                key.language_scope_key() == scope and allows_inbox_conversation(key)
            ):
                keys.append(key)
        return names | inbox_store.visible_conversation_names(keys) if keys else names

    async def emoji_coverage() -> dict[str, object] | None:
        service = embedding_progress
        assert service is not None
        return await bridge.call(lambda: service.emoji_coverage(), name="embedding.emoji_coverage")

    async def expression_scopes() -> frozenset[str]:
        service = embedding_progress
        assert service is not None
        return await bridge.call(lambda: service.expression_scopes(), name="embedding.scopes")

    workbench = LearningWorkbench(
        resource_language,
        resource_emojis,
        clock or SystemClock(),
        learning_scopes,
        learning_targets,
        emoji_coverage if embedding_progress is not None else None,
        jargon_scopes=jargon_scopes,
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

        @app.post("/api/power/{action}")
        async def power(
            action: str, request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not _same_http_origin(request):
                raise HTTPException(403, detail="请在当前网页上暂停或恢复运行。")
            if action not in ("start", "stop"):
                raise HTTPException(404, detail="未知的维护操作。")
            await bridge.run(
                lambda: set_maintenance_paused(action == "stop"),
                name="heartbeat.set_maintenance_paused",
            )
            paused = await bridge.run(maintenance_paused, name="heartbeat.maintenance_paused")
            publish_console("power")
            return {"maintenance_paused": paused}

    if heartbeat is not None and clock is not None:
        register_timeline_routes(
            app,
            timeline=timeline,
            heartbeat=heartbeat,
            clock=clock,
            visibility=channel.user_visibility,
            require_ready=require_ready,
            restart_required=lambda: config_files.restart_required if config_files else False,
            maintenance_paused=maintenance_paused,
            recall_feedback_enabled=recall_feedback_enabled,
            allows_conversation=allows_inbox_conversation,
            bridge=bridge,
            overview_snapshot_cache_enabled=overview_snapshot_cache_enabled,
        )
        register_recall_feedback_routes(
            app,
            timeline,
            require_ready,
            _same_http_origin,
            enabled=recall_feedback_enabled,
            memory=resource_memory,
        )

    if config_files is not None:

        @app.post("/api/open-config-folder")
        async def open_config_folder(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            """打开固定的配置文件夹。只接受本机网页的请求，不接收路径参数，也不回显路径。"""
            if not _local_terminal_request(request) or not _same_http_origin(request):
                raise HTTPException(403, detail="请从本机网页打开配置文件夹。")
            try:
                await asyncio.to_thread(os.startfile, config_files.paths.config_dir)
            except OSError as error:
                logger.warning("打开配置文件夹失败（%s）", type(error).__name__)
                raise HTTPException(500, detail="无法打开配置文件夹，请查看日志。") from None
            return {"ok": True}

        register_config_routes(
            app,
            config_files,
            auth,
            require_ready,
            model_runtime,
            run_model_test,
            planner_tool_definitions=planner_tool_definitions,
            require_active=require_inspection_access,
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

    @app.api_route("/legacy", methods=["GET", "HEAD"], include_in_schema=False)
    async def legacy_redirect() -> RedirectResponse:
        """旧书签跳到新壳；不继续提供旧壳 HTML。"""
        return RedirectResponse("/", status_code=307, headers={"Cache-Control": "no-store"})

    shared_files = StaticFiles(directory=STATIC_ROOT, check_dir=False)

    @app.api_route("/assets/{asset}", methods=["GET", "HEAD"], include_in_schema=False)
    async def shared_asset(asset: str, request: Request) -> Response:
        media_type = SHARED_ASSET_MEDIA_TYPES.get(asset)
        path = STATIC_ROOT / asset
        if media_type is None or not path.is_file():
            raise HTTPException(404)
        # 字体和纹理很少变，用条件请求复用；其余共用资源保持不缓存。
        revalidated = asset in REVALIDATED_SHARED_ASSETS
        cache_control = "private, no-cache" if revalidated else "no-store"
        stat_result = await asyncio.to_thread(path.stat) if revalidated else None
        response = FileResponse(
            path,
            media_type=media_type,
            stat_result=stat_result,
            headers={"Cache-Control": cache_control},
        )
        if revalidated and shared_files.is_not_modified(response.headers, request.headers):
            return NotModifiedResponse(response.headers)
        return response

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    async def favicon() -> FileResponse:
        path = STATIC_ROOT / "aureus.ico"
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/x-icon")

    return app
