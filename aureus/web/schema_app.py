"""离线复用网页路由的注册代码，供接口契约导出（D317）。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Never, cast

from fastapi import FastAPI

from aureus.background import JobQueue
from aureus.channels import WebChannel
from aureus.channels.web import HeartbeatHandle
from aureus.common import AureusPaths, SystemClock, WebConfig
from aureus.core.crash_report import crash_summary_path
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat.live import LiveEventHub
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.organs import PromptStore
from aureus.people import AccountLink
from aureus.timeline import TimelineDatabase

from .app_context import WebAppContext, WebCoreDeps, WebFeatureFlags, WebServiceDeps, WebStoreDeps
from .auth import LoginLimiter, PasswordStore, WebAuth
from .config_files import ConfigService
from .core_bridge import SameLoopBridge
from .heartbeat_view import HeartbeatView
from .server import create_app_from_context
from .session import SessionStore
from .settings import SettingsService


def _unavailable(*_args: object) -> Never:
    raise RuntimeError("接口契约应用仅用于导出，不能处理请求。")


def build_schema_app() -> FastAPI:
    """注册 API 的路由集合。所有连接和运行服务保持关闭。"""
    with TemporaryDirectory(prefix="aureus-openapi-") as temporary:
        paths = AureusPaths(Path(temporary))
        clock = SystemClock()
        config = WebConfig()
        sessions = SessionStore(paths.database_file, clock, config.session_days)
        auth = WebAuth(
            PasswordStore(paths.web_password_file), sessions, LoginLimiter(config, clock)
        )
        # 这些依赖只控制可选路由是否注册。真实实现需要打开存储或启动运行环境。
        unavailable = object()
        models = cast(
            ModelRuntime,
            SimpleNamespace(
                prompts=PromptStore(paths.config_dir / "prompts.toml", ()), key_resolver=None
            ),
        )
        return create_app_from_context(
            WebAppContext(
                core=WebCoreDeps(
                    config=config,
                    auth=auth,
                    clock=clock,
                    bridge=SameLoopBridge(),
                    live_hub=LiveEventHub(),
                    channel=WebChannel(cast(HeartbeatHandle, unavailable)),
                    heartbeat=cast(HeartbeatView, unavailable),
                ),
                stores=WebStoreDeps(
                    timeline_db=TimelineDatabase(paths.database_file, clock),
                    session_store=sessions,
                    resource_database=paths.database_file,
                    crash_summary_path=crash_summary_path(paths.log_dir),
                    plugins_dir=paths.plugins_dir,
                    plugin_data_dir=paths.plugin_data_dir,
                    background_jobs=JobQueue(paths.database_file, clock),
                    session_settings=cast(SessionSettingsStore, unavailable),
                ),
                services=WebServiceDeps(
                    config_service=ConfigService(paths),
                    model_runtime=models,
                    prompt_identity=_unavailable,
                    settings_service=cast(SettingsService, unavailable),
                    request_shutdown=_unavailable,
                    request_restart=_unavailable,
                    open_terminal=_unavailable,
                    maintenance_paused=_unavailable,
                    set_maintenance_paused=_unavailable,
                    qq_link=cast(AccountLink, unavailable),
                ),
                flags=WebFeatureFlags(serve_static=False, recall_feedback_enabled=True),
            ),
        )
