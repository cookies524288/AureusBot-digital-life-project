"""已核验 QQ 会话目录及短期名单缓存。"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import WebSocketException

from aureus.common import Clock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.platform_directory import DirectoryUnavailableError

from .onebot import QQ_CHANNEL_NAME, account_id
from .onebot_transport import OneBotError, OneBotTransport
from .qq_rich import short_text

_DIRECTORY_TTL = timedelta(seconds=60)
type _Kind = Literal["group", "private"]
type _Name = tuple[str, str]


class QQDirectory:
    """同一已核验连接内复用短期名单，每次返回时按当前路由范围过滤。"""

    def __init__(
        self,
        transport: OneBotTransport,
        clock: Clock,
        bot_account: str,
        allows: Callable[[ConversationKey], bool],
    ) -> None:
        self._transport = transport
        self._clock = clock
        self._bot_account = bot_account
        self._allows = allows
        self._cache: dict[_Kind, tuple[ClientConnection, datetime, list[_Name]]] = {}
        self._admin_cache: dict[str, tuple[ClientConnection, datetime, bool]] = {}

    def invalidate_group_admin(self, group_id: str) -> None:
        """Drop cached admin status for a group after a notice or role rejection."""
        self._admin_cache.pop(group_id, None)

    async def is_group_admin(self, group_id: str) -> bool:
        """Return whether the connected bot account is owner or admin of the group."""
        if account_id(group_id) is None:
            return False
        socket = self._transport.socket
        if socket is None:
            return False
        now = self._clock.now()
        cached = self._admin_cache.get(group_id)
        if cached is not None and cached[0] is socket and now < cached[1]:
            return cached[2]
        try:
            data = await self._transport.call(
                socket,
                "get_group_member_info",
                {"group_id": group_id, "user_id": self._bot_account, "no_cache": True},
            )
        except (OneBotError, OSError, TimeoutError, WebSocketException):
            return False
        if self._transport.socket is not socket:
            return False
        if (
            account_id(data.get("group_id")) != group_id
            or account_id(data.get("user_id")) != self._bot_account
        ):
            return False
        role = data.get("role")
        is_admin = isinstance(role, str) and role.strip().lower() in {"owner", "admin"}
        self._admin_cache[group_id] = (socket, self._clock.now() + _DIRECTORY_TTL, is_admin)
        return is_admin

    async def list_available_groups(self) -> list[_Name]:
        """列出当前允许进入的群及主名称。"""
        return await self._available("group")

    async def list_available_friends(self) -> list[_Name]:
        """列出当前允许进入的好友及主名称。"""
        return await self._available("private")

    async def is_friend(self, target: str) -> bool:
        """从当前连接的好友名单核对，独立于普通私聊路由配置。"""
        return any(identifier == target for identifier, _ in await self._names("private"))

    async def _available(self, kind: _Kind) -> list[_Name]:
        try:
            names = await self._names(kind)
        except OneBotError as error:
            raise DirectoryUnavailableError(str(error)) from error
        except (OSError, WebSocketException) as error:
            raise DirectoryUnavailableError(type(error).__name__) from error
        return [
            (identifier, name)
            for identifier, name in names
            if self._allows(ConversationKey(QQ_CHANNEL_NAME, self._bot_account, kind, identifier))
        ]

    async def _names(self, kind: _Kind) -> list[_Name]:
        socket = self._transport.socket
        if socket is None:
            raise OneBotError("QQ 未连接，无法读取实时名单")
        cached = self._cache.get(kind)
        if cached is not None and cached[0] is socket and self._clock.now() < cached[1]:
            names = cached[2]
        else:
            names = await self._read(socket, kind)
            if self._transport.socket is not socket:
                raise OneBotError("QQ 连接已切换，无法使用先前连接的名单")
            self._cache[kind] = (socket, self._clock.now() + _DIRECTORY_TTL, names)
        return names

    async def _read(self, socket: ClientConnection, kind: _Kind) -> list[_Name]:
        if kind == "private":
            return await self._transport.friend_list(socket)
        return [
            (identifier, short_text(item.get("group_name"), 80) or identifier)
            for item in await self._transport.group_list(socket)
            if isinstance(item, dict) and (identifier := account_id(item.get("group_id")))
        ]
