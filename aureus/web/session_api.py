"""Register session, account-linking and local control endpoints in application order."""

import asyncio
import logging
import math
import os
from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aureus.common.config import QzoneConfig
from aureus.core.crash_report import acknowledge_crash_summary, read_crash_summary
from aureus.core.snowluma import SnowLumaError, SnowLumaStatus
from aureus.people import AccountLink, PeopleError
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope

from .api_contracts import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    OkResponse,
    SessionStatusResponse,
)
from .app_context import WebAppContext
from .auth import LoginLockedError, LoginRejectedError, PasswordPolicyError, is_loopback
from .background_api import register_background_routes
from .config_files import ConfigService
from .core_bridge import Bridge
from .session_contracts import (
    PowerResponse,
    QQLinkConfirmation,
    QQLinkPreview,
    QQStatus,
    QQUnavailable,
    QzoneStatus,
    QzoneUnavailable,
    RestartResponse,
)

logger = logging.getLogger(__name__)

SESSION_COOKIE = "aureus_session"
SECONDS_PER_DAY = 86400


class OwnerConfirmation(BaseModel):
    """Confirm the reviewed account and transfer, even across multiple tabs."""

    challenge_id: str = Field(min_length=1, max_length=64)


class QQLinkRequest(BaseModel):
    """网页发起绑定时提供的 QQ 账号"""

    account_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")


class SnowLumaSwitch(BaseModel):
    """Only the host may choose an executable, arguments and console URL."""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


def _remote_address(request: Request) -> str:
    """Treat a missing client address as non-local."""
    return request.client.host if request.client else ""


def _local_terminal_request(request: Request) -> bool:
    host = request.url.hostname or ""
    return is_loopback(_remote_address(request)) and (host == "localhost" or is_loopback(host))


def _http_error(error: Exception) -> HTTPException:
    """Map credential errors without echoing passwords."""
    if isinstance(error, LoginLockedError):
        seconds = max(1, math.ceil(error.retry_after.total_seconds()))
        return HTTPException(429, detail=str(error), headers={"Retry-After": str(seconds)})
    if isinstance(error, LoginRejectedError):
        return HTTPException(401, detail=str(error))
    return HTTPException(422, detail=str(error))


def _register_qq_link_routes(
    app: FastAPI,
    links: AccountLink,
    timeline: TimelineDatabase,
    bridge: Bridge,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    publish_console: Callable[[str], None],
) -> None:
    async def require_link_session(
        request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> str:
        if not same_origin(request):
            raise HTTPException(403, detail="请在当前网页上操作 QQ 绑定。")
        return token

    @app.post("/api/qq-link", response_model=QQLinkPreview)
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

    @app.post("/api/qq-link/confirm", response_model=QQLinkConfirmation)
    async def confirm_link(
        token: Annotated[str, Depends(require_link_session)],
        body: OwnerConfirmation | None = None,
    ) -> dict[str, str]:
        try:
            if body is None:
                raise PeopleError("请核对并确认授予此账号维护员权限。")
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

    @app.delete("/api/qq-link", response_model=OkResponse)
    async def revoke_link(
        token: Annotated[str, Depends(require_link_session)],
    ) -> dict[str, bool]:
        await bridge.run(lambda: links.revoke(token), name="qq_link.revoke")
        return {"ok": True}


def register_session_routes(
    app: FastAPI,
    context: WebAppContext,
    require_session: Callable[..., Awaitable[str]],
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    publish_console: Callable[[str], None],
) -> None:
    """Keep the instance identifier shared by status and restart for this application."""
    auth = context.core.auth
    bridge = context.core.bridge
    heartbeat = context.core.heartbeat
    sessions = context.stores.session_store
    crash_summary_path = context.stores.crash_summary_path
    background_jobs = context.stores.background_jobs
    read_models = context.stores.read_models
    config_files = context.services.config_service
    settings = context.services.settings_service
    request_shutdown = context.services.request_shutdown
    request_restart = context.services.request_restart
    open_terminal = context.services.open_terminal
    qq_link = context.services.qq_link
    qq_status = context.services.qq_status
    snowluma = context.services.snowluma
    max_age = context.core.config.session_days * SECONDS_PER_DAY
    instance = uuid4().hex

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

    @app.get("/api/qzone/status", response_model=QzoneStatus | QzoneUnavailable)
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

    @app.get("/api/qq/status", response_model=QQStatus | QQUnavailable)
    async def read_qq_status(
        response: Response, _token: Annotated[str, Depends(require_session)]
    ) -> dict[str, bool | str | None]:
        response.headers["Cache-Control"] = "no-store"
        return (
            await bridge.run(qq_status, name="qq.status")
            if qq_status is not None
            else {"available": False, "enabled": False, "connected": False, "last_error": None}
        )

    @app.get("/api/snowluma")
    async def read_snowluma(
        request: Request, response: Response, _token: Annotated[str, Depends(require_ready)]
    ) -> SnowLumaStatus:
        response.headers["Cache-Control"] = "no-store"
        if snowluma is None:
            raise HTTPException(503, detail="当前实例未提供 SnowLuma 管理。")
        return await asyncio.to_thread(snowluma.status, local=_local_terminal_request(request))

    @app.put("/api/snowluma")
    async def switch_snowluma(
        body: SnowLumaSwitch, request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> SnowLumaStatus:
        if not _local_terminal_request(request) or not same_origin(request):
            raise HTTPException(403, detail="请在本机控制台切换 SnowLuma。")
        if snowluma is None:
            raise HTTPException(503, detail="当前实例未提供 SnowLuma 管理。")
        try:
            return await asyncio.to_thread(snowluma.set_enabled, body.enabled)
        except SnowLumaError as error:
            raise HTTPException(409, detail=str(error)) from None

    if request_shutdown is not None:

        @app.post("/api/shutdown", response_model=OkResponse)
        async def shutdown(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not same_origin(request):
                raise HTTPException(403, detail="请在当前网页上确认退出。")
            await bridge.run(request_shutdown, name="core.request_shutdown")
            return {"ok": True}

    if qq_link is not None:
        _register_qq_link_routes(
            app,
            qq_link,
            context.stores.timeline_db,
            bridge,
            require_ready,
            same_origin,
            publish_console,
        )

    if request_restart is not None:

        @app.post("/api/restart", response_model=RestartResponse)
        async def restart(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, str]:
            if not same_origin(request):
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

        @app.post("/api/crash/ack", response_model=OkResponse)
        async def acknowledge_crash(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not same_origin(request):
                raise HTTPException(403, detail="请在当前网页上确认。")
            await asyncio.to_thread(acknowledge_crash_summary, crash_summary_path)
            return {"ok": True}

    if open_terminal is not None:

        @app.post("/api/terminal/open", response_model=OkResponse)
        async def show_terminal(
            request: Request, _token: Annotated[str, Depends(require_ready)]
        ) -> dict[str, bool]:
            if not _local_terminal_request(request) or not same_origin(request):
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
        # A password change invalidates every session, including this one.
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}


def register_power_route(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    bridge: Bridge,
    maintenance_paused: Callable[[], bool],
    set_maintenance_paused: Callable[[bool], None],
    publish_console: Callable[[str], None],
) -> None:
    """Pause or resume the core and publish the resulting state."""

    @app.post("/api/power/{action}", response_model=PowerResponse)
    async def power(
        action: str, request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        if not same_origin(request):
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


def register_config_folder_route(
    app: FastAPI,
    config_files: ConfigService,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
) -> None:
    """Open the configured folder only for a local same-origin request."""

    @app.post("/api/open-plugins-folder", response_model=OkResponse)
    async def open_plugins_folder(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        """仅允许本机同源页面打开固定的用户插件目录。"""
        if not _local_terminal_request(request) or not same_origin(request):
            raise HTTPException(403, detail="请从本机网页打开插件目录。")

        def open_directory() -> None:
            directory = config_files.paths.plugins_dir
            directory.mkdir(exist_ok=True)
            if directory.is_symlink() or directory.is_junction():
                raise OSError("插件目录不能是链接。")
            os.startfile(directory)

        try:
            await asyncio.to_thread(open_directory)
        except OSError as error:
            logger.warning("打开插件目录失败（%s）", type(error).__name__)
            raise HTTPException(500, detail="无法打开插件目录，请查看日志。") from None
        return {"ok": True}

    @app.post("/api/open-config-folder", response_model=OkResponse)
    async def open_config_folder(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        """打开固定的配置文件夹。只接受本机网页的请求，不接收路径参数，也不回显路径。"""
        if not _local_terminal_request(request) or not same_origin(request):
            raise HTTPException(403, detail="请从本机网页打开配置文件夹。")
        try:
            await asyncio.to_thread(os.startfile, config_files.paths.config_dir)
        except OSError as error:
            logger.warning("打开配置文件夹失败（%s）", type(error).__name__)
            raise HTTPException(500, detail="无法打开配置文件夹，请查看日志。") from None
        return {"ok": True}
