"""通道 channels：把通过账号核对的 QQ 消息送入心跳"""

import asyncio
import inspect
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from sqlite3 import Error as SQLiteError
from types import TracebackType
from typing import Any, Self

from pydantic import SecretStr
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import WebSocketException

from aureus.common import Clock, QQConfig, SystemClock
from aureus.common.async_cleanup import finish_after, wait_for_cleanup
from aureus.common.qq_moderation import Moderation, allows_moderation
from aureus.common.sqlite import WriteGateTimeoutError
from aureus.heartbeat import (
    MessageKind,
    MessageRoute,
    OutgoingMessage,
    Perception,
    QQChatAction,
    TrustLevel,
    VisibilityScope,
    mentions_bot,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore, SentMedia
from aureus.heartbeat.maintainer_commands import match_command

from . import qq_inbound
from .gif_normalize import AnimatedMediaCache, normalize_animated_for_qq
from .onebot import (
    QQ_CHANNEL_NAME,
    account_id,
    decode_message,
    decode_poke_notice,
    decode_reaction_notice,
    decode_recall_notice,
    encode_message,
    message_id,
)
from .onebot_transport import OneBotError, OneBotTransport
from .qq_action_prepare import (
    PendingUpload,
    QQEmojiCallbacks,
    bind_image_position,
    check_original,
    prepare_action,
    selected_sticker,
)
from .qq_attachments import QQAttachments
from .qq_desktop import DesktopError, QQDesktop
from .qq_directory import QQDirectory
from .qq_inbox import archive_only, describe_poke, save_delivered, with_sender_names
from .qq_native import allows_route, send_native_action
from .qq_requests import DecideRequest, QQRequests, RecordRequest
from .qq_rich import (
    face_label,
    short_text,
)
from .qzone import QzoneChannel
from .web import HeartbeatHandle

logger = logging.getLogger(__name__)
# 跨连接保留最近收取的消息，限制进程长期运行的占用。
_RECENT_MESSAGE_LIMIT = 16_384

type _ActionKey = tuple[ConversationKey, str | int, QQChatAction]
type _PokeTimes = OrderedDict[tuple[ConversationKey, str], datetime]


@dataclass(frozen=True, kw_only=True)
class QQHeartbeatCallbacks:
    """心跳按需提供来信通知、称呼和平台请求处理能力。"""

    on_inbox_message: Callable[[InboxMessage], Awaitable[None] | None] | None = None
    on_social_notice: Callable[[Perception], Awaitable[None] | None] | None = None
    bot_names: Callable[[], Sequence[str]] = lambda: ()
    decide_request: DecideRequest | None = None
    record_request: RecordRequest | None = None
    requests_allowed: Callable[[], bool] = lambda: False


class QQChannel:
    """把 SnowLuma 事件翻译成感知，把心跳的回复送回原会话"""

    _OUTGOING_LIMIT = 64
    read_merged_forward = qq_inbound.read_merged_forward

    def __init__(
        self,
        config: QQConfig,
        token: SecretStr | Callable[[], SecretStr | None] | None,
        heartbeat: HeartbeatHandle,
        is_owner: Callable[[str], bool],
        consume_command: Callable[[Perception], bool] | None = None,
        *,
        test_group: str | None = None,
        connect_guard: Callable[[], bool] | None = None,
        inbox_store: InboxStore | None = None,
        callbacks: QQHeartbeatCallbacks = QQHeartbeatCallbacks(),
        clock: Clock | None = None,
        emoji: QQEmojiCallbacks | None = None,
    ) -> None:
        self._test_group = test_group
        self._config = config
        self._heartbeat = heartbeat
        self._is_owner = is_owner
        self._consume_command = consume_command
        self.archive_command: Callable[[Perception], bool] | None = None
        self._inbox_store = inbox_store
        self._on_inbox_message = callbacks.on_inbox_message
        self._on_social_notice = callbacks.on_social_notice
        self._clock = clock or SystemClock()
        self._read_asset: Callable[[ConversationKey, str], tuple[str, bytes] | None] | None = None
        self._allows_asset: Callable[[ConversationKey, str], bool] | None = None
        self._emoji = emoji or QQEmojiCallbacks()
        self.moderation: Callable[[str], Moderation] = lambda _: "off"
        self._bot_names = callbacks.bot_names

        def connection_token() -> str | None:
            current = token() if callable(token) else token
            if config.token_key and current is None:
                raise OneBotError("QQ 通道配置的密钥未设置")
            return current.get_secret_value() if current else None

        self._transport = OneBotTransport(
            config, connection_token, self._receive, connect_guard=connect_guard
        )
        self._requests = QQRequests(
            config,
            self._transport,
            callbacks.decide_request,
            callbacks.record_request,
            lambda: not self._closing and callbacks.requests_allowed(),
        )
        self.qzone = QzoneChannel(self._transport)
        self.desktop = QQDesktop(
            self._transport,
            self.allows_inbox_conversation,
            self._save_delivered,
            is_owner=self._is_owner,
        )
        self.attachments = QQAttachments(
            self._transport,
            self.desktop,
            inbox_store,
            self.allows_inbox_perception,
            config.inbound_event_queue_limit,
        )
        self.read_inbox_attachment = self.attachments.read
        directory = QQDirectory(self._transport, self._clock, config.account_id, self._allows_route)
        self._directory = directory
        self.list_available_groups = directory.list_available_groups
        self.list_available_friends = directory.list_available_friends
        self.is_friend = directory.is_friend
        self.is_group_admin = directory.is_group_admin
        self.verify_group_member = self.desktop.verify_group_member
        self._seen: OrderedDict[tuple[ConversationKey, str], None] = OrderedDict()
        self._recent_notices: OrderedDict[tuple[ConversationKey, str], Perception] = OrderedDict()
        self._animated_cache = AnimatedMediaCache()
        self._pending_actions: set[_ActionKey] = set()
        self._recent_actions: OrderedDict[_ActionKey, None] = OrderedDict()
        self._received_pokes: _PokeTimes = OrderedDict()
        self._sent_pokes: _PokeTimes = OrderedDict()
        self._fetching: dict[int, asyncio.Task[qq_inbound.ForwardResults]] = {}
        self._sending: set[asyncio.Task[None]] = set()
        self._social_notifications: set[asyncio.Task[None]] = set()
        self._in_flight: set[asyncio.Task[None]] = set()
        self._last_send: dict[ConversationKey, asyncio.Task[None]] = {}
        self._connection: asyncio.Task[None] | None = None
        self._group_lookups: dict[str, asyncio.Task[None]] = {}
        self._group_names: dict[str, str] = {}
        self._closing = False

    async def __aenter__(self) -> Self:
        self._closing = False
        self._connection = asyncio.create_task(self._transport.run(), name="aureus-onebot")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._closing = True
        try:
            await wait_for_cleanup(asyncio.create_task(self._drain_sends(), name="aureus-qq-close"))
        except BaseException as close_error:
            if exc_value is not None:
                raise BaseExceptionGroup("运行和 QQ 收尾均出错", [exc_value, close_error]) from None
            raise

    async def _drain_sends(self) -> None:
        async with finish_after(self._drain_social_notifications), finish_after(self._disconnect):
            await self.attachments.close()
            sending = set(self._sending)
            tasks = [
                *self._requests.tasks,
                *self._fetching.values(),
                *self._group_lookups.values(),
                *(sending - self._in_flight),
            ]
            for task in tasks:
                task.cancel()
            await self._settle(set(tasks) | sending)

    async def _drain_social_notifications(self) -> None:
        await self._settle(self._social_notifications)

    async def _disconnect(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            connection.cancel()
            await self._settle({connection})

    @staticmethod
    async def _settle(tasks: Collection[asyncio.Task[object]]) -> None:
        if not tasks:
            return
        await asyncio.wait(tasks)
        errors = [task.exception() for task in tasks if not task.cancelled()]
        failures = [error for error in errors if error is not None]
        if len(failures) == 1:
            raise failures[0]
        if failures:
            raise BaseExceptionGroup("QQ 后台任务收尾失败", failures)

    def _allows_route(self, route: MessageRoute | ConversationKey) -> bool:
        return allows_route(
            route,
            self._config.account_id,
            self._test_group,
            self._config.allowed_group_id,
            self._is_owner,
        )

    def status(self) -> dict[str, bool | str | None]:
        """返回已核验 QQ 连接的脱敏实时快照。"""
        return {
            "enabled": self._config.enabled,
            "account_id": self._config.account_id,
            "allowed_group_id": self._config.allowed_group_id,
            **self._transport.status(),
        }

    async def _receive(self, payload: dict[str, Any]) -> None:
        if payload.get("post_type") == "request":
            if not self._closing and self._test_group is None:
                self._requests.submit(payload)
            return
        notice = payload.get("post_type") == "notice"
        account = self._config.account_id
        if notice:
            perception = (
                decode_poke_notice(payload, account)
                or decode_recall_notice(payload, account)
                or decode_reaction_notice(payload, account)
            )
        elif isinstance(segments := payload.get("message"), list) and any(
            isinstance(item, dict) and item.get("type") == "forward" for item in segments
        ):
            # Inline bundles can contain many original nodes. Keep the socket
            # reader responsive while preserving the dispatch queue's order.
            perception = await asyncio.to_thread(decode_message, payload, account)
        else:
            perception = decode_message(payload, account)
        if perception is None or perception.route is None:
            return
        route = perception.route
        # D137：at 段之外，正文提到当前身份的全名或昵称也算点名；保存前写进同一个标记。
        if not perception.mentioned and mentions_bot(perception, self._bot_names()):
            perception = replace(perception, mentioned=True)
        # 临时来源可能没有有效群号；解码为普通回址前的原始标志也要核对。
        if (
            route.kind == "private"
            and route.temporary_group_id is None
            and (
                (not notice and payload.get("sub_type") not in (None, "friend", "normal"))
                or payload.get("temp_source") not in (None, -1)
                or payload.get("group_id") is not None
            )
            and (self._config.allowed_group_id is not None or match_command(perception) is not None)
        ):
            return
        if not self._allows_route(route):
            return
        perception = with_sender_names(perception, route, payload.get("sender"), notice=notice)
        if notice:
            try:
                await self._receive_notice(perception, route, payload)
            except (SQLiteError, WriteGateTimeoutError):
                logger.exception("QQ %s 通知处理失败", perception.components[0].kind)
            return
        if archive_only(perception):
            if self._inbox_store is not None:
                if route.kind == "private" and self._is_owner(route.recipient_id):
                    perception = replace(perception, visibility=VisibilityScope.USER_ONLY)
                await qq_inbound.save_inbox(self, perception, route, payload, archive="message")
            return
        key = ConversationKey.from_perception(perception), route.message_id
        if key in self._seen:
            return
        await self._receive_message(perception, route, payload)

    async def _receive_message(
        self, perception: Perception, route: MessageRoute, payload: dict[str, Any]
    ) -> None:
        if not (self._consume_command and self._consume_command(perception)):
            if (
                route.kind == "private"
                and route.temporary_group_id is None
                and self._is_owner(perception.sender_id)
            ):
                perception = replace(
                    perception, trust=TrustLevel.VERIFIED_USER, visibility=VisibilityScope.USER_ONLY
                )
            if self._inbox_store is not None:
                archive = (
                    "message" if self.archive_command and self.archive_command(perception) else None
                )
                if not await qq_inbound.save_inbox(
                    self, perception, route, payload, archive=archive
                ):
                    return
            elif not self._heartbeat.submit(perception):
                return
        key = ConversationKey.from_perception(perception), route.message_id
        self._seen[key] = None
        if len(self._seen) > _RECENT_MESSAGE_LIMIT:
            self._seen.popitem(last=False)

    def _poke_cooling_down(self, last: datetime | None) -> bool:
        return last is not None and self._clock.now() - last < timedelta(
            seconds=self._config.poke_cooldown_seconds
        )

    def _record_poke(self, times: _PokeTimes, slot: tuple[ConversationKey, str]) -> None:
        times[slot] = self._clock.now()
        times.move_to_end(slot)
        if len(times) > _RECENT_MESSAGE_LIMIT:
            times.popitem(last=False)

    async def _receive_notice(
        self, perception: Perception, route: MessageRoute, payload: dict[str, Any]
    ) -> None:
        key = ConversationKey.from_perception(perception)
        if route.kind == "private" and self._is_owner(route.recipient_id):
            perception = replace(perception, visibility=VisibilityScope.USER_ONLY)
        notice_key = key, route.message_id
        if notice_key in self._recent_notices:
            return
        component = perception.components[0]
        if component.kind == "poke":
            perception = describe_poke(perception, route, payload, self._bot_names())
            component = perception.components[0]
        store = self._inbox_store
        target = component.target_message_id
        original = (
            await asyncio.to_thread(store.find_platform_message, key, target)
            if store is not None and target
            else None
        )
        if component.kind == "recall" and target and store is not None:
            if original is not None and component.target_account_id not in (
                None,
                original.perception.sender_id,
            ):
                return
            if original is not None and component.target_account_id is None:
                component = replace(component, target_account_id=original.perception.sender_id)
                perception = replace(perception, components=(component,))
            await asyncio.to_thread(store.mark_recalled, key, target)
        if store is not None and not await qq_inbound.save_inbox(
            self, perception, route, payload, archive="notice"
        ):
            return
        self._recent_notices[notice_key] = perception
        if len(self._recent_notices) > _RECENT_MESSAGE_LIMIT:
            self._recent_notices.popitem(last=False)
        if self._on_social_notice is None or perception.sender_id == route.account_id:
            return
        if component.kind == "recall":
            if (
                self._config.follow_recall_enabled
                and original is not None
                and original.direction == "incoming"
            ):
                sending = self._last_send.get(key)
                if sending is not None and not sending.done():
                    sending.add_done_callback(lambda _: self._schedule_social(perception))
                else:
                    await self._notify_social(perception)
        elif (
            component.kind == "poke"
            and self._config.poke_response_enabled
            and component.target_account_id == route.account_id
        ):
            slot = key, perception.sender_id
            if self._poke_cooling_down(self._received_pokes.get(slot)):
                return
            self._record_poke(self._received_pokes, slot)
            trust = (
                TrustLevel.VERIFIED_USER
                if route.kind == "private"
                and route.temporary_group_id is None
                and self._is_owner(perception.sender_id)
                else TrustLevel.VERIFIED_CONTACT
            )
            await self._notify_social(
                replace(
                    perception,
                    trust=trust,
                    mentioned=True,
                )
            )
        elif (
            component.kind == "reaction"
            and original is not None
            and original.direction == "outgoing"
        ):
            detail = "、".join(
                f"{face_label(item.emoji_id)}（当前 {item.count}）"
                for item in perception.components
                if item.emoji_id is not None
            )
            verb = "取消了" if component.action == "remove" else "贴了"
            await self._notify_social(
                replace(
                    perception,
                    content=f"对方{verb}你那条消息下的表情：{detail}",
                    trust=TrustLevel.VERIFIED_CONTACT,
                    quoted_message_id=target,
                )
            )

    def _schedule_social(self, perception: Perception) -> None:
        task = asyncio.create_task(self._notify_social(perception), name="aureus-qq-social-notice")
        self._social_notifications.add(task)
        task.add_done_callback(self._social_notifications.discard)

    async def _notify_social(self, perception: Perception) -> None:
        """延后到发送结束的通知也只隔离本条的数据库异常。"""
        assert self._on_social_notice is not None
        try:
            result = self._on_social_notice(perception)
            if inspect.isawaitable(result):
                await result
        except (SQLiteError, WriteGateTimeoutError):
            logger.exception("QQ %s 通知回调失败", perception.components[0].kind)

    def allows_inbox_perception(self, perception: Perception) -> bool:
        """恢复未读时重新检查接收账号和当前允许的 QQ 范围。"""
        return perception.route is not None and self.allows_inbox_conversation(
            ConversationKey.from_perception(perception)
        )

    def allows_inbox_conversation(self, conversation: ConversationKey) -> bool:
        """先核对收件账号和接收范围，再读取该会话的未读页。"""
        return (
            conversation.platform == QQ_CHANNEL_NAME
            and conversation.account_id == self._config.account_id
            and self._allows_route(conversation)
        )

    async def send_profile_like(self, target: str, times: int) -> None:
        """用已连接账号向经过业务校验的 QQ 账号点赞。"""
        if account_id(target) is None or target == self._config.account_id or not 1 <= times <= 10:
            raise ValueError("QQ 名片点赞参数无效")
        socket = self._transport.socket
        if socket is None:
            raise OneBotError("QQ 未连接，无法为名片点赞")
        await self._transport.call_action(
            socket, "send_like", {"user_id": int(target), "times": times}
        )

    def can_quote_reply(self, route: MessageRoute) -> bool:
        """只允许已连接账号向原会话显式引用。"""
        return (
            self._transport.socket is not None
            and route.account_id == self._config.account_id
            and route.kind in ("group", "private")
            and account_id(route.recipient_id) is not None
            and message_id(route.message_id) is not None
            and self._allows_route(route)
        )

    def show(self, message: OutgoingMessage) -> None:
        """把已通过心跳检查的回复交给后台发送，避免网络阻塞心跳"""
        if message.kind is MessageKind.REPLY:
            self._queue_send(message)

    async def send_native_action(self, message: OutgoingMessage) -> str:
        """用相同队列发送动作，等 OneBot 确认后再向规划器返回。"""
        return await send_native_action(message, lambda item: self._queue_send(item, native=True))

    def _queue_send(
        self, message: OutgoingMessage, *, native: bool = False
    ) -> asyncio.Task[None] | None:
        route = message.route
        if self._closing:
            raise OneBotError("QQ 正在关闭，没有开始新的发送")
        if route is None:
            if self._test_group is not None or self._config.allowed_group_id is not None:
                raise OneBotError("QQ 范围内的消息需要明确目的地址")
            return
        if not self._allows_route(route):
            raise OneBotError("QQ 目的地超出允许范围")
        if (
            message.channel != QQ_CHANNEL_NAME
            or route.kind not in {"group", "private"}
            or account_id(route.recipient_id) is None
        ):
            raise OneBotError("QQ 回址无效")
        if message.qq_action is not None and (
            not self._config.chat_actions_enabled or message.emoji_digest is not None
        ):
            raise OneBotError("此会话未获准发送 QQ 动作")
        if message.quote_source and not self.can_quote_reply(route):
            raise OneBotError("此 QQ 回复路由不支持引用")
        if message.emoji_digest is not None and not self._allows_emoji(message, route):
            raise OneBotError("QQ 表情目的地或当前权限不允许发送")
        socket = self._transport.socket
        if socket is None or len(self._sending) >= self._OUTGOING_LIMIT:
            raise OneBotError("QQ 连接未就绪或发送队列已满")
        conversation = ConversationKey(
            message.channel,
            route.account_id,
            route.kind,
            route.recipient_id,
            route.temporary_group_id,
        )
        action_key = None
        if (action := message.qq_action) is not None:
            original_id = (
                action.target_id
                if action.kind in {"react", "recall", "resend_image", "plus_one"}
                else action.source_message_id or route.message_id
            )
            # A proactive mention has no platform original. Its draft ID is
            # stable across retries and distinct from string platform IDs.
            identity = (
                message.timeline_id
                if not original_id and action.kind == "at" and message.timeline_id is not None
                else original_id
            )
            action_key = conversation, identity, action
            if action_key in self._pending_actions or action_key in self._recent_actions:
                raise OneBotError("同一原件的相同动作已在发送或已成功")
        task = asyncio.create_task(
            self._send(
                socket,
                message,
                route,
                self._last_send.get(conversation),
                action_key,
                native=native,
            ),
            name="aureus-onebot-send",
        )
        self._last_send[conversation] = task
        self._sending.add(task)
        if action_key is not None:
            self._pending_actions.add(action_key)

        def drop(finished: asyncio.Task[None]) -> None:
            self._sending.discard(finished)
            self._in_flight.discard(finished)
            if action_key is not None:
                self._pending_actions.remove(action_key)
            if self._last_send.get(conversation) is finished:
                del self._last_send[conversation]
            if finished.cancelled() and message.report_delivery_failure is not None:
                message.report_delivery_failure("QQ 队列中的发送已取消，未投递这段回复。")

        task.add_done_callback(drop)
        return task

    def _allows_emoji(self, message: OutgoingMessage, route: MessageRoute) -> bool:
        return (
            message.channel == QQ_CHANNEL_NAME
            and route.account_id == self._config.account_id
            and self._allows_route(route)
            and self._emoji.allows_delivery is not None
            and self._emoji.allows_delivery()
        )

    def set_asset_reader(
        self,
        read: Callable[[ConversationKey, str], tuple[str, bytes] | None],
        allows: Callable[[ConversationKey, str], bool],
    ) -> None:
        """仅接收按完整目的会话复核的素材库。"""
        self._read_asset, self._allows_asset = read, allows

    async def list_groups(self, perception: Perception) -> list[tuple[str, str]]:
        """只有仍绑定的维护员、本账号普通私聊可读取机器人实际所在群。"""
        socket = self._transport.socket

        def allowed() -> bool:
            route = perception.route
            return bool(
                socket is not None
                and self._transport.socket is socket
                and route is not None
                and route.kind == "private"
                and route.temporary_group_id is None
                and route.recipient_id == perception.sender_id
                and perception.trust is TrustLevel.VERIFIED_USER
                and self._is_owner(perception.sender_id)
                and self.allows_inbox_perception(perception)
            )

        if socket is None or not allowed():
            raise OneBotError("群名单不可用")
        groups = await self._transport.group_list(socket)
        if not allowed():
            raise OneBotError("群名单不可用")
        return [
            (identifier, name)
            for item in groups
            if isinstance(item, dict)
            and (identifier := account_id(item.get("group_id")))
            and (name := short_text(item.get("group_name"), 80))
        ]

    def _prepare_outbound_image(self, data: bytes, cache_key: str | None = None) -> bytes:
        """发送前在工作线程中规范化动图；命中缓存键时直接复用。"""
        if cache_key is not None:
            return self._animated_cache.prepare(cache_key, data)
        return normalize_animated_for_qq(data)

    def _read_and_prepare_emoji(self, digest: str) -> bytes | None:
        if self._emoji.read is None:
            return None
        raw = self._emoji.read(digest)
        if raw is None:
            return None
        if sha256(raw).hexdigest() != digest:
            raise OneBotError("表情原件与所选内容不一致")
        return self._prepare_outbound_image(raw, cache_key=digest)

    async def _send(
        self,
        socket: ClientConnection,
        message: OutgoingMessage,
        route: MessageRoute,
        previous: asyncio.Task[None] | None,
        action_key: _ActionKey | None,
        *,
        native: bool = False,
    ) -> None:
        identifier = None
        digest = message.emoji_digest
        action = message.qq_action
        key = ConversationKey(
            message.channel,
            route.account_id,
            route.kind,
            route.recipient_id,
            route.temporary_group_id,
        )
        store = self._inbox_store

        def authorize() -> None:
            if (
                self._closing
                or self._transport.socket is not socket
                or not self.allows_inbox_conversation(key)
                or (message.can_deliver is not None and not message.can_deliver())
                or (
                    (action is not None or digest is not None)
                    and self._emoji.allows_delivery is not None
                    and not self._emoji.allows_delivery()
                )
                or (action is not None and not self._config.chat_actions_enabled)
            ):
                raise OneBotError("连接、原件或权限已失效")
            if (
                action is not None
                and action.kind in {"group_ban", "group_kick"}
                and not allows_moderation(
                    self.moderation(key.language_scope_key()),
                    action.kind,
                    action.reject_add_request,
                )
            ):
                raise OneBotError("本群尚未授予此管理权限。")
            if action is not None and action.kind == "send_asset":
                if route.message_id and original(route.message_id).perception.has_shared_content:
                    raise OneBotError("转发或卡片里的引文不是当前发件人的素材请求")
                if self._allows_asset is None or not self._allows_asset(key, action.target_id):
                    raise OneBotError("当前会话已无该素材授权")
            if (
                digest is not None
                and self._emoji.allows_asset is not None
                and not self._emoji.allows_asset(digest)
            ):
                raise OneBotError("此表情已失去登记或外发资格")

        def authorize_send() -> None:
            authorize()
            task = asyncio.current_task()
            assert task is not None
            self._in_flight.add(task)

        def original(identifier: str) -> InboxMessage:
            row = store.find_platform_message(key, identifier) if store else None
            if row is None or row.perception.visibility != message.visibility:
                raise OneBotError("目标原件已不可用")
            return row

        try:
            if previous is not None:
                await asyncio.shield(previous)
            authorize()
            image = None
            selected = None
            source = message.repeat_source
            sent_media: tuple[SentMedia, ...] = ()
            if digest is not None:
                if self._emoji.read is None or not self._allows_emoji(message, route):
                    if message.report_delivery_failure is not None:
                        message.report_delivery_failure("表情不满足发送条件，未投递。")
                    return
                image = await asyncio.to_thread(self._read_and_prepare_emoji, digest)
                if (
                    image is None
                    or self._transport.socket is not socket
                    or not self._allows_emoji(message, route)
                ):
                    if message.report_delivery_failure is not None:
                        message.report_delivery_failure("表情或 QQ 连接不可用，未投递。")
                    return
                selected = selected_sticker(digest, source)
            method = "send_msg"
            params: dict[str, Any] = {}
            if action is not None:
                prepared = await prepare_action(
                    self, socket, key, route, message, action, original, native=native
                )
                if isinstance(prepared, str):
                    if message.report_delivery_failure is not None:
                        message.report_delivery_failure(prepared)
                    return
                if isinstance(prepared, PendingUpload):
                    await self.desktop.upload_file(
                        key, prepared.name, prepared.data, authorize_send
                    )
                    method = "uploaded"
                else:
                    method, params, image = prepared.method, prepared.params, prepared.image
                    selected, source = prepared.media, prepared.source
                    if selected is not None and selected.kind == "sticker":
                        digest = selected.digest
                        message = replace(message, emoji_digest=digest)
            if method == "send_msg":
                params = encode_message(message, route, image=image)
                if selected is not None:
                    sent_media = bind_image_position(selected, params["message"])
            if method != "uploaded":
                if message.check_qq_source is not None and not await message.check_qq_source():
                    raise OneBotError("投递前原件或会话已失效")
                if source is not None:
                    await asyncio.to_thread(check_original, source, original)
                authorize_send()
                try:
                    receipt = await self._transport.call(socket, method, params)
                except OneBotError as error:
                    if method in {"set_group_ban", "set_group_kick"}:
                        raise OneBotError(f"没有权限或群管理操作失败：{error}") from error
                    raise
                if method == "send_msg":
                    identifier = message_id(receipt.get("message_id"))
                    if identifier is None:
                        raise OneBotError("QQ 未返回有效消息编号")
        except TimeoutError:
            logger.warning("等待 QQ 投递确认超时，无法确认是否送达", exc_info=True)
            if message.report_delivery_failure is not None:
                message.report_delivery_failure("等待 QQ 投递确认超时，无法确认这段回复是否送达。")
            return
        except (
            OSError,
            WebSocketException,
            OneBotError,
            DesktopError,
            ValueError,
            SQLiteError,
        ) as error:
            logger.warning("QQ 发送失败（%s）", type(error).__name__)
            if message.report_delivery_failure is not None:
                detail = error.detail if isinstance(error, DesktopError) else str(error)
                message.report_delivery_failure(
                    detail
                    if native and isinstance(error, (OneBotError, DesktopError, ValueError))
                    else "QQ 未确认这段回复投递成功。"
                )
            return
        if action_key is not None and (
            action is None or action.kind not in {"group_ban", "group_kick"}
        ):
            self._recent_actions[action_key] = None
            if len(self._recent_actions) > _RECENT_MESSAGE_LIMIT:
                self._recent_actions.popitem(last=False)
        if method == "send_poke" and action is not None:
            self._record_poke(self._sent_pokes, (key, action.target_id))
        if identifier is None:
            if message.confirm_delivery is not None:
                message.confirm_delivery()
            if method == "delete_msg" and store is not None and action is not None:
                await asyncio.to_thread(store.mark_recalled, key, action.target_id)
            return
        try:
            await self._confirm_sent(
                message, route, identifier, params["message"], sent_media, source
            )
        finally:
            if digest is not None and self._emoji.record_use is not None:
                try:
                    await asyncio.to_thread(self._emoji.record_use, digest)
                except SQLiteError as error:
                    logger.error(
                        "QQ 消息 %s 已送达，表情使用记录写入失败（%s）",
                        identifier,
                        type(error).__name__,
                    )

    async def _confirm_sent(
        self,
        message: OutgoingMessage,
        route: MessageRoute,
        identifier: str,
        segments: object,
        sent_media: tuple[SentMedia, ...],
        source: InboxMessage | None,
    ) -> None:
        """Keep the receipt order even when the local observation fails after QQ success."""
        if message.confirm_after_archive:
            if message.capture_confirmation is not None:
                message.capture_confirmation()
        elif message.confirm_platform_delivery is not None:
            message.confirm_platform_delivery(identifier)
        elif message.confirm_delivery is not None:
            message.confirm_delivery()
        try:
            if sent_media:
                await self._save_delivered(
                    message, route, identifier, segments, sent_media=sent_media, media_source=source
                )
            else:
                await self._save_delivered(message, route, identifier, segments)
        except (OSError, SQLiteError, ValueError, RuntimeError) as error:
            logger.error(
                "QQ 消息 %s 已送达，外发归档或通知失败（%s）", identifier, type(error).__name__
            )
        finally:
            if message.confirm_after_archive and message.confirm_platform_delivery is not None:
                message.confirm_platform_delivery(identifier)

    async def _save_delivered(
        self,
        message: OutgoingMessage,
        route: MessageRoute,
        receipt_id: object,
        segments: object,
        *,
        direction: str = "outgoing",
        sent_media: tuple[SentMedia, ...] = (),
        media_source: InboxMessage | None = None,
    ) -> None:
        await save_delivered(
            self._inbox_store,
            self._on_inbox_message,
            message,
            route,
            receipt_id,
            segments,
            direction=direction,
            sent_media=sent_media,
            media_source=media_source,
        )
