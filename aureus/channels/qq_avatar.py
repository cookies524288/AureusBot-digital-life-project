"""读取已授权的 QQ 头像；浏览器不接触上游 URL。"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Lock
from weakref import WeakValueDictionary

import httpx

from aureus.common import Clock
from aureus.common.image_signatures import image_mime
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage

from .onebot import account_id
from .qq_avatar_store import MAX_AVATAR_BYTES, AvatarEntry, AvatarStore
from .qq_desktop import DesktopError, QQDesktop

Avatar = tuple[bytes, str]
_FETCH_TIMEOUT = 5
_SOURCE = re.compile(r"https://q1?\.qlogo\.cn/g\?b=qq&nk=([1-9][0-9]{0,19})&s=100")
_GROUP_SOURCE = "https://p.qlogo.cn/gh/{group}/{group}/640"


class QQAvatars:
    """按完整会话和目标缓存获准读取的 QQ 头像。"""

    def __init__(
        self,
        desktop: QQDesktop,
        clock: Clock,
        directory: Path,
        *,
        cache_hours: int,
        negative_seconds: int,
        retention_days: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._desktop = desktop
        self._clock = clock
        self._transport = transport
        self._store = AvatarStore(directory)
        self._ttl = timedelta(hours=cache_hours)
        self._negative_ttl = timedelta(seconds=negative_seconds)
        self._retention = timedelta(days=retention_days)
        self._next_cleanup: datetime | None = None
        self._disk_lock = Lock()
        self._lookups: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def read(self, row: InboxMessage, authorized: Callable[[], bool]) -> Avatar | None:
        """按消息归属确认成员；有效的本地头像无需连接 QQ。"""
        key = row.conversation
        sender = account_id(row.perception.sender_id)
        if key.platform != "qq" or sender is None or row.direction == "notice":
            return None
        if key.kind == "private" and sender not in {key.account_id, key.recipient_id}:
            return None

        async def fetch() -> Avatar | None:
            socket = self._desktop.ready(key)
            source = await self._desktop.avatar_source(socket, row, sender, authorized)
            if not authorized() or self._desktop.ready(key) is not socket:
                return None
            match = _SOURCE.fullmatch(source) if source is not None else None
            if match is None or match[1] != sender:
                return None
            media = await self._fetch(match[0])
            return media if self._desktop.ready(key) is socket else None

        try:
            self._desktop.check_scope(key)
        except DesktopError:
            return None
        return await self._read(key, "user", sender, authorized, fetch)

    async def read_group(
        self, key: ConversationKey, authorized: Callable[[], bool]
    ) -> Avatar | None:
        """按 QQ 固定群头像来源刷新。"""
        group = account_id(key.recipient_id)
        if key.platform != "qq" or key.kind != "group" or key.temporary_group_id or group is None:
            return None
        return await self._read(
            key, "group", group, authorized, lambda: self._fetch(_GROUP_SOURCE.format(group=group))
        )

    async def _read(
        self,
        key: ConversationKey,
        kind: str,
        target: str,
        authorized: Callable[[], bool],
        fetch: Callable[[], Awaitable[Avatar | None]],
    ) -> Avatar | None:
        digest = sha256(json.dumps([*key.parameters(), kind, target]).encode()).hexdigest()
        # 等待者和持有者都持有强引用；最后一个请求退出后键自动释放。
        lock = self._lookups.setdefault(digest, asyncio.Lock())
        async with lock:
            if not authorized():
                return None
            now = self._clock.now()
            entry = await asyncio.to_thread(self._read_cache, digest, now)
            if not authorized():
                return None
            if entry is not None and now < entry.expires:
                return entry.media
            try:
                media = await fetch()
            except DesktopError as error:
                if error.status not in (502, 503):
                    return None
                return entry.media if entry and authorized() else None
            except (httpx.TransportError, TimeoutError):
                return entry.media if entry and authorized() else None
            if not authorized():
                return None
            expires = self._clock.now() + (self._ttl if media else self._negative_ttl)
            await asyncio.to_thread(self._write_cache, digest, AvatarEntry(expires, media))
            return media if authorized() else None

    def _read_cache(self, digest: str, now: datetime) -> AvatarEntry | None:
        with self._disk_lock:
            if self._retention and (self._next_cleanup is None or now >= self._next_cleanup):
                self._store.prune(now, self._retention)
                self._next_cleanup = now + timedelta(days=1)
            return self._store.read(digest)

    def _write_cache(self, digest: str, entry: AvatarEntry) -> None:
        # prune 会先读过期时间再删除文件，期间不能发布同键的新版本。
        with self._disk_lock:
            self._store.write(digest, entry)

    async def _fetch(self, source: str) -> Avatar | None:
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
            if response.status_code >= 500 or response.status_code == 429:
                raise DesktopError(503, "QQ 头像服务暂不可用。")
            if response.status_code != 200 or response.headers.get("Content-Encoding"):
                return None
            data = bytearray()
            async for chunk in response.aiter_raw():
                if len(chunk) > MAX_AVATAR_BYTES - len(data):
                    return None
                data.extend(chunk)
            mime = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
            if mime and image_mime(bytes(data)) == mime:
                return bytes(data), mime
        return None
