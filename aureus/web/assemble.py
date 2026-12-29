"""把网页服务组装起来：登录状态、密码、设置页、网页通道、服务器（路线图 1.10，D63 第 8 条）。

网页服务和心跳在同一个进程、但各自一个线程和事件循环（D203）。这里只负责接线：
用 CoreBridge 把网页对核心对象的访问投回核心循环，其余对象按线程安全白名单直接使用。
由 aureus chat 在核心组装好之后调用；核心和别的子系统都不 import 本包（import-linter 检查）。
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from contextlib import ExitStack, contextmanager
from threading import Thread

from aureus.channels import WEB_CHANNEL_NAME, QQAvatars, WebChannel
from aureus.common import Clock
from aureus.core.crash_report import crash_summary_path
from aureus.core.runtime import Core
from aureus.identity import IdentityEditor
from aureus.organs import OrganCallError, OrganRequest, OrganResponse

from .app_context import WebAppContext, WebCoreDeps, WebFeatureFlags, WebServiceDeps, WebStoreDeps
from .auth import LoginLimiter, PasswordStore, WebAuth
from .config_files import ConfigService
from .core_bridge import Bridge, CoreBridge
from .expression_cluster_grants import ExpressionClusterDisplay
from .runner import WebServer, check_can_start
from .server import create_app_from_context
from .session import SessionStore
from .settings import SettingsService


@contextmanager
def _running_workbench_ids(core: Core) -> Iterator[None]:
    """后台分批补编号；退出时先等整理释放数据库（D208 第三条）。"""
    backfill = core.workbench_id_backfill
    if backfill is None:
        yield
        return
    worker = Thread(target=backfill.run, name="aureus-workbench-ids")
    worker.start()
    try:
        yield
    finally:
        worker.join()


@contextmanager
def open_web(
    core: Core,
    clock: Clock,
    *,
    open_terminal: Callable[[], Awaitable[None]] | None = None,
    request_restart: Callable[[], None] | None = None,
    request_shutdown: Callable[[], None] | None = None,
    bridge: Bridge | None = None,
    listen_host: str | None = None,
    listen_port: int | None = None,
    publish_address: bool = True,
    serve_static: bool = True,
    force_enabled: bool = False,
) -> Iterator[WebServer | None]:
    """组装网页服务；退出 with 块时关闭它用到的数据库连接。

    网页通道关着（[web] enabled = false）时仍启动编号整理，但返回 None。
    网页通道接到心跳上的名字是 web；没有开始监听，调用方用 server.start() 启动专用线程。

    Args:
        core: 组装好的核心，心跳还没有开始跳也可以。
        clock: 时钟，要和核心用的是同一个。
        open_terminal: 启动器提供的本机终端打开操作。
        request_restart: 启动入口提供的正常重启请求。
        request_shutdown: 启动入口提供的正常退出请求；不给就直接请心跳停下。
        bridge: Worker 与控制接口共享核心桥；普通启动时由这里创建，测试可注入同循环实现。
        listen_host: 强制绑定的地址；worker 用它固定回环，普通网页服务不传。
        listen_port: 强制绑定的端口；worker 用监管器分配的随机端口。
        publish_address: 是否在 Windows 共享内存里发布公开网页地址；worker 不发布。
        serve_static: 是否由这个应用提供 HTML/静态资源；worker 只提供 API/WS。
        force_enabled: 即使 ``[web] enabled = false`` 也组装内部 API；worker 使用。

    Yields:
        网页服务，或者 None。

    Raises:
        ConfigError: 局域网开放而密码还是默认的 admin（D63 第 6 条）。
    """
    config = core.settings.runtime.web
    if not config.enabled and not force_enabled:
        with _running_workbench_ids(core):
            yield None
        return
    try:
        core_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        # Windows 启动器在 asyncio.run 之前组装；核心循环开始后由 WebServer 登记（D203）。
        core_loop = None
    if bridge is None:
        bridge = CoreBridge(core_loop)
    passwords = PasswordStore(core.paths.web_password_file)
    # 先检查再打开任何东西：不能启动时不留下半个状态。
    check_can_start(config, password_is_default=passwords.is_default())
    with ExitStack() as cleanup:
        cleanup.enter_context(_running_workbench_ids(core))
        sessions = SessionStore(
            core.paths.database_file, clock, config.session_days, write_queue=core.write_queue
        )
        sessions.open()
        cleanup.callback(sessions.close)

        async def suggest_emoji_replacement(request: OrganRequest) -> OrganResponse:
            if core.models is None or "emoji" not in core.models.available_organs:
                raise OrganCallError("emoji", ["表情器官尚未配置。"])
            return await core.gateway.call(request)

        async def learning_call(request: OrganRequest) -> OrganResponse:
            if core.models is None or request.organ_id not in core.models.available_organs:
                raise OrganCallError(request.organ_id, ["学习器官尚未配置。"])
            return await core.gateway.call(request)

        auth = WebAuth(passwords, sessions, LoginLimiter(config, clock))
        channel = WebChannel(core.heartbeat)
        core.heartbeat.attach_channel(WEB_CHANNEL_NAME, channel.show)
        settings = SettingsService(
            editor=IdentityEditor(
                core.paths.identity_file, core.identity_history, people=core.people
            ),
            history=core.identity_history,
            heartbeat=core.heartbeat,
            auth=auth,
            bridge=bridge,
        )
        flags = WebFeatureFlags.from_config(
            config,
            recall_feedback_enabled=core.settings.runtime.memory.recall_feedback_enabled,
            serve_static=serve_static,
        )
        app = create_app_from_context(
            WebAppContext(
                core=WebCoreDeps(
                    config=config,
                    auth=auth,
                    clock=clock,
                    bridge=bridge,
                    live_hub=core.heartbeat.live_events,
                    channel=channel,
                    heartbeat=core.heartbeat,
                ),
                stores=WebStoreDeps(
                    timeline_db=core.timeline,
                    session_store=sessions,
                    inbox_store=core.inbox_store,
                    resource_language=core.language,
                    resource_memory=core.memory,
                    resource_images=core.inbox_images,
                    people_directory=core.people,
                    resource_emojis=core.emoji_store,
                    resource_database=core.paths.database_file,
                    resource_memory_dir=core.paths.memory_dir,
                    ledger=core.ledger,
                    log_dir=core.paths.log_dir,
                    crash_summary_path=crash_summary_path(core.paths.log_dir),
                    people_affinity=core.affinity,
                    social_ledger=core.heartbeat.social_ledger,
                    session_settings=core.heartbeat.session_settings,
                    memos=core.memos,
                    plugins_dir=core.paths.plugins_dir,
                    plugin_data_dir=core.paths.plugin_data_dir,
                    background_jobs=core.background.jobs if core.background is not None else None,
                    read_models=core.read_models,
                ),
                services=WebServiceDeps(
                    settings_service=settings,
                    config_service=ConfigService(core.paths, core.settings.runtime),
                    model_runtime=core.models,
                    prompt_identity=lambda: core.heartbeat.identity,
                    planner_tool_definitions=core.heartbeat.planner_tool_definitions,
                    open_terminal=open_terminal,
                    request_shutdown=request_shutdown or core.heartbeat.request_stop,
                    request_restart=request_restart,
                    maintenance_paused=lambda: core.heartbeat.maintenance_paused,
                    set_maintenance_paused=core.heartbeat.set_maintenance_paused,
                    run_model_test=core.gateway.test_model,
                    qq_link=core.qq_link,
                    snowluma=core.snowluma,
                    qq_status=core.qq.status if core.qq is not None else None,
                    inbox_retention=core.heartbeat.history_retention,
                    image_history=core.heartbeat.image_history,
                    allows_inbox_conversation=core.qq.allows_inbox_conversation
                    if core.qq is not None
                    else None,
                    inbox_archive_account_id=core.settings.runtime.qq.account_id
                    if core.qq is not None
                    else None,
                    read_inbox_attachment=core.qq.read_inbox_attachment
                    if core.qq is not None
                    else None,
                    qq_desktop=core.qq.desktop if core.qq is not None else None,
                    qq_avatars=QQAvatars(
                        core.qq.desktop,
                        clock,
                        core.paths.data_dir / "avatar" / "remote",
                        cache_hours=core.settings.runtime.qq.avatar_cache_hours,
                        negative_seconds=core.settings.runtime.qq.avatar_negative_seconds,
                        retention_days=core.settings.runtime.qq.media_retention_days,
                    )
                    if core.qq is not None and flags.qq_avatars_enabled
                    else None,
                    allows_qq_delivery=core.heartbeat.allows_emoji_delivery,
                    learning_language_config=core.settings.runtime.language,
                    suggest_emoji_replacement=suggest_emoji_replacement
                    if core.settings.runtime.heartbeat.qq_emoji_replacement_suggestion_enabled
                    else None,
                    memory_graph_display=core.memory.graph_display
                    if core.memory is not None
                    else None,
                    expression_cluster_display=ExpressionClusterDisplay(
                        core.paths.database_file, core.language
                    )
                    if core.language is not None
                    and core.embedding_progress is not None
                    and (core.embedding_progress.expression_index is not None)
                    else None,
                    embedding_progress=core.embedding_progress,
                    expression_recall=core.heartbeat.expression_recall,
                    learning_call=learning_call,
                    people_attention=core.heartbeat.people_attention,
                    workbench_id_backfill=core.workbench_id_backfill,
                    plugin_backends=core.plugin_backends,
                ),
                flags=flags,
            )
        )
        core_bridge = bridge if isinstance(bridge, CoreBridge) else None
        yield WebServer(
            app,
            config,
            home=core.paths.home,
            bridge=core_bridge,
            core_loop=core_loop,
            on_stop=(core.emoji_store.thumbnails.close if core.emoji_store is not None else None),
            bind_host=listen_host,
            bind_port=listen_port,
            publish_address=publish_address,
        )
