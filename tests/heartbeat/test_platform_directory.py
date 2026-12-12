"""全平台会话目录合并实时名单与本地原件（D340）。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.platform_directory import (
    DirectoryUnavailableError,
    PlatformConversationEntry,
    PlatformDirectory,
)
from aureus.timeline import VisibilityScope


@pytest.mark.asyncio
async def test_directory_keeps_private_previews_priority_and_zero_unread(
    tmp_path: Path,
) -> None:
    clock = ManualClock(datetime(2026, 12, 7, tzinfo=UTC))
    store = InboxStore(tmp_path / "inbox.db", clock)

    def add(kind: str, recipient: str, text: str, *, mentioned: bool = False) -> None:
        assert (
            store.add(
                Perception(
                    "qq",
                    recipient,
                    text,
                    VisibilityScope.GROUP if kind == "group" else VisibilityScope.PRIVATE,
                    TrustLevel.VERIFIED_CONTACT,
                    MessageRoute("bot", kind, recipient, recipient),
                    mentioned=mentioned,
                )
            )
            is not None
        )
        clock.advance(timedelta(seconds=1))

    add("group", "mention", "群里提及", mentioned=True)
    add("private", "special", "特别关心私聊")
    add("private", "friend", "普通私聊正文")
    add("group", "muted", "禁用会话")

    async def local() -> PlatformConversationEntry | None:
        return None

    async def groups() -> list[tuple[str, str]]:
        return [("mention", "实时群名"), ("unread-zero-group", "Beta"), ("muted", "禁用")]

    async def friends() -> list[tuple[str, str]]:
        return [("friend", "好友备注"), ("unread-zero-private", "Alpha")]

    directory = PlatformDirectory(
        store, lambda key: key.recipient_id != "muted", lambda: (("qq", "special"),), local
    )
    directory.register("qq", "bot", {"group": groups, "private": friends})
    merged = await directory.list_platform_conversations("qq")
    assert merged.notices == ()
    assert [entry.key.recipient_id for entry in merged.entries] == [
        "special",
        "mention",
        "friend",
        "unread-zero-private",
        "unread-zero-group",
    ]
    assert [entry.unread_count for entry in merged.entries] == [1, 1, 1, 0, 0]
    assert [entry.display_name for entry in merged.entries[1:3]] == ["实时群名", "好友备注"]
    assert merged.entries[0].last_message_preview == "特别关心私聊"
    assert merged.entries[2].last_message_preview == "普通私聊正文"
    assert all(row.last_message_preview is None for row in store.list_conversations())
    assert all(row.key.kind == "group" for row in store.list_conversations(visible_to_user=True))

    async def unavailable() -> list[tuple[str, str]]:
        raise DirectoryUnavailableError("合成请求失败")

    directory.register("qq", "bot", {"group": groups, "private": unavailable})
    partial = await directory.list_platform_conversations("qq")
    assert partial.notices == ("实时好友列表暂不可用，仅展示已知收件箱会话",)
    assert [row.key for row in partial.entries if row.key.kind == "private"] == [
        ConversationKey("qq", "bot", "private", "special"),
        ConversationKey("qq", "bot", "private", "friend"),
    ]
