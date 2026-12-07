"""读取已授权的 QQ 头像；浏览器不接触上游 URL。"""

import asyncio
import re
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from websockets.asyncio.client import ClientConnection

from aureus.common import Clock
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage

from .onebot import account_id
from .qq_desktop import DesktopError, QQDesktop

Avatar = tuple[bytes, str]
_MAX_BYTES = 128 * 1024
_CACHE_SIZE = 64
_CACHE_AGE = timedelta(minutes=5)
_FETCH_TIMEOUT = 5
_SOURCE = re.compile(r"https://q1?\.qlogo\.cn/g\?b=qq&nk=([1-9][0-9]{0,19})&s=100")
_GROUP_SOURCE = "https://p.qlogo.cn/gh/{group}/{group}/640"
type AvatarKey = tuple[ConversationKey, str | None]


@dataclass(frozen=True)
class _CachedAvatar:
    expires: datetime
    media: Avatar | None


class QQAvatars:
    """用会话级、有界、短期内存缓存复用成员及群头像。"""

    def __init__(
        self,
        desktop: QQDesktop,
        clock: Clock,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._desktop = desktop
        self._clock = clock
        self._transport = transport
        self._cache: OrderedDict[AvatarKey, _CachedAvatar] = OrderedDict()
        self._lookup = asyncio.Lock()

    async def read(self, row: InboxMessage, authorized: Callable[[], bool]) -> Avatar | None:
        """读取绑定到当前账号和会话中可证实的发件人头像。"""
        key = row.conversation
        sender = account_id(row.perception.sender_id)
        if not authorized() or sender is None or row.direction == "notice":
            return None
        if key.kind == "private" and sender not in {key.account_id, key.recipient_id}:
            return None
        try:
            socket = self._desktop.ready(key)
            async with self._lookup:
                if not self._current(key, socket, authorized):
                    return None
                cache_key = key, sender
                cached = self._cached(cache_key)
                if cached is not None:
                    return cached.media
                source = await self._desktop.avatar_source(socket, row, sender, authorized)
                if not self._current(key, socket, authorized):
                    return None
                match = _SOURCE.fullmatch(source) if source is not None else None
                media = (
                    await self._fetch(match[0])
                    if match is not None and match[1] == sender
                    else None
                )
                if not self._current(key, socket, authorized):
                    return None
                self._remember(cache_key, media)
                return media
        except DesktopError:
            return None

    async def read_group(
        self, key: ConversationKey, authorized: Callable[[], bool]
    ) -> Avatar | None:
        """用已授权的数字群号构造固定 QQ 来源，跨网页复用缓存。"""
        group = account_id(key.recipient_id)
        if key.platform != "qq" or key.kind != "group" or key.temporary_group_id or group is None:
            return None
        async with self._lookup:
            if not authorized():
                return None
            cache_key = key, None
            cached = self._cached(cache_key)
            if cached is not None:
                return cached.media
            media = await self._fetch(_GROUP_SOURCE.format(group=group))
            if not authorized():
                return None
            self._remember(cache_key, media)
            return media

    def _cached(self, key: AvatarKey) -> _CachedAvatar | None:
        cached = self._cache.get(key)
        if cached is None or cached.expires <= self._clock.now():
            return None
        self._cache.move_to_end(key)
        return cached

    def _remember(self, key: AvatarKey, media: Avatar | None) -> None:
        self._cache[key] = _CachedAvatar(self._clock.now() + _CACHE_AGE, media)
        self._cache.move_to_end(key)
        if len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)

    def _current(
        self,
        key: ConversationKey,
        socket: ClientConnection,
        authorized: Callable[[], bool],
    ) -> bool:
        return authorized() and self._desktop.ready(key) is socket

    async def _fetch(self, source: str) -> Avatar | None:
        try:
            async with (
                asyncio.timeout(_FETCH_TIMEOUT),
                httpx.AsyncClient(
                    follow_redirects=False,
                    trust_env=False,
                    transport=self._transport,
                    headers={
                        "Accept": "image/png,image/jpeg,image/gif,image/webp",
                        "Accept-Encoding": "identity",
                    },
                ) as client,
                client.stream("GET", source) as response,
            ):
                if response.status_code != 200 or response.headers.get("Content-Encoding"):
                    return None
                data = bytearray()
                async for chunk in response.aiter_raw():
                    if len(chunk) > _MAX_BYTES - len(data):
                        return None
                    data.extend(chunk)
                mime = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                if _has_signature(data, mime):
                    return bytes(data), mime
        except (httpx.HTTPError, TimeoutError):
            return None
        return None


def _has_signature(data: bytearray, mime: str) -> bool:
    match mime:
        case "image/png":
            return data.startswith(b"\x89PNG\r\n\x1a\n")
        case "image/jpeg":
            return data.startswith(b"\xff\xd8\xff")
        case "image/gif":
            return data.startswith((b"GIF87a", b"GIF89a"))
        case "image/webp":
            return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
        case _:
            return False
