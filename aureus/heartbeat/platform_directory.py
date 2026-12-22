"""D340 全平台会话目录、未读角标及精确导航地址。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from aureus.heartbeat.inbox_store import ConversationKey, InboxStore

logger = logging.getLogger(__name__)
type ConversationKind = Literal["group", "private"]
type DirectoryReader = Callable[[], Awaitable[list[tuple[str, str]]]]


class DirectoryUnavailableError(RuntimeError):
    """无法取得平台的实时名单。"""


@dataclass(frozen=True)
class PlatformConversationEntry:
    """保留完整内部路由和可供 Planner 阅读的收件箱摘要。"""

    key: ConversationKey
    display_name: str
    unread_count: int = 0
    has_mention_or_special: bool = False
    last_message_preview: str | None = None
    last_timestamp: datetime | None = None
    conversation_affinity: int | None = None

    def to_tool_entry(self) -> dict[str, object]:
        """提供可导航地址和简短收件箱信息。"""
        entry: dict[str, object] = {
            "platform": self.key.platform,
            "kind": "private" if self.key.kind == "local" else self.key.kind,
            "recipient_id": self.key.recipient_id,
            "display_name": self.display_name,
            "unread_count": self.unread_count,
            "has_mention_or_special": self.has_mention_or_special,
            "last_message_preview": self.last_message_preview,
            "last_timestamp": self.last_timestamp.isoformat() if self.last_timestamp else None,
            "temporary_group_id": self.key.temporary_group_id,
        }
        if self.conversation_affinity is not None:
            entry["conversation_affinity"] = self.conversation_affinity
        return entry


@dataclass(frozen=True)
class ConversationDirectory:
    """合并名单及可读的实时来源状态。"""

    entries: tuple[PlatformConversationEntry, ...]
    notices: tuple[str, ...] = ()


@dataclass(frozen=True)
class UnreadPlatform:
    """按平台聚合的未读角标。"""

    platform: str
    unread_total: int
    groups: int
    private: int
    priority: tuple[str, ...]


@dataclass(frozen=True)
class _Platform:
    account_id: str
    readers: dict[ConversationKind, DirectoryReader]


class PlatformDirectory:
    """实时名单补足零未读会话，未读读数始终来自本地收件记录。"""

    def __init__(
        self,
        inbox: InboxStore | None,
        allows: Callable[[ConversationKey], bool],
        special_accounts: Callable[[], Iterable[tuple[str, str]]],
        local: Callable[[], Awaitable[PlatformConversationEntry | None]],
        *,
        conversation_affinity_enabled: bool = True,
    ) -> None:
        self._inbox = inbox
        self._allows = allows
        self._special_accounts = special_accounts
        self._local = local
        self._conversation_affinity_enabled = conversation_affinity_enabled
        self._platforms: dict[str, _Platform] = {}
        self._rosters: dict[str, tuple[dict[ConversationKey, str], tuple[str, ...]]] = {}

    def register(
        self,
        platform: str,
        account_id: str,
        readers: dict[ConversationKind, DirectoryReader],
    ) -> None:
        """登记当前接入账号的名单读取器。"""
        self._platforms[platform] = _Platform(account_id, readers)
        self._rosters.pop(platform, None)

    def _read_inbox(
        self,
        special_accounts: tuple[tuple[str, str], ...],
        include_affinity: bool,
    ) -> dict[ConversationKey, PlatformConversationEntry]:
        if self._inbox is None:
            return {}
        rows = self._inbox.list_conversations(
            include_preview=True, include_affinity=include_affinity
        )
        priority = {
            key
            for key, *_ in self._inbox.attention_queries.list_mention_conversations(
                limit=-1, special_accounts=special_accounts
            )
        }
        return {
            row.key: PlatformConversationEntry(
                row.key,
                row.name or row.key.recipient_id,
                row.unread_count,
                row.key in priority and row.unread_count > 0,
                row.last_message_preview,
                row.last_timestamp,
                row.conversation_affinity if include_affinity else None,
            )
            for row in rows
        }

    async def local_entries(
        self, *, include_affinity: bool = False
    ) -> dict[ConversationKey, PlatformConversationEntry]:
        """读收件箱和本地网页来源，网络名单不会阻塞未读角标。"""
        entries = await asyncio.to_thread(
            self._read_inbox, tuple(self._special_accounts()), include_affinity
        )
        if (local := await self._local()) is not None:
            entries[local.key] = local
        return {key: entry for key, entry in entries.items() if self.includes(key)}

    def includes(self, key: ConversationKey) -> bool:
        """Keep the same account and route checks for summaries and wake-up."""
        return self._allows(key) and (
            key.kind == "local"
            or (
                (provider := self._platforms.get(key.platform)) is not None
                and provider.account_id == key.account_id
            )
        )

    async def list_platform_conversations(
        self, platform: str, *, read_roster: bool = True
    ) -> ConversationDirectory:
        """合并实时名单与收件箱。名单失败时保留已有会话并说明来源。"""
        include_affinity = platform == "qq" and self._conversation_affinity_enabled
        entries = {
            key: entry
            for key, entry in (await self.local_entries(include_affinity=include_affinity)).items()
            if key.platform == platform
        }
        roster: dict[ConversationKey, str] = {}
        notices: list[str] = []
        if read_roster and (provider := self._platforms.get(platform)) is not None:
            for kind, read in provider.readers.items():
                try:
                    names = await read()
                except DirectoryUnavailableError as error:
                    label = "群" if kind == "group" else "好友"
                    notices.append(f"实时{label}列表暂不可用，仅展示已知收件箱会话")
                    logger.warning("%s %s 名单读取失败：%s", platform, kind, error)
                    continue
                for identifier, name in names:
                    key = ConversationKey(platform, provider.account_id, kind, identifier)
                    roster[key] = name
            self._rosters[platform] = roster, tuple(notices)
        roster, saved_notices = self._rosters.get(platform, ({}, ()))
        for key, name in roster.items():
            if key in entries:
                if name:
                    entries[key] = replace(entries[key], display_name=name)
            else:
                entries[key] = PlatformConversationEntry(
                    key,
                    name or key.recipient_id,
                    conversation_affinity=0 if include_affinity else None,
                )
        epoch = datetime.min.replace(tzinfo=UTC)
        ordered = [entry for entry in entries.values() if self._allows(entry.key)]
        ordered.sort(key=lambda entry: (entry.display_name.casefold(), entry.key.parameters()))
        ordered.sort(
            key=lambda entry: (
                entry.has_mention_or_special,
                entry.unread_count > 0,
                entry.conversation_affinity or 0,
                entry.last_timestamp or epoch,
            ),
            reverse=True,
        )
        return ConversationDirectory(tuple(ordered), saved_notices)

    async def unread_overview(
        self,
        exclude: ConversationKey | None = None,
    ) -> tuple[UnreadPlatform, ...]:
        """按平台、会话类型统计未读，排除当前会话的完整路由。"""
        groups: dict[str, list[PlatformConversationEntry]] = {
            platform: [] for platform in self._platforms
        }
        for key, entry in (await self.local_entries()).items():
            same_platform = groups.setdefault(key.platform, [])
            if key != exclude and entry.unread_count:
                same_platform.append(entry)
        return tuple(
            UnreadPlatform(
                platform,
                sum(entry.unread_count for entry in entries),
                sum(entry.key.kind == "group" for entry in entries),
                sum(entry.key.kind != "group" for entry in entries),
                tuple(entry.display_name for entry in entries if entry.has_mention_or_special),
            )
            for platform, entries in groups.items()
        )
