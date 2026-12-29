"""Exercise command intake through the real channels with synthetic originals (D433)."""

import asyncio
import sqlite3
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from aureus.channels import TerminalChannel, WebChannel
from aureus.common import ManualClock
from aureus.heartbeat import OutgoingMessage, TrustLevel, maintainer_commands
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.maintainer_commands import COMMANDS, match_command
from aureus.heartbeat.perception import MediaReference, MessageComponent
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.channels.test_qq_behavior_replay import START, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.heartbeat.test_main_loop import Factory, said

OWNER = 2512


@pytest.mark.parametrize("command", ["/clear_hard", "/梗 83"])
def test_only_standalone_text_matches(command: str) -> None:
    source = said(f"  {command}\n")
    assert match_command(source) is COMMANDS[command.split()[0]]
    assert match_command(said("/梗 月亮 扳手")) is COMMANDS["/梗"]
    for item in (
        said("请执行 /clear_hard"),
        said("/clear_hard extra"),
        said("/梗百科"),
        said("/other"),
        replace(source, quoted_message_id="19"),
        replace(source, attachments=(MediaReference("image", "11"),)),
        replace(source, components=(MessageComponent("forward", 0),)),
        replace(source, components=(MessageComponent("text", 0), MessageComponent("face", 1))),
        replace(source, components=(MessageComponent("card", 0),)),
    ):
        assert match_command(item) is None


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_cl27_archive_only_owner_quote_cannot_interrupt_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        core, host = replay.core, replay.core.heartbeat
        owner = core.people.find("web", "local")
        assert owner is not None and core.qq and core.inbox_store
        core.people.bind_verified_account(owner, "qq", str(OWNER), None)
        preemptions: list[bool] = []
        monkeypatch.setattr(host, "_preempt_inbox", lambda: preemptions.append(True))
        host._wake.clear()
        quote = [{"type": "reply", "data": {"id": "98"}}]
        await core.qq._receive(event(99, OWNER, "", message=quote))
        key = ConversationKey("qq", str(ACCOUNT), "private", str(OWNER))
        saved = core.inbox_store.find_platform_message(key, "99", archived_command=True)
        assert (
            saved and saved.direction == "archived" and saved.perception.quoted_message_id == "98"
        )
        assert not host._wake.is_set() and not preemptions and replay.accepted.empty()
        await core.qq._receive(event(100, OWNER, "/help"))
        assert len(host._pending) == 1 and not preemptions
        await core.qq._receive(event(101, OWNER, "在吗"))
        assert preemptions == [True] and replay.accepted.qsize() == 1


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_qq_only_bound_sender_in_viewed_group_and_private_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        replay.fake.receipt_ids.extend((6001, 6002, 6003))
        core = replay.core
        host = core.heartbeat
        channel = core.qq
        inbox = host._platform_inbox
        assert channel is not None and inbox is not None
        owner = core.people.find("web", "local")
        assert owner is not None
        core.people.bind_verified_account(owner, "qq", str(OWNER), None)
        key = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
        other = replace(key, recipient_id=str(GROUP + 1))
        core.timeline.append(
            "working_memory_summary",
            "旧摘要",
            ActorType.ME,
            metadata={"source": "focus", "activity_projection": "tool_v1", "revision": 0},
        )

        missed = event(310, OWNER, "/clear_hard", group=GROUP)
        await channel._receive(missed)
        await inbox.enter_navigation(
            key, 10, now=clock.now(), allowed=lambda: True, on_enter=host._submit_inbox
        )
        assert inbox.active_conversation == key
        host._navigation.current = PlatformConversationEntry(other, "另一个群")
        await channel._receive(event(311, OWNER, "/clear_hard", group=GROUP))
        host._navigation.current = PlatformConversationEntry(key, "当前群")
        await channel._receive(missed)
        for number, command in enumerate(COMMANDS, 320):
            await channel._receive(event(number, OWNER + 1, command, group=GROUP))
            await channel._receive(event(number + 10, OWNER + 1, command))
        await channel._receive(event(340, OWNER, "/clear_hard", sub_type="group", group_id=GROUP))
        await channel._receive(event(341, OWNER, "/clear_hard", temp_source=0))
        assert not host._pending and replay.accepted.empty()
        assert not inbox.store.list_messages(key)

        # No previous input is allowed to run when the group comes into view.
        command = event(350, OWNER, "/help", group=GROUP)
        await channel._receive(command)
        await channel._receive(command)
        assert len(host._pending) == 1
        await host.beat()
        sent = await asyncio.wait_for(replay.fake.messages.get(), 3)
        assert sent["group_id"] == str(GROUP)
        assert all(name in sent["message"][0]["data"]["text"] for name in COMMANDS)
        await replay.wait_for_archived()
        assert await host._focus_memory.summary() == "旧摘要"

        host._navigation.current = PlatformConversationEntry(key, "当前群")
        await channel._receive(event(349, OWNER + 1, "先到的未读", group=GROUP))
        await channel._receive(event(351, OWNER, "/clear_soft", group=GROUP))
        # Attention may append an older unread original after the command in the same beat.
        host._submit_inbox([replay.accepted.get_nowait()])
        await host.beat()
        sent = await asyncio.wait_for(replay.fake.messages.get(), 3)
        assert sent["group_id"] == str(GROUP)
        assert (
            sent["message"][0]["data"]["text"]
            == "已清除共享短期记忆中的对话、空间浏览和行动结果，以及"
            "本会话最近 2 条聊天记录，保留中期滚动摘要。近期活动和长期记忆保留。"
        )
        await replay.wait_for_archived()
        assert await host._focus_memory.summary() == "旧摘要"
        assert [item.perception.content for item in inbox.store.list_viewport_page(key)[0]] == [
            sent["message"][0]["data"]["text"]
        ]

        host._wake.clear()
        await replay.fake.send(replay.remote, **event(352, OWNER, "/clear_hard"))
        await asyncio.wait_for(host._wake.wait(), 3)
        await host.beat()
        sent = await asyncio.wait_for(replay.fake.messages.get(), 3)
        assert sent["user_id"] == str(OWNER)
        assert (
            sent["message"][0]["data"]["text"]
            == "已清除共享短期记忆中的对话、空间浏览和行动结果，以及"
            "本会话最近 0 条聊天记录，并清除中期滚动摘要。近期活动和长期记忆保留。"
        )
        await replay.wait_for_archived()
        assert not await host._focus_memory.summary()
        assert not replay.planner.calls and not replay.replyer.calls
        assert replay.accepted.empty() and replay.fake.messages.empty()


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_qq_revalidates_archived_original_and_binding_before_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        core = replay.core
        host = core.heartbeat
        channel = core.qq
        owner = core.people.find("web", "local")
        assert owner is not None and channel is not None and core.inbox_store is not None
        core.people.bind_verified_account(owner, "qq", str(OWNER), None)
        await channel._receive(event(410, OWNER, "/clear_hard"))
        assert host._pending
        key = ConversationKey("qq", str(ACCOUNT), "private", str(OWNER))
        core.inbox_store.mark_recalled(key, "410")
        await host.beat()
        await channel._receive(event(411, OWNER, "/clear_hard"))
        assert host._pending
        monkeypatch.setattr(host, "_is_qq_owner", lambda _: False)
        await host.beat()
        assert not replay.records("working_memory_summary")
        assert not replay.planner.calls and not replay.replyer.calls
        assert replay.fake.messages.empty()


@pytest.mark.asyncio
async def test_local_channels_share_commands_and_reject_unverified_and_failed_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = Factory(tmp_path / "bot.db")
    harness = factory.make()
    host = harness.heartbeat
    host.wake_up()
    try:
        output: list[str] = []
        terminal = TerminalChannel(host, write_line=output.append)
        terminal.handle_line("/help")
        assert "/state" in output[0] and all(name in output[0] for name in COMMANDS)
        assert "/梗 词语" in output[0] and "仅 QQ" in output[0]
        web = WebChannel(host)
        responses: list[OutgoingMessage] = []
        web.subscribe(responses.append)
        host.attach_channel("web", web.show)
        harness.timeline.append(
            "message",
            "网页原件",
            ActorType.USER,
            "local",
            VisibilityScope.USER_ONLY,
            metadata={"channel": "web"},
        )
        for name in COMMANDS:
            assert host.submit(said(name, TrustLevel.VERIFIED_CONTACT))
            assert host.submit(replace(said(name), sender_id="unbound"))
        terminal.handle_line("/梗 月亮扳手")
        assert web.send_from_user("/梗 词语")
        assert not host._pending
        terminal.handle_line("/clear_soft")
        assert web.send_from_user("/help")
        assert web.send_from_user("/clear_hard")
        await host.beat()
        assert all(name in responses[0].content for name in COMMANDS)
        assert (
            responses[1].content == "已清除共享短期记忆中的对话、空间浏览和行动结果，以及"
            "本会话最近 1 条聊天记录，并清除中期滚动摘要。近期活动和长期记忆保留。"
        )
        assert [item.content for item in harness.sent] == [
            "已清除共享短期记忆中的对话、空间浏览和行动结果，以及"
            "本会话最近 0 条聊天记录，保留中期滚动摘要。近期活动和长期记忆保留。"
        ]
        assert [r.content for r in harness.timeline.query(TimelineQuery(event_type="message"))] == [
            "网页原件"
        ]
        fail = AsyncMock(side_effect=sqlite3.OperationalError("write failed"))
        monkeypatch.setattr(maintainer_commands, "clear_working_memory", fail)
        assert web.send_from_user("/clear_soft")
        await host.beat()
        fail.assert_awaited_once()
        assert len(responses) == 2 and not harness.organs.requests
    finally:
        await host.shut_down()
        factory.close()
