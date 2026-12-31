"""验证实际使用的本地词典、群查询边界、持久化提醒和文件授权。"""

import asyncio
import json
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from aureus.common import AureusPaths, HeartbeatConfig, ManualClock
from aureus.common.sqlite import write_transaction
from aureus.core.migrations import prepare_database
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.chat_plugins import ChatPluginTools, ChatRequest, MemeMatch
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.memory.meme_wiki import MemeEntry

NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
BOT, GROUP, OWNER = "100", "200", "300"
GROUP_KEY = ConversationKey("qq", BOT, "group", GROUP)
OWNER_KEY = ConversationKey("qq", BOT, "private", OWNER)


def received(store: InboxStore, *, owner: bool = False, message: str = "11") -> Perception:
    key = OWNER_KEY if owner else GROUP_KEY
    source = Perception(
        "qq",
        OWNER if owner else "400",
        "假来信",
        VisibilityScope.USER_ONLY if owner else VisibilityScope.GROUP,
        TrustLevel.VERIFIED_USER if owner else TrustLevel.VERIFIED_CONTACT,
        MessageRoute(BOT, key.kind, key.recipient_id, message),
    )
    row = store.add(source, conversation_name="合成同名群")
    assert row is not None
    store.mark_read([row.id])
    return source


def plugins(store: InboxStore, clock: ManualClock) -> ChatPluginTools:
    result = ChatPluginTools(
        store, clock, HeartbeatConfig(chat_meme_glossary={"蓝月亮针": "从合成词库取得的释义"})
    )
    result.allows = lambda key: key in (GROUP_KEY, OWNER_KEY)
    result.is_owner = lambda account: account == OWNER
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("prior", [0, 5, 15])
async def test_cancelled_reminder_publishes_the_earliest_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prior: int
) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)
    if prior:
        earlier = received(inbox, message="10")
        assert "已登记" in await chat.run(
            earlier, ChatRequest("create_reminder", "已有", prior), writable=True
        )
    source = received(inbox)
    request = ChatRequest("create_reminder", "新增", 10)
    committed, release = threading.Event(), threading.Event()
    add = chat._add

    def paused_add(
        kind: str, original: Perception, target: ConversationKey, note: str, seconds: int
    ) -> tuple[int, float] | None:
        result = add(kind, original, target, note, seconds)
        committed.set()
        assert release.wait(5)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(chat, "_add", paused_add)
        pending = asyncio.create_task(chat.run(source, request, writable=True))
        try:
            assert await asyncio.to_thread(committed.wait, 5)
            pending.cancel()
            await asyncio.sleep(0)
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
    assert chat.remaining() == min(prior or 10, 10)
    assert chat.remaining() == plugins(inbox, clock).remaining()
    assert "没有新建" in await chat.run(source, request, writable=True)
    clock.advance(timedelta(seconds=15))
    expected = ["新增"] if prior == 0 else (["已有", "新增"] if prior < 10 else ["新增", "已有"])
    for note in expected:
        due = await chat.take_due()
        assert due and due[0].note == note
    assert await chat.take_due() is None and not chat.has_timed_items()


@pytest.mark.asyncio
async def test_failed_reminder_does_not_publish_a_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)

    def fail(*_: object) -> None:
        raise RuntimeError("simulated write failure")

    monkeypatch.setattr(chat, "_add", fail)
    with pytest.raises(RuntimeError, match="simulated write failure"):
        await chat.run(received(inbox), ChatRequest("create_reminder", "提醒", 10), writable=True)
    assert not chat.has_timed_items() and not plugins(inbox, clock).has_timed_items()


@pytest.mark.asyncio
async def test_wait_and_followup_share_one_pending_slot(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)
    source = received(inbox)
    assert await chat.recheck("wait", source, 5)
    assert not await chat.recheck("followup", source, 10)
    # 模拟旧版本存过两种回看。重启后到期取第一条，同时清理同源的后一条。
    with write_transaction(inbox.database_path, operation="test.legacy_recheck") as db:
        db.execute(
            "INSERT INTO chat_pending(kind,source,message,actor,target,note,due) "
            "SELECT 'followup',source,message,actor,target,note,due+5 "
            "FROM chat_pending WHERE kind='wait'"
        )
    chat = plugins(inbox, clock)
    clock.advance(timedelta(seconds=5))
    outcome = await chat.take_due()
    assert outcome is not None and outcome[0].kind == "wait"
    clock.advance(timedelta(seconds=5))
    assert await chat.take_due() is None
    assert not chat.has_timed_items()


@pytest.mark.asyncio
@pytest.mark.parametrize("answered", [False, True])
async def test_wait_preserves_pending_reply_status_across_restart(
    tmp_path: Path, answered: bool
) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    source = received(inbox)
    assert await plugins(inbox, clock).recheck("wait", source, 5, answered=answered)
    clock.advance(timedelta(seconds=5))
    due = await plugins(inbox, clock).take_due()
    assert due and due[0].unsolicited is answered


@pytest.mark.asyncio
async def test_new_message_write_runs_in_worker_and_keeps_event_loop_responsive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)
    source = received(inbox)
    await chat.recheck("wait", source, 10)
    newer = received(inbox, message="12")
    assert newer.route is not None
    message = inbox.find_platform_message(GROUP_KEY, newer.route.message_id)
    assert message is not None

    started = threading.Event()
    release = threading.Event()
    worker_names: list[str] = []
    write = chat._new_message

    def slow_write(row: InboxMessage) -> None:
        worker_names.append(threading.current_thread().name)
        started.set()
        assert release.wait(2)
        write(row)

    monkeypatch.setattr(chat, "_new_message", slow_write)
    task = asyncio.create_task(chat.new_message(message))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        await asyncio.sleep(0)
        assert not task.done()
        assert worker_names != [threading.current_thread().name]
    finally:
        release.set()
    await task
    clock.advance(timedelta(seconds=10))
    assert await chat.take_due() is None


@pytest.mark.asyncio
async def test_meme_lookup_preserves_source_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(NOW)
    paths = AureusPaths(tmp_path)
    prepare_database(paths, clock)
    inbox = InboxStore(paths.database_file, clock)
    chat = plugins(inbox, clock)
    wiki, catalog = chat._meme_wiki, chat._meme_catalog
    catalog.configure(True, False)
    monkeypatch.setattr(catalog, "refresh", Mock(side_effect=AssertionError("unexpected update")))
    assert await chat.lookup_meme_entry("0083") is None
    wiki.import_entries(
        StringIO(
            "name,meaning,aliases,origin\n"
            "蓝月亮针,同名本地词,,本地\n"
            "合成星轨饼,本地词义,星环|星盘,catalog\n"
            "星盘,精确标题,,合成\n"
        ),
        "csv",
    )
    with catalog.write_tx("test.seed_mirror") as db:
        db.executemany(
            "INSERT INTO entries VALUES (?, '', '合成来源')",
            [(term,) for term in ("蓝月亮针", "星环", "星轨饼", "83", "0083")],
        )
    local = Mock(wraps=wiki.lookup)
    mirror = Mock(wraps=catalog.lookup)
    monkeypatch.setattr(wiki, "lookup", local)
    monkeypatch.setattr(catalog, "lookup", mirror)
    assert await chat.lookup_meme_entry("蓝月亮针") == MemeMatch(
        MemeEntry("蓝月亮针", "从合成词库取得的释义", "维护员配置的可公开本地词典"), "glossary"
    )
    local.assert_not_called()
    for term in ("星环", "星轨饼", "是合成星轨饼吗"):
        assert await chat.lookup_meme_entry(term) == MemeMatch(
            MemeEntry("合成星轨饼", "本地词义", "catalog"), "wiki"
        )
    assert await chat.lookup_meme_entry("星盘") == MemeMatch(
        MemeEntry("星盘", "精确标题", "合成"), "wiki"
    )
    mirror.assert_not_called()
    assert await chat.lookup_meme_entry("0083") == MemeMatch(
        MemeEntry("0083", "", "合成来源"), "catalog"
    )
    mirror.assert_called_once_with("0083")
    expected = "【梗】0083\n【用法】\n【来源】合成来源"
    assert await chat.meme_result("什么是0083") == expected
    assert await chat.run(received(inbox), ChatRequest("meme", "0083"), writable=False) == expected
    catalog.configure(False, False)
    assert await chat.lookup_meme_entry("0083") is None
    assert await chat.meme_result("未收录的合成词") == (
        "本地通用词典没查到这个梗，当前未收录，不能确定它的意思。"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("store", ["wiki", "catalog"])
async def test_meme_read_errors_propagate_without_fallthrough(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    clock = ManualClock(NOW)
    chat = plugins(InboxStore(tmp_path / "db", clock), clock)
    builtin = await chat.lookup_meme_entry("什么是电子榨菜")
    assert builtin and builtin.kind == "wiki" and builtin.entry.title == "电子榨菜"
    chat._meme_catalog.configure(True, False)
    if store == "wiki":
        monkeypatch.setattr(chat._meme_wiki, "lookup", Mock(side_effect=sqlite3.Error("wiki")))
    mirror = Mock(side_effect=sqlite3.Error("catalog"))
    monkeypatch.setattr(chat._meme_catalog, "lookup", mirror)
    with pytest.raises(sqlite3.Error, match=store):
        await chat.meme_result("陌生的合成词")
    assert mirror.call_count == int(store == "catalog")


@pytest.mark.asyncio
@pytest.mark.parametrize("lookup", [True, False])
@pytest.mark.parametrize("catalog", [True, False])
async def test_local_lookup_and_explicit_qq_command_gates(
    tmp_path: Path, lookup: bool, catalog: bool
) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)
    chat.config = chat.config.model_copy(update={"chat_meme_lookup_enabled": lookup})
    status = chat._meme_catalog.configure(catalog, auto_update=True)
    assert status.auto_update is catalog
    assert chat.meme_command_enabled() is (lookup and catalog)
    member = received(inbox)
    assert ("meme" in chat.operations(member, writable=False)) is lookup
    result = await chat.run(member, ChatRequest("meme", "蓝月亮针"), writable=False)
    assert ("从合成词库取得的释义" in result) is lookup


@pytest.mark.asyncio
async def test_groups_limit_disclosure_and_dictionary_has_source(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)
    member, owner = received(inbox), received(inbox, owner=True)
    called: list[Perception] = []

    async def actual(source: Perception) -> list[tuple[str, str]]:
        called.append(source)
        return [(GROUP, "合成同名群"), (GROUP, "别名"), ("999", "维护员可见群")]

    chat.groups = actual
    for query in ("", "同名", "维护员可见群", "999"):
        answer = await chat.run(member, ChatRequest("groups", query), writable=True)
        assert "不能确认" in answer and "999" not in answer and "维护员可见群" not in answer
    for query in (GROUP, "合成同名群"):
        assert "是，我在" in await chat.run(member, ChatRequest("groups", query), writable=True)
    assert not called
    answer = json.loads(await chat.run(owner, ChatRequest("groups", ""), writable=True))
    assert (
        called == [owner] and answer["total"] == 2 and ["999", "维护员可见群"] in answer["groups"]
    )
    assert "从合成词库取得的释义" in await chat.run(
        member, ChatRequest("meme", "蓝月亮针是什么意思"), writable=True
    )
    assert "没查到" in await chat.run(member, ChatRequest("meme", "未知词"), writable=True)
    chat.is_owner = lambda _: False
    assert "groups" not in chat.operations(owner, writable=True)
    assert "groups" not in chat.operations(
        replace(member, trust=TrustLevel.VERIFIED_USER), writable=True
    )


@pytest.mark.asyncio
async def test_due_and_nudge_restore_use_only_authorized_originals(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "db", clock)
    chat = plugins(inbox, clock)
    member, owner = received(inbox), received(inbox, owner=True)
    reminder = ChatRequest(
        "create_reminder", "交设计草图", 30, target_kind="group", target_id=GROUP
    )
    nudge = replace(reminder, operation="owner_nudge", text="有机会问截止时间", seconds=40)
    assert "未获准" in await chat.run(member, reminder, writable=True)
    assert "未获准" in await chat.run(member, nudge, writable=True)
    assert "未获准" in await chat.run(owner, replace(nudge, target_id="999"), writable=True)
    assert "登记" in await chat.run(owner, reminder, writable=True)
    assert "登记" in await chat.run(owner, nudge, writable=True)
    resumed = plugins(InboxStore(tmp_path / "db", clock), clock)
    assert await resumed.take_due() is None
    assert resumed.nudge(OWNER_KEY) is None
    active = resumed.nudge(GROUP_KEY)
    assert active and active.note == nudge.text
    clock.advance(timedelta(seconds=30))
    due = await resumed.take_due()
    assert due and due[0].note == reminder.text and due[1].perception == member
    assert await resumed.take_due() is None and resumed.nudge(GROUP_KEY) == active
    await resumed.consume_nudge(OWNER_KEY, active.id)
    assert resumed.nudge(GROUP_KEY) == active
    resumed.is_owner = lambda _: False
    assert resumed.nudge(GROUP_KEY) is None
    clock.advance(timedelta(seconds=10))
    resumed.is_owner = lambda _: True
    assert resumed.nudge(GROUP_KEY) is None


def test_asset_original_type_name_route_revocation_and_size(tmp_path: Path) -> None:
    assets = ApprovedAssets(tmp_path)
    directory = tmp_path / BOT / "group" / GROUP
    directory.mkdir(parents=True)
    (directory / "说明.txt").write_text("只给本群", encoding="utf-8")
    Image.new("RGB", (2, 2), "yellow").save(directory / "示意图.png")
    (directory / "替身.png").write_bytes(b"not an image")
    (directory / "过大.txt").write_bytes(b"x" * 720_000)
    assert assets.read(GROUP_KEY, "说明.txt") == ("说明.txt", "只给本群".encode())
    assert assets.read(GROUP_KEY, "示意图.png") == (
        "示意图.png",
        (directory / "示意图.png").read_bytes(),
    )
    for invalid in (
        "替身.png",
        "过大.txt",
        "../说明.txt",
        str(directory / "说明.txt"),
        "不存在.txt",
    ):
        assert assets.read(GROUP_KEY, invalid) is None
    for other in (
        OWNER_KEY,
        replace(GROUP_KEY, account_id="999"),
        replace(GROUP_KEY, temporary_group_id="5"),
    ):
        assert not assets.names(other) and assets.read(other, "说明.txt") is None
    (directory / "说明.txt").unlink()
    assert not assets.allows(GROUP_KEY, "说明.txt")
