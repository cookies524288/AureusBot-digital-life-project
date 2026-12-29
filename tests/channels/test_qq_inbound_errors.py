"""用回环 OneBot 验证单条入站事件的数据库错误边界（D154）。"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from websockets.asyncio.server import ServerConnection, serve

from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import ManualClock, QQConfig
from aureus.heartbeat import MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from tests.channels.test_qq_inbox import Receiver
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, FakeOneBot, event

KEY = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))


@asynccontextmanager
async def connection(
    store: InboxStore, social: Callable[[Perception], None] | None = None
) -> AsyncIterator[tuple[QQChannel, FakeOneBot, ServerConnection, asyncio.Queue[InboxMessage]]]:
    peer = FakeOneBot()
    messages: asyncio.Queue[InboxMessage] = asyncio.Queue()
    async with asyncio.timeout(5), serve(peer.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(account_id=str(ACCOUNT), endpoint=f"ws://127.0.0.1:{port}")
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda _: False,
            inbox_store=store,
            callbacks=QQHeartbeatCallbacks(
                on_inbox_message=messages.put_nowait,
                on_social_notice=social,
            ),
        ) as channel:
            yield channel, peer, await peer.connections.get(), messages


@pytest.fixture
def inbox(tmp_path: Path) -> InboxStore:
    return InboxStore(tmp_path / "inbox.db", ManualClock(datetime(2026, 11, 23, tzinfo=UTC)))


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_inbox_write_failure_does_not_mark_seen(
    inbox: InboxStore, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    attempted = asyncio.Event()

    def busy(*args: Any, **kwargs: Any) -> None:
        attempted.set()
        raise sqlite3.OperationalError("database is locked")

    message = event(31, 2200, "合成正文", group=GROUP)
    async with connection(inbox) as (channel, peer, remote, messages):
        with monkeypatch.context() as patch:
            patch.setattr(inbox, "add", busy)
            await peer.send(remote, **message)
            await attempted.wait()
        assert (KEY, "31") not in channel._seen and not inbox.list_unread(KEY) and messages.empty()
        assert "database is locked" in caplog.text and "合成正文" not in caplog.text
        await peer.send(remote, **message)
        await peer.send(remote, **message)
        await peer.send(remote, **event(32, 2200, "下一条", group=GROUP))
        assert [(await messages.get()).perception.content for _ in range(2)] == [
            "合成正文",
            "下一条",
        ]
        assert len(inbox.list_unread(KEY)) == 2 and (KEY, "31") in channel._seen
        assert len(peer.handshakes) == 1


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_recall_notice_sqlite_error_keeps_reader_alive(
    inbox: InboxStore, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fail = Mock(side_effect=sqlite3.OperationalError("attempt to write a readonly database"))
    monkeypatch.setattr(inbox, "mark_recalled", fail)
    async with connection(inbox) as (_, peer, remote, messages):
        await peer.send(
            remote,
            post_type="notice",
            notice_type="group_recall",
            self_id=ACCOUNT,
            group_id=GROUP,
            user_id=2200,
            operator_id=2200,
            message_id=18,
        )
        await peer.send(remote, **event(31, 2200, "下一条", group=GROUP))
        assert (await messages.get()).perception.content == "下一条" and len(peer.handshakes) == 1
        fail.assert_called_once_with(KEY, "18")
        assert "recall 通知处理失败" in caplog.text and "readonly database" in caplog.text


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.parametrize("kind", ["reaction", "poke"])
async def test_reaction_notice_timeline_error_does_not_close_transport(
    inbox: InboxStore, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    inbox.add_delivered(
        Perception(
            "qq",
            str(ACCOUNT),
            "合成原件",
            VisibilityScope.GROUP,
            TrustLevel.UNVERIFIED,
            route=MessageRoute(str(ACCOUNT), "group", str(GROUP), "18"),
        ),
        sender_name="自己",
    )
    fail = Mock(side_effect=sqlite3.OperationalError("database is locked"))
    fields = (
        dict(
            notice_type="group_msg_emoji_like",
            sub_type="add",
            message_id=18,
            likes=[{"emoji_id": "66", "count": 1}],
        )
        if kind == "reaction"
        else dict(notice_type="notify", sub_type="poke", target_id=ACCOUNT)
    )
    async with connection(inbox, fail) as (_, peer, remote, messages):
        await peer.send(
            remote, post_type="notice", self_id=ACCOUNT, group_id=GROUP, user_id=2200, **fields
        )
        await peer.send(remote, **event(31, 2200, "下一条", group=GROUP))
        notice = await messages.get()
        assert notice.direction == "notice" and notice.perception.components[0].kind == kind
        assert (await messages.get()).perception.content == "下一条" and len(peer.handshakes) == 1
        fail.assert_called_once()
        assert f"{kind} 通知回调失败" in caplog.text and "database is locked" in caplog.text
