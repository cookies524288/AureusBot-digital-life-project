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
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.staticfiles import NotModifiedResponse

from aureus.background import JobQueue, ReadModelRegistry
from aureus.channels import WEB_CHANNEL_NAME, QQAvatars, QQDesktop, WebChannel
from aureus.common import Clock, LanguageConfig, SystemClock, WebConfig
from aureus.common.config import QzoneConfig
from aureus.core.crash_report import acknowledge_crash_summary, read_crash_summary
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat import EVENT_MESSAGE, InboundQueueFullError, OutgoingMessage
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import AttachmentReader
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.live import (
    TOPIC_CHAT,
    TOPIC_CONSOLE,
    TOPIC_INBOX,
    TOPIC_PING,
    TOPIC_RESOURCES,
    TOPIC_RESYNC,
    TOPIC_ROUND,
    TOPIC_TIMELINE,
    LiveEvent,
    LiveEventHub,
)
from aureus.heartbeat.memory_summary_source import VISIBLE_SUMMARY_SCOPES, WEB_PRIVATE_SCOPE
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.identity import Identity
from aureus.memory import (
    EmojiStore,
    ExpressionClusterStore,
    LanguageStore,
    MemoryGraphDisplay,
    MemoryIndex,
)
from aureus.memory.imported_messages import ImportedPlatformHistory
from aureus.memory.meme_wiki import MemeWiki
from aureus.memory.workbench_id_backfill import WorkbenchIdBackfill
from aureus.organs import OrganRequest, OrganResponse, ToolDefinition
from aureus.people import (
    LINK_COMMAND,
    LINK_LIFETIME,
    AccountLink,
    AffinityBook,
    PeopleDirectory,
    PeopleError,
)
from aureus.people.social_ledger import SocialLedger
from aureus.plugins import PluginBackendHost
from aureus.plugins.marketplace import PluginMarketplace
from aureus.safety import Ledger
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

from .app_context import WebAppContext, WebCoreDeps, WebFeatureFlags, WebServiceDeps, WebStoreDeps
from .auth import (
    MAX_PASSWORD_LENGTH,
    LoginLockedError,
    LoginRejectedError,
    PasswordPolicyError,
    WebAuth,
    is_loopback,
)
from .background_api import register_background_routes
from .config_api import register_config_routes
from .config_files import ConfigService
from .console_assets import SHARED_ASSET_MEDIA_TYPES, register_console_assets
from .core_bridge import (
    Bridge,
    BridgeError,
    CoreBusy,
    CoreNotRunning,
    CoreTimeout,
    SameLoopBridge,
)
from .curation_report_api import register_curation_report_routes
from .expression_cluster_api import (
    ExpressionClusterGrants,
    register_expression_cluster_grants,
    register_expression_cluster_routes,
)
from .expression_cluster_grants import ExpressionClusterDisplay
from .expression_quality_api import register_expression_quality_routes
from .expression_vector_api import register_expression_vector_routes
from .inbox_api import register_inbox_routes
from .inbox_operations import register_inbox_operations
from .inbox_retention_api import register_inbox_retention_routes
from .language_package_api import register_language_package_routes
from .learning_assets import register_learning_assets
from .learning_workbench_api import register_learning_workbench_routes
from .learning_workbench_service import LearningWorkbench
from .meme_wiki_api import register_meme_wiki_routes
from .memory_graph_api import (
    GraphGrants,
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
from .people_api import register_people_routes
from .plugin_ui import register_plugin_manifest_routes
from .prompt_api import register_prompt_routes
from .recall_feedback_api import register_recall_feedback_routes
from .recall_tuning_api import register_recall_tuning_routes
from .request_timing import RequestTimingMiddleware
from .resource_api import register_resource_routes
from .session import SessionStore
from .session_settings_api import register_session_settings_routes
from .settings import SettingsService
from .settings_api import register_settings_routes
from .text_learning import register_text_learning_routes
from .theme_pack_api import register_theme_pack_routes
from .timeline_api import HeartbeatView, register_timeline_routes

logger = logging.getLogger(__name__)

SESSION_COOKIE = "aureus_session"
SECONDS_PER_DAY = 86400
DEFAULT_HISTORY_LIMIT = 50
MAX_HISTORY_LIMIT = 200
MAX_CHAT_RECOVERY_LIMIT = MAX_HISTORY_LIMIT + 1
# 可条件请求复用的共用资源；其余共用资源仍是 no-store。
REVALIDATED_SHARED_ASSETS = frozenset({"ark-pixel.woff2", "organ-tile.png"})
MAX_CHAT_REQUEST_ID = 2**53 - 1
# WebSocket 的关闭码 1008：违反策略（没登录、来源不对、登录已失效）。
WS_POLICY_VIOLATION = 1008
# 每个连着的网页最多攒多少条待推送的消息；网页收得太慢就丢掉新消息并记日志，不拖住心跳。
OUTBOX_LIMIT = 256
# 实时事件最多占用待推送队列的尾部这么多格，前面的留给聊天消息；网页收得太慢时先丢事件。
LIVE_OUTBOX_RESERVE = 64
# 连着期间，隔多久核对一次登录是否还有效（退出所有设备、改密码后要把已连上的踢掉）。
SESSION_RECHECK_SECONDS = 30.0
# 向订阅了实时事件的网页发存活信号的间隔；网页 90 秒收不到任何数据就自己重建连接（D202）。
WS_PING_INTERVAL_SECONDS = 30.0


class _LiveOutbox:
    """一个网页连接的实时事件出站入口：丢事件时改发一次 resync（D202）。

    队列前面留给聊天消息，实时事件只用尾部预留区。网页收得太慢时不再塞事件，
    而是在队列里放一条 resync，让网页按重连补拉一次，不再静默丢失。投递只用
    put_nowait，不在回调里阻塞；3.116 把网页服务挪到独立线程时，换成跨线程投递即可
    （D203）。
    """

    def __init__(
        self, outbox: "asyncio.Queue[OutgoingMessage | LiveEvent]", limit: int, reserve: int
    ) -> None:
        self._outbox = outbox
        self._limit = limit
        self._reserve = reserve
        self._resync_queued = False
        self._resync_lost = False

    def enqueue(self, event: LiveEvent) -> None:
        """把一条实时事件排进队列；放不下时改为请求一次 resync。"""
        if event.topic == TOPIC_RESYNC:
            self._request_resync()
            return
        if self._outbox.qsize() >= self._limit - self._reserve:
            logger.debug("网页收得太慢，丢掉一条实时事件")
            self._request_resync()
            return
        try:
            self._outbox.put_nowait(event)
        except asyncio.QueueFull:
            logger.debug("网页收得太慢，丢掉一条实时事件")
            self._request_resync()

    def _request_resync(self) -> None:
        # 同一连接上最多待发一条 resync（D202）。
        if self._resync_queued or self._resync_lost:
            return
        try:
            self._outbox.put_nowait(LiveEvent(TOPIC_RESYNC))
            self._resync_queued = True
        except asyncio.QueueFull:
            # 队列连一条控制事件都放不下：等发送循环取走一项后直接补发。
            self._resync_lost = True

    def take_lost_resync(self) -> bool:
        """取出没能排队、需要发送循环直接补发的 resync。"""
        lost = self._resync_lost
        self._resync_lost = False
        return lost

    def resync_sent(self) -> None:
        """排队的那条 resync 已经离开队列（发出或被暂停丢弃），允许再请求一条。"""
        self._resync_queued = False


class _CrossThreadDelivery:
    """把核心线程的推送投到网页循环；网页循环已关闭时取消订阅（D203）。

    订阅回调只做一次 `call_soon_threadsafe`，不碰网页循环里的队列；真正的入队
    发生在网页线程，因此队列不必加锁。核心线程与网页线程的订阅登记由
    WebChannel/LiveEventHub 自己的锁保护。
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        sink: Callable[[Any], None],
        *,
        name: str,
    ) -> None:
        self._loop = loop
        self._sink = sink
        self._name = name
        self._unsubscribe: Callable[[], None] | None = None

    def set_unsubscribe(self, unsubscribe: Callable[[], None]) -> None:
        self._unsubscribe = unsubscribe

    def __call__(self, item: Any) -> None:
        try:
            self._loop.call_soon_threadsafe(self._sink, item)
        except RuntimeError:
            # 网页循环已经关闭：取消订阅，避免核心一直往死循环投递。
            logger.debug("%s 推送时网页循环已关闭，取消订阅", self._name)
            unsubscribe, self._unsubscribe = self._unsubscribe, None
            if unsubscribe is not None:
                unsubscribe()


class _ChatOutbox:
    """网页聊天消息的入队；放不下时在工作线程之外回报投递失败。"""

    def __init__(
        self,
        outbox: "asyncio.Queue[OutgoingMessage | LiveEvent]",
        bridge: Bridge,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self._outbox = outbox
        self._bridge = bridge
        self._loop = loop
        self._background: set[asyncio.Task[None]] = set()

    def enqueue(self, message: OutgoingMessage) -> None:
        try:
            self._outbox.put_nowait(message)
        except asyncio.QueueFull:
            logger.debug("网页收得太慢，丢掉一条聊天消息")
            failure = message.report_delivery_failure
            if failure is None:
                return
            task = self._loop.create_task(self._report_failure(failure))
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    async def _report_failure(self, failure: Callable[[str], None]) -> None:
        try:
            await self._bridge.run(
                lambda: failure("网页收得太慢，这段回复没有投递。"),
                name="chat.report_delivery_failure",
            )
        except BridgeError:
            logger.warning("聊天消息投递失败的回执没有送到核心循环", exc_info=True)


# 新壳和仍由新壳复用的根静态资源都放在 static 目录；路径从本文件派生，不写死（D38）。
STATIC_ROOT = Path(__file__).parent / "static"


def _history_message_key(record: TimelineRecord) -> dict[str, str]:
    if (
        record.event_type == EVENT_REPLY_DELIVERED
        and "reply_id" in record.metadata
        and "segment" in record.metadata
    ):
        return {"delivery_key": f"{record.metadata['reply_id']}:{record.metadata['segment']}"}
    if (
        record.event_type == EVENT_MESSAGE
        and record.actor_type is ActorType.USER
        and record.metadata.get("channel") == WEB_CHANNEL_NAME
        and isinstance(source_key := record.metadata.get("source_message_id"), str)
    ):
        return {"message_key": source_key}
    return {}


class QQLinkRequest(BaseModel):
    """网页发起绑定时提供的 QQ 账号"""

    account_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")


class LoginRequest(BaseModel):
    """登录请求。密码长度有上限，超长的请求在算哈希之前就被拒绝。"""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class ChangePasswordRequest(BaseModel):
    """改密码请求。"""

    model_config = ConfigDict(extra="forbid")

    old_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Field(max_length=MAX_PASSWORD_LENGTH)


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


def _same_origin(socket: WebSocket) -> bool:
    """握手请求的 Origin 和 Host 是不是同一个地址。

    cookie 的 SameSite 管不到 WebSocket 握手：别的网站的页面可以让用户的浏览器带着 cookie
    连进来，所以要单独核对。浏览器连 WebSocket 时一定会带 Origin；没有就当作不是浏览器，拒绝。
    经 host 代理连进来时，Host 是 worker 自己的回环地址，浏览器看到的地址由代理写在
    `X-Forwarded-Host` 里；worker 只接受带内部令牌的代理请求，所以这个头可以信任。
    """
    origin = socket.headers.get("origin")
    host = socket.headers.get("x-forwarded-host") or socket.headers.get("host")
    if not origin or not host:
        return False
    return urlsplit(origin).netloc == host


async def _send_error(
    socket: WebSocket, detail: str, request_id: int | None = None, *, code: str | None = None
) -> None:
    payload: dict[str, str | int] = {"type": "error", "detail": detail}
    if request_id is not None:
        payload["request_id"] = request_id
    if code is not None:
        payload["code"] = code
    await socket.send_json(payload)


async def _push(
    socket: WebSocket,
    outbox: "asyncio.Queue[OutgoingMessage | LiveEvent]",
    sessions: SessionStore,
    token: str,
    live_events: LiveEventHub,
    allows_conversation: Callable[[ConversationKey], bool] | None,
    live_outbox: _LiveOutbox,
    events_subscribed: bool,
    bridge: Bridge,
) -> None:
    """把心跳交回的消息和实时事件推给这个网页；登录失效了就把它踢下线。

    实时事件只带类型和最小标识，网页收到后按需重新拉取。急停或关闭后暂停中的事件
    直接丢掉，已经排在队列里的也不再发送。订阅了实时事件的连接每 30 秒收到一次 ping，
    网页据此判断连接是否还活着（D202）。
    """
    loop = asyncio.get_running_loop()
    next_ping = loop.time() + WS_PING_INTERVAL_SECONDS
    try:
        while True:
            timeout = SESSION_RECHECK_SECONDS
            if events_subscribed:
                timeout = min(timeout, max(0.0, next_ping - loop.time()))
            try:
                item = await asyncio.wait_for(outbox.get(), timeout=timeout)
            except TimeoutError:
                item = None
            if not await sessions.touch(token):
                await socket.close(code=WS_POLICY_VIOLATION)
                return
            if live_outbox.take_lost_resync():
                # 队列刚才连 resync 都放不下；现在有空位了，直接补发一次（D202）。
                await socket.send_json({"type": "event", "topic": TOPIC_RESYNC, "data": {}})
            if events_subscribed and loop.time() >= next_ping:
                await socket.send_json({"type": "event", "topic": TOPIC_PING, "data": {}})
                next_ping = loop.time() + WS_PING_INTERVAL_SECONDS
            if isinstance(item, LiveEvent):
                if item.topic == TOPIC_RESYNC:
                    live_outbox.resync_sent()
                if not live_events.paused:
                    data = dict(item.data)
                    route = data.get("conversation")
                    if (
                        item.topic in (TOPIC_ROUND, TOPIC_INBOX)
                        and isinstance(route, dict)
                        and (
                            allows_conversation is None
                            or not allows_conversation(ConversationKey(**route))
                        )
                    ):
                        if item.topic == TOPIC_INBOX:
                            continue
                        data = {"active": False}
                    await socket.send_json({"type": "event", "topic": item.topic, "data": data})
            elif item is not None:
                await socket.send_json(
                    {
                        "type": item.kind.value,
                        "sender": item.sender_name,
                        "content": item.content,
                        "channel": item.channel,
                        **({"id": item.timeline_id} if item.timeline_id is not None else {}),
                        **(
                            {"delivery_key": f"{item.timeline_id}:{item.reply_segment}"}
                            if item.timeline_id is not None and item.reply_segment is not None
                            else {}
                        ),
                        **({"time": item.timestamp.isoformat()} if item.timestamp else {}),
                    }
                )
                if item.confirm_delivery is not None:
                    await bridge.run(item.confirm_delivery, name="chat.confirm_delivery")
    except Exception:
        # 连接已经断了或发不出去：这个网页的推送结束，不影响别的网页和心跳。
        logger.debug("网页连接的推送结束", exc_info=True)


async def _listen(
    socket: WebSocket,
    channel: WebChannel,
    sessions: SessionStore,
    token: str,
    bridge: Bridge,
) -> None:
    """收网页来信；带请求号的新页面收对应入队确认，旧页面只收拒绝原因。"""
    while True:
        raw = await socket.receive_text()
        if not await sessions.touch(token):
            await socket.close(code=WS_POLICY_VIOLATION)
            return
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            await _send_error(socket, "消息格式不对。")
            continue
        request_id = payload.get("request_id")
        if "request_id" in payload and (
            type(request_id) is not int or not 1 <= request_id <= MAX_CHAT_REQUEST_ID
        ):
            await _send_error(socket, "请求编号不对。")
            continue
        text = payload.get("text")
        if not isinstance(text, str):
            await _send_error(socket, "消息格式不对。", request_id)
            continue
        message_key = f"web:{uuid4().hex}" if request_id is not None else None
        try:
            accepted = await bridge.run(
                lambda text=text, message_key=message_key: channel.send_from_user(
                    text, source_message_id=message_key
                ),
                name="web.submit",
            )
        except InboundQueueFullError as error:
            await _send_error(socket, str(error), request_id, code="inbound_queue_full")
            continue
        except CoreBusy:
            await _send_error(socket, CORE_BUSY_DETAIL, request_id, code="core_busy")
            continue
        except CoreNotRunning:
            await _send_error(socket, CORE_NOT_RUNNING_DETAIL, request_id)
            continue
        except CoreTimeout:
            await _send_error(socket, CORE_TIMEOUT_DETAIL, request_id, code="core_timeout")
            continue
        except ValueError as error:
            await _send_error(socket, str(error), request_id)
            continue
        if not accepted:
            await _send_error(socket, "正在关闭或维护，这句没有收到。", request_id)
        elif request_id is not None:
            await socket.send_json(
                {"type": "accepted", "request_id": request_id, "message_key": message_key}
            )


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
    planner_tool_definitions: Callable[[], tuple[ToolDefinition, ...]] | None = None,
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
        live.publish(LiveEvent(TOPIC_TIMELINE, {"id": record.id, "event_type": record.event_type}))
        if (
            context.flags.incremental_updates_enabled
            and record.event_type == EVENT_REPLY_DELIVERED
            and record.visibility is not VisibilityScope.PRIVATE
            and record.metadata.get("channel") == "qq"
        ):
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
            context.flags.incremental_updates_enabled
            and record.event_type == EVENT_REPLY_DELIVERED
            and record.visibility is VisibilityScope.USER_ONLY
        ):
            previous = last_chat_delivery
            last_chat_delivery = record.id
            live.publish(
                LiveEvent(
                    TOPIC_CHAT,
                    {"id": record.id, "previous_id": previous, **_history_message_key(record)},
                )
            )
        if (
            context.flags.incremental_updates_enabled
            and record.event_type == EVENT_MESSAGE
            and record.visibility is VisibilityScope.USER_ONLY
            and INTERNAL_REPLY_RECORD not in record.metadata
        ):
            # 用户私聊消息不属于回执链，不带 previous_id，网页只按 id 去重补拉（3.151）。
            live.publish(LiveEvent(TOPIC_CHAT, {"id": record.id, **_history_message_key(record)}))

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

    @app.get("/api/organs/{organ}/index-progress")
    async def read_index_progress(
        organ: str, token: Annotated[str, Depends(require_inspection_access)]
    ) -> JSONResponse:
        if organ not in {"text_embedding", "image_embedding"}:
            raise HTTPException(404, "该器官没有嵌入统计。")
        if embedding_progress is None:
            raise HTTPException(503, "当前运行未接入嵌入统计。")
        try:
            progress = await embedding_progress.read(organ)
        except (sqlite3.Error, OSError, ValueError) as error:
            logger.warning("嵌入统计读取失败（%s）", type(error).__name__)
            raise HTTPException(503, "暂时无法读取嵌入统计。") from None
        if not await asyncio.to_thread(sessions.is_active, token):
            raise HTTPException(401, "请先登录。")
        if progress is None:
            raise HTTPException(409, "模型路线已切换，请重新打开配置。")
        return JSONResponse(
            {"items": [asdict(item) for item in progress]},
            headers={"Cache-Control": "no-store"},
        )

    # ---------- 登录、退出、改密码 ----------

    @app.post("/api/login")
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

    @app.post("/api/logout")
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
            else {"enabled": False, "connected": False, "last_error": None}
        )

    if request_shutdown is not None:

        @app.post("/api/shutdown")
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
                code = await bridge.run(
                    lambda: links.issue(token, body.account_id), name="qq_link.issue"
                )
            except PeopleError as error:
                raise HTTPException(409, detail=str(error)) from None
            response.headers["Cache-Control"] = "no-store"
            return {
                "command": f"{LINK_COMMAND} {code}",
                "expires_in": int(LINK_LIFETIME.total_seconds()),
            }

        @app.post("/api/qq-link/confirm")
        async def confirm_link(
            token: Annotated[str, Depends(require_link_session)],
        ) -> dict[str, str]:
            try:
                account_id = await bridge.call(lambda: links.confirm(token), name="qq_link.confirm")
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

    @app.get("/api/status")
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

    @app.post("/api/password")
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

    # ---------- 历史对话 ----------

    @app.get("/api/history")
    async def history(
        _token: Annotated[str, Depends(require_ready)],
        limit: int = DEFAULT_HISTORY_LIMIT,
        replies_only: bool = False,
        since_id: int | None = None,
        before_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """读取最新私聊，或从已见序号之后按顺序补读（D84）。"""
        if since_id is not None and before_id is not None:
            raise HTTPException(422, detail="不能同时指定向前和向后的翻页序号。")
        maximum = MAX_CHAT_RECOVERY_LIMIT if since_id is not None else MAX_HISTORY_LIMIT
        bounded = min(max(limit, 1), maximum)
        records = await timeline.async_query(
            TimelineQuery(
                event_types=(EVENT_REPLY_DELIVERED,)
                if replies_only
                else (EVENT_MESSAGE, EVENT_REPLY_DELIVERED),
                since_id=since_id if since_id is not None else 0,
                before_id=before_id,
                latest=since_id is None,
                limit=bounded,
                visibility=VisibilityScope.USER_ONLY,
                without_metadata=(INTERNAL_REPLY_RECORD,),
            )
        )
        return [
            {
                "id": record.id,
                "time": record.timestamp.isoformat(),
                "who": record.actor_type.value,
                "channel": str(record.metadata.get("channel", "")),
                "content": record.content,
                **_history_message_key(record),
            }
            for record in records
        ]

    # ---------- WebSocket：实时收发 ----------

    @app.get("/api/chat/typing")
    async def chat_typing(_token: Annotated[str, Depends(require_ready)]) -> JSONResponse:
        typing = False
        if heartbeat is not None:
            heartbeat_view = heartbeat
            typing = await bridge.run(
                lambda: heartbeat_view.is_replying_to(web_visibility=channel.user_visibility),
                name="heartbeat.is_replying_to",
            )
        return JSONResponse(
            {"typing": typing},
            headers={"Cache-Control": "no-store"},
        )

    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:
        token = socket.cookies.get(SESSION_COOKIE, "")
        # 来源不对、没登录、还在用默认密码：握手阶段就拒绝，和 HTTP 接口的规则一致。
        if not _same_origin(socket) or not await sessions.touch(token) or auth.password_is_default:
            await socket.close(code=WS_POLICY_VIOLATION)
            return
        await socket.accept()
        outbox: asyncio.Queue[OutgoingMessage | LiveEvent] = asyncio.Queue(maxsize=OUTBOX_LIMIT)
        live_outbox = _LiveOutbox(outbox, OUTBOX_LIMIT, LIVE_OUTBOX_RESERVE)
        web_loop = asyncio.get_running_loop()
        chat_delivery = _CrossThreadDelivery(
            web_loop, _ChatOutbox(outbox, bridge, web_loop).enqueue, name="聊天"
        )
        unsubscribe = channel.subscribe(chat_delivery)
        chat_delivery.set_unsubscribe(unsubscribe)
        unsubscribe_live: Callable[[], None] | None = None
        events_subscribed = socket.query_params.get("events") == "1"
        if events_subscribed:
            # 新网页显式订阅实时事件；旧页面不带这个参数，照旧只收聊天消息（3.43）。
            live_delivery = _CrossThreadDelivery(web_loop, live_outbox.enqueue, name="实时事件")
            unsubscribe_live = live.subscribe(live_delivery)
            live_delivery.set_unsubscribe(unsubscribe_live)
        pusher = asyncio.create_task(
            _push(
                socket,
                outbox,
                sessions,
                token,
                live,
                allows_inbox_conversation,
                live_outbox,
                events_subscribed,
                bridge,
            )
        )
        try:
            await _listen(socket, channel, sessions, token, bridge)
        except (WebSocketDisconnect, RuntimeError):
            pass  # 网页断开，或者已经被踢下线
        finally:
            unsubscribe()
            if unsubscribe_live is not None:
                unsubscribe_live()
            pusher.cancel()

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
        timeline.platform_history,
        ImportedPlatformHistory(resource_database) if resource_database is not None else None,
        inbox_archive_account_id,
        read_inbox_attachment,
        resource_emojis,
        qq_avatars,
        sessions.is_active,
        is_replying=is_replying_to if heartbeat is not None else None,
        vlm_configured=(lambda: "vlm" in model_runtime.available_organs) if model_runtime else None,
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
            MemeWiki(resource_database),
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
            target["enable_learning"] = (
                resource_language is not None and resource_language.learning_source_allowed(scope)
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

    workbench = LearningWorkbench(
        resource_language,
        resource_emojis,
        clock or SystemClock(),
        learning_scopes,
        learning_targets,
        embedding_progress.emoji_coverage if embedding_progress else None,
        jargon_scopes=jargon_scopes,
        invalidate=read_models.mark_dirty if read_models is not None else None,
    )
    register_expression_cluster_routes(
        app,
        require_ready,
        resource_language,
        expression_cluster_store
        or (embedding_progress.expression_index if embedding_progress else None),
        expression_cluster_grants,
        sessions.is_active,
        display=expression_cluster_display,
        scopes=embedding_progress.expression_scopes if embedding_progress else None,
        workbench=workbench,
    )
    register_expression_cluster_grants(
        app,
        require_ready,
        sessions.is_active,
        _same_http_origin,
        auth,
        expression_cluster_display,
        embedding_progress.expression_scopes if embedding_progress else None,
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

    register_resource_routes(
        app,
        require_ready,
        resource_language,
        resource_memory,
        resource_images,
        resource_people,
        resource_memory_dir,
        resource_emojis,
        same_origin=_same_http_origin,
        database=resource_database,
        clock=clock,
        inbox=inbox_store,
        can_show_summary=can_show_summary,
        suggest_emoji_replacement=suggest_emoji_replacement,
        emoji_vector_coverage=embedding_progress.emoji_coverage if embedding_progress else None,
        bridge=bridge,
        on_change=publish_resource,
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
                raise HTTPException(403, detail="请在当前网页上操作开关机。")
            if action not in ("start", "stop"):
                raise HTTPException(404, detail="未知的开关机操作。")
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
    )
    register_people_routes(
        app,
        require_ready,
        _same_http_origin,
        sessions.is_active,
        resource_people,
        people_affinity,
        people_attention,
        bridge=bridge,
        memory=resource_memory,
        social_ledger=social_ledger,
        timeline=timeline,
        refresh=ProfileRefresh(resource_memory, clock)
        if resource_memory is not None and clock is not None
        else None,
        allows_profile_source=can_show_summary,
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

    register_learning_assets(app, require_ready)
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
