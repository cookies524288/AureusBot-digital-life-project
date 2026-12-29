"""QQ 入站收件箱的持久化、范围与名称。"""

import asyncio
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection
from threading import Event, current_thread
from unittest.mock import AsyncMock

import pytest
from websockets.asyncio.server import serve

from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import AureusPaths, ManualClock, QQConfig
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
    write_transaction,
)
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.core.runtime import open_core
from aureus.heartbeat import (
    EVENT_MESSAGE,
    MessageKind,
    MessageRoute,
    OutgoingMessage,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.live import TOPIC_INBOX, LiveEvent
from aureus.timeline import TimelineQuery
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, IDENTITY, FakeOneBot, event

pytestmark = pytest.mark.qq_integration


class Receiver:
    def submit(self, perception: Perception) -> bool:
        pytest.fail("持久化收件时，通道没有直接提交到旧心跳收件队列")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["resolve", "clear", "recall", "disconnect", "revoke"])
async def test_cl02_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    path = tmp_path / "order.db"
    store = InboxStore(path, clock)
    admitted: list[InboxMessage] = []
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        Receiver(),
        lambda _: False,
        inbox_store=store,
        clock=clock,
        callbacks=QQHeartbeatCallbacks(
            on_inbox_message=admitted.append,
            bot_names=lambda: ("小测",),
        ),
    )
    started, release = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(channel._transport, "socket", object())
    calls: list[str] = []

    async def fetch(socket: object, action: str, params: dict[str, str]) -> dict[str, object]:
        assert action == "get_forward_msg"
        calls.append(params["id"])
        started.set()
        await release.wait()
        return {"messages": [{"nickname": "甲", "content": "小测你好呀" + "后续" * 5000}]}

    monkeypatch.setattr(channel._transport, "call", fetch)
    card = {"type": "forward", "data": {"id": "same"}}
    outer = {"type": "text", "data": {"text": "看看这个"}}
    payload = event(31, 2200, "", group=GROUP, group_name="测试", message=[card, outer, card])
    await channel._receive(payload)
    await asyncio.wait_for(started.wait(), 3)
    await channel._receive(payload)
    await channel._receive(event(32, 2200, "怎么看", group=GROUP))
    first, second = admitted
    assert first.id < second.id and first.perception.content == "[合并转发] …看看这个[合并转发] …"
    key = first.conversation
    if case == "clear":
        with write_transaction(path, operation="test.clear") as database:
            assert store.archive_chat_window(database, key, second.id, 1) == {first.id}
    if case == "recall":
        store.mark_recalled(key, "31")
    if case == "disconnect":
        monkeypatch.setattr(channel._transport, "socket", object())
    if case == "revoke":
        monkeypatch.setattr(channel, "_allows_route", lambda _: False)
    release.set()
    await asyncio.gather(*channel._fetching.values())
    assert calls == ["same"] and admitted == [first, second]
    latest = store.find_platform_message(key, "31")
    if case in {"clear", "recall"}:
        assert latest is None
        return
    assert latest and latest.id == first.id and latest.status == "unread"
    assert not latest.perception.mentioned
    if case == "resolve":
        assert latest.perception.content == "[合并转发] 小测你好呀…看看这个[合并转发] 小测你好呀…"
    else:
        assert latest == first


@pytest.mark.asyncio
async def test_close_settles_forward_and_group_lookups_before_disconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = InboxStore(tmp_path / "pending.db", clock)
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        Receiver(),
        lambda _: False,
        inbox_store=store,
        clock=clock,
    )
    waiting = {"get_forward_msg": asyncio.Event(), "get_group_info": asyncio.Event()}
    stopped: list[str] = []

    async def hold(name: str) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(name)

    async def lookup(socket: object, action: str, params: dict[str, str]) -> dict[str, object]:
        waiting[action].set()
        await hold(action)
        pytest.fail("Expected cancellation")

    monkeypatch.setattr(channel._transport, "run", lambda: hold("connection"))
    monkeypatch.setattr(channel._transport, "socket", object())
    monkeypatch.setattr(channel._transport, "call", lookup)
    async with asyncio.timeout(3), channel:
        card = {"type": "forward", "data": {"id": "pending"}}
        await channel._receive(event(31, 2200, "", group=GROUP, message=[card]))
        await asyncio.gather(*(started.wait() for started in waiting.values()))
        assert len(channel._fetching) == len(channel._group_lookups) == 1
    assert set(stopped[:-1]) == waiting.keys() and stopped[-1] == "connection"
    assert not channel._fetching and not channel._group_lookups


@pytest.mark.asyncio
async def test_cl02_manual_fourth_card_does_not_reopen_the_other_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = InboxStore(tmp_path / "cards.db", clock)
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        Receiver(),
        lambda _: True,
        inbox_store=store,
        clock=clock,
    )
    monkeypatch.setattr(channel._transport, "socket", object())
    calls: list[str] = []

    async def fetch(socket: object, action: str, params: dict[str, str]) -> dict[str, object]:
        calls.append(params["id"])
        return {"messages": [{"nickname": "甲", "message": params["id"] + "完整内容"}]}

    monkeypatch.setattr(channel._transport, "call", fetch)
    cards = [{"type": "forward", "data": {"id": str(i)}} for i in range(1, 6)]
    await channel._receive(event(33, 2200, "", message=cards))
    await asyncio.gather(*channel._fetching.values())
    assert calls == ["1", "2", "3"]
    key = ConversationKey("qq", str(ACCOUNT), "private", "2200")
    row = store.find_platform_message(key, "33")
    assert row is not None
    await channel.read_merged_forward(row, 3)
    assert calls == ["1", "2", "3", "4"]
    updated = store.find_platform_message(key, "33")
    assert updated and updated.id == row.id
    assert updated.perception.content.endswith("[合并转发] 4完整内容…[合并转发] …")
    assert updated.perception.components[3].text == "甲：4完整内容"


@pytest.mark.asyncio
@pytest.mark.parametrize("pause", ["before_write", "after_write", "refresh"])
async def test_delayed_group_lookup_cannot_replace_a_newer_group_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pause: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    path = tmp_path / "names.db"
    store = InboxStore(path, clock)
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        Receiver(),
        lambda _: False,
        inbox_store=store,
        clock=clock,
    )
    key = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
    store.add(
        Perception(
            "qq",
            "2200",
            "旧消息",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            MessageRoute(str(ACCOUNT), "group", str(GROUP), "old"),
        ),
        conversation_name="旧群名",
    )
    monkeypatch.setattr(channel._transport, "socket", object())
    lookup = AsyncMock(return_value={"group_name": "查询结果"})
    monkeypatch.setattr(channel._transport, "call", lookup)
    loop = asyncio.get_running_loop()
    reached = asyncio.Event()
    release = Event()
    rename = store.rename

    def wait_for_input() -> None:
        loop.call_soon_threadsafe(reached.set)
        assert release.wait(timeout=5)

    def delayed(
        conversation: ConversationKey, name: str, *, current: Callable[[], bool] | None = None
    ) -> None:
        if pause == "before_write":
            wait_for_input()
        rename(conversation, name, current=current)
        if pause == "after_write":
            wait_for_input()

    monkeypatch.setattr(store, "rename", delayed)
    await channel._receive(event(1, 2200, "触发群名查询", group=GROUP))
    pending = channel._group_lookups[str(GROUP)]
    try:
        if pause != "refresh":
            await asyncio.wait_for(reached.wait(), timeout=5)
            await channel._receive(event(2, 2200, "新消息", group=GROUP, group_name="新群名"))
    finally:
        release.set()
        await pending
    expected = "查询结果" if pause == "refresh" else "新群名"
    assert store.list_messages(key)[-1].conversation_name == expected
    assert channel._group_names[str(GROUP)] == expected
    await channel._receive(event(3, 2200, "无群名的后续消息", group=GROUP))
    reopened = InboxStore(path, clock)
    assert reopened.list_messages(key)[-1].conversation_name == expected
    lookup.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "recipient", "scope"),
    [
        ("private", "2100", VisibilityScope.USER_ONLY),
        ("private", "2101", VisibilityScope.PRIVATE),
        ("group", str(GROUP), VisibilityScope.GROUP),
    ],
)
async def test_desktop_archives_visibility(tmp_path, monkeypatch, kind, recipient, scope) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = InboxStore(tmp_path / "visibility.db", clock)
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        Receiver(),
        lambda account: account == "2100",
        inbox_store=store,
        clock=clock,
    )
    monkeypatch.setattr(channel._transport, "socket", object())
    monkeypatch.setattr(channel._transport, "call", AsyncMock(return_value={"message_id": 100}))
    key = ConversationKey("qq", str(ACCOUNT), kind, recipient)
    receipt = await channel.desktop.send_text(key, "合成发送", None, None, lambda: None)
    archived = store.find_platform_message(key, receipt)
    assert archived is not None and archived.perception.visibility is scope


@pytest.mark.asyncio
async def test_assembled_qq_inbox_queues_commit_before_notification_and_timeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(
        IDENTITY.replace(
            b"[persona]", b'accounts = [{ platform = "qq", id = "2100" }]\n\n[persona]'
        )
    )
    paths.runtime_config_file.write_text(
        f'[qq]\nenabled = true\naccount_id = "{ACCOUNT}"\nallowed_group_id = "{GROUP}"\n'
        'endpoint = "ws://127.0.0.1:1"\n',
        encoding="utf-8",
    )
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    key = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
    first = event(31, 2100, "合成甲", group=GROUP)
    second = event(32, 2100, "合成乙", group=GROUP)
    notifications: list[int] = []
    writes: list[tuple[str, str]] = []
    priorities: list[WritePriority] = []
    query = TimelineQuery(event_type=EVENT_MESSAGE)
    original_submit = DatabaseWriteQueue.submit

    def submit[Result](
        queue: DatabaseWriteQueue,
        operation: str,
        priority: WritePriority,
        change: Callable[[Connection], Result],
        *,
        after_commit: Callable[[Result], None] | None = None,
    ) -> Future[Result]:
        if operation == "inbox.add":
            priorities.append(priority)
        return original_submit(queue, operation, priority, change, after_commit=after_commit)

    monkeypatch.setattr(DatabaseWriteQueue, "submit", submit)

    def observe(timing: WriteTiming) -> None:
        if timing.operation == "inbox.add":
            writes.append((current_thread().name, timing.result))

    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
        assert core.qq is not None and core.inbox_store is not None
        store = core.inbox_store
        assert core.qq.allows_inbox_conversation(key)
        assert core.heartbeat._platform_inbox is not None
        assert core.heartbeat._platform_inbox.allows(key)

        def notify(update: LiveEvent) -> None:
            if update.topic == TOPIC_INBOX:
                identifier = update.data["id"]
                assert isinstance(identifier, int)
                assert store.get_visible_message(key, identifier) is not None
                notifications.append(identifier)

        core.heartbeat.wake_up()
        core.heartbeat.live_events.resume()
        core.heartbeat.live_events.subscribe(notify)
        add_write_timing_observer(observe)
        try:
            await core.qq._receive(first)
            await core.qq._receive(first)
            await core.qq._receive(second)
            assert len(store.list_messages(key)) == 2
            assert writes == [("aureus-db-writes", "committed")] * 2
            assert priorities == [WritePriority.FOREGROUND] * 2
            assert notifications == [1, 2]
            assert writes == [("aureus-db-writes", "committed")] * 2
            assert core.timeline.query(query) == []
            await core.heartbeat.beat()
            assert core.timeline.query(query) == []
            assert [
                (message.id, message.perception.content, message.perception.source_message_id)
                for message in reversed(store.list_messages(key))
            ] == [(1, "合成甲", f"{ACCOUNT}:31"), (2, "合成乙", f"{ACCOUNT}:32")]
        finally:
            remove_write_timing_observer(observe)
            await core.heartbeat.shut_down()

    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as reopened:
        assert reopened.qq is not None and reopened.inbox_store is not None
        duplicate_notifications: list[int] = []
        reopened.heartbeat.wake_up()
        reopened.heartbeat.live_events.resume()
        reopened.heartbeat.live_events.subscribe(
            lambda update: (
                duplicate_notifications.append(update.data["id"])
                if update.topic == TOPIC_INBOX and isinstance(update.data["id"], int)
                else None
            )
        )
        await reopened.qq._receive(first)
        assert duplicate_notifications == []
        assert len(reopened.inbox_store.list_messages(key)) == 2
        assert reopened.timeline.query(query) == []


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_qq_persists_allowed_conversations_before_notifying(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    path = tmp_path / "aureus.db"
    inbox = InboxStore(path, clock)
    notified: asyncio.Queue[InboxMessage] = asyncio.Queue()
    fake = FakeOneBot()
    async with asyncio.timeout(5), serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(
            enabled=True,
            account_id=str(ACCOUNT),
            allowed_group_id=str(GROUP),
            endpoint=f"ws://127.0.0.1:{port}/onebot",
        )
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda account: account == "2100",
            inbox_store=inbox,
            callbacks=QQHeartbeatCallbacks(on_inbox_message=notified.put_nowait),
        ):
            remote = await fake.connections.get()
            group = event(31, 2200, "群消息", group=GROUP, sender={"card": "群内昵称"})
            await fake.send(remote, **event(32, 2200, "范围外", group=GROUP + 1))
            await fake.send(remote, **event(33, 2200, "范围外私聊"))
            await fake.send(remote, **group)
            await fake.send(remote, **group)
            await fake.send(remote, **event(34, 2100, "私聊", sender={"nickname": "测试用户"}))
            first = await notified.get()
            direct = await notified.get()
            while inbox.list_messages(first.conversation)[0].conversation_name != "合成群":
                await asyncio.sleep(0.01)
            assert notified.empty()
    assert first.sender_name == "群内昵称"
    assert first.timestamp == datetime.fromtimestamp(1_795_360_000, UTC)
    assert direct.perception.trust is TrustLevel.VERIFIED_USER
    assert direct.perception.visibility is VisibilityScope.USER_ONLY
    assert direct.conversation_name == "测试用户"
    reopened = InboxStore(path, clock)
    assert [item.last_message_id for item in reopened.list_conversations()] == [direct.id, first.id]
    assert reopened.add(first.perception) is None
    assert reopened.list_messages(first.conversation)[0].conversation_name == "合成群"
    assert reopened.attention_queries.list_priority_unread(direct.conversation, ("2100",)) == [
        direct
    ]
    reopened.mark_read([direct.id])
    assert InboxStore(path, clock).list_unread(direct.conversation) == []
    assert reopened.list_unread(first.conversation)[0].id == first.id
    assert reopened.list_messages(first.conversation, before_id=first.id) == []
    other = ConversationKey("qq", "9999", "group", str(GROUP))
    assert reopened.list_messages(other) == []


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_qq_marks_name_mentions_before_saving(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    path = tmp_path / "aureus.db"
    store = InboxStore(path, clock)
    notified: asyncio.Queue[InboxMessage] = asyncio.Queue()
    fake = FakeOneBot()
    async with asyncio.timeout(5), serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(
            enabled=True,
            account_id=str(ACCOUNT),
            endpoint=f"ws://127.0.0.1:{port}/onebot",
        )
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda account: account == "2100",
            inbox_store=store,
            callbacks=QQHeartbeatCallbacks(
                on_inbox_message=notified.put_nowait,
                bot_names=lambda: ("Aureus Test", "小A"),
            ),
        ):
            remote = await fake.connections.get()
            await fake.send(remote, **event(41, 2200, "Aureus Test 在吗", group=GROUP))
            await fake.send(remote, **event(42, 2200, "小A 你好", group=GROUP))
            await fake.send(remote, **event(43, 2200, "普通消息", group=GROUP))
            await fake.send(
                remote,
                **event(
                    44,
                    2200,
                    "",
                    group=GROUP,
                    message=[
                        {"type": "at", "data": {"qq": str(ACCOUNT)}},
                        {"type": "text", "data": {"text": "点名"}},
                    ],
                ),
            )
            rows = [await notified.get() for _ in range(4)]
    assert [row.perception.mentioned for row in rows] == [True, True, False, True]
    reopened = InboxStore(path, clock)
    saved = {
        row.perception.content: row.perception.mentioned
        for row in reopened.list_messages(rows[0].conversation)
    }
    assert saved == {
        "@9000 点名": True,
        "普通消息": False,
        "小A 你好": True,
        "Aureus Test 在吗": True,
    }


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_qq_history_only_accepts_platform_deliveries(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    path = tmp_path / "aureus.db"
    store = InboxStore(path, clock)
    fake = FakeOneBot()
    fake.reply_with = ["failed", "ok", "ok"]
    notified: asyncio.Queue[InboxMessage] = asyncio.Queue()
    async with asyncio.timeout(5), serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(
            enabled=True,
            account_id=str(ACCOUNT),
            endpoint=f"ws://127.0.0.1:{port}/onebot",
        )
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda _account: False,
            inbox_store=store,
            callbacks=QQHeartbeatCallbacks(on_inbox_message=notified.put_nowait),
        ) as channel:
            remote = await fake.connections.get()
            await fake.send(remote, **event(31, 2200, "群消息", group=GROUP))
            await fake.send(remote, **event(31, 2200, "别的会话同键", group=GROUP + 1))
            inbound = await notified.get()
            assert (await notified.get()).conversation.recipient_id == str(GROUP + 1)
            route = MessageRoute(str(ACCOUNT), "group", str(GROUP), "31")
            for text in ("平台拒绝", "真正发送", "回执重复"):
                channel.show(
                    OutgoingMessage(
                        "qq",
                        "2200",
                        text,
                        MessageKind.REPLY,
                        "自己",
                        route=route,
                        visibility=VisibilityScope.GROUP,
                    )
                )
            await asyncio.gather(*channel._sending)
            await fake.send(remote, **event(32, 2200, "迟到", group=GROUP, time=1))
            delivered = await notified.get()
            assert delivered.direction == "outgoing"
            assert delivered.perception.content == "真正发送"
            late = await notified.get()
            assert late.direction == "incoming"
            assert late.timestamp < inbound.timestamp
    reopened = InboxStore(path, clock)
    history = reopened.list_messages(inbound.conversation)
    assert [(row.direction, row.perception.content) for row in history] == [
        ("incoming", "迟到"),
        ("outgoing", "真正发送"),
        ("incoming", "群消息"),
    ]
    assert history[1].perception.sender_id == str(ACCOUNT)
    assert history[1].perception.route == MessageRoute(str(ACCOUNT), "group", str(GROUP), "6000")
    assert [row.id for row in reopened.list_unread(inbound.conversation)] == [inbound.id, late.id]
