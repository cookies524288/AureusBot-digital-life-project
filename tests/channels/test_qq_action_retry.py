"""用回环 OneBot 验证动作占位、成功去重和收发戳冷却。"""

import asyncio
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.channels.onebot_transport import OneBotError
from aureus.channels.qq import QQChannel
from aureus.common import ManualClock
from aureus.heartbeat import (
    MessageKind,
    MessageRoute,
    OutgoingMessage,
    Perception,
    QQChatAction,
    VisibilityScope,
)
from aureus.organs import OrganRequest, OrganResponse
from tests.channels import test_qq_behavior_replay as scenarios
from tests.channels.test_native_chat_actions import SENDER, ActionPeer, settle, until
from tests.channels.test_qq_behavior_replay import START, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]
REACTION = ("set_msg_emoji_like", {"message_id": "7101", "emoji_id": "76", "set": True})
POKE = ("send_poke", {"user_id": str(SENDER), "group_id": str(GROUP)})


@pytest.fixture
def peer(monkeypatch: pytest.MonkeyPatch) -> ActionPeer:
    platform = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: platform)
    return platform


@dataclass
class Receipt:
    delivered: list[bool] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def confirm(self) -> None:
        self.delivered.append(True)


def send_action(qq: QQChannel, source: int, action: QQChatAction) -> Receipt:
    receipt = Receipt()
    message = OutgoingMessage(
        "qq",
        str(GROUP),
        "",
        MessageKind.REPLY,
        "小绿",
        route=MessageRoute(str(ACCOUNT), "group", str(GROUP), str(source)),
        visibility=VisibilityScope.GROUP,
        qq_action=action,
        confirm_delivery=receipt.confirm,
        report_delivery_failure=receipt.failed.append,
    )
    try:
        qq.show(message)
    except OneBotError as error:
        receipt.failed.append(str(error))
    return receipt


async def test_failed_react_can_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq = replay.core.qq
        assert qq is not None
        await replay.receive(event(7101, SENDER, "合成原件", group=GROUP))
        action = QQChatAction("react", "7101", "76")
        peer.failure = "reject"
        first = send_action(qq, 7101, action)
        await settle(replay)
        assert peer.writes == [REACTION] and first.failed and not first.delivered

        peer.failure = ""
        retry = send_action(qq, 7101, action)
        await settle(replay)
        assert peer.writes == [REACTION, REACTION]
        assert retry.delivered == [True] and not retry.failed


@pytest.mark.parametrize("reject_first", [True, False])
async def test_concurrent_reactions_to_one_original_send_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, reject_first: bool
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq = replay.core.qq
        assert qq is not None
        await replay.receive(event(7101, SENDER, "合成被贴原件", group=GROUP))
        await replay.receive(event(7102, SENDER, "引用同一原件的另一条来信", group=GROUP))
        action = QQChatAction("react", "7101", "76")
        peer.hold = asyncio.Event()
        peer.failure = "reject" if reject_first else ""
        first = send_action(qq, 7101, action)
        try:
            await asyncio.wait_for(peer.seen.wait(), 2)
            duplicate = send_action(qq, 7102, action)
            assert len(duplicate.failed) == 1 and not duplicate.delivered
            assert peer.writes == [REACTION]
        finally:
            peer.hold.set()
        await settle(replay)
        assert bool(first.failed) is reject_first
        assert bool(first.delivered) is not reject_first
        assert peer.writes == [REACTION]

        peer.failure = ""
        later = send_action(qq, 7102, action)
        await settle(replay)
        assert bool(later.failed) is not reject_first
        assert bool(later.delivered) is reject_first
        assert peer.writes == [REACTION] * (2 if reject_first else 1)


async def test_empty_passive_mention_leaves_no_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START), split_reply=True) as replay:

        async def words(request: OrganRequest) -> OrganResponse:
            return OrganResponse(request.organ_id, "///")

        monkeypatch.setattr(replay.replyer, "process", words)
        replay.planner.plan = {"reply": True, "mention_target": True}
        await replay.receive(event(7220, SENDER, "请喊我一下", group=GROUP))
        await replay.step()
        await settle(replay)
        assert not peer.writes and not replay.records("reply_delivered")
        assert not any(r.metadata.get("qq_action") for r in replay.records("message"))
        assert not replay.core.heartbeat._reply_outbox.pending


@pytest.mark.parametrize("source", ["", "7101"])
async def test_mention_replay_scoped_to_source_or_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, source: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq = replay.core.qq
        assert qq is not None
        await replay.receive(event(7101, SENDER, "原件", group=GROUP))
        draft = OutgoingMessage(
            "qq",
            str(GROUP),
            "第一轮",
            MessageKind.REPLY,
            "小绿",
            timeline_id=10,
            route=MessageRoute(str(ACCOUNT), "group", str(GROUP), source),
            visibility=VisibilityScope.GROUP,
            qq_action=QQChatAction("at", str(SENDER)),
        )
        peer.hold = asyncio.Event()
        try:
            qq.show(draft)
            await asyncio.wait_for(peer.seen.wait(), 2)
            with pytest.raises(OneBotError):
                qq.show(draft)
        finally:
            peer.hold.set()
        await settle(replay)
        with pytest.raises(OneBotError):
            qq.show(draft)
        later = replace(draft, timeline_id=11, content="第二轮")
        if source:
            with pytest.raises(OneBotError):
                qq.show(later)
        else:
            qq.show(later)
            await settle(replay)
        expected = ["第一轮"] if source else ["第一轮", "第二轮"]
        assert [
            params["message"][-1]["data"]["text"].strip() for _, params in peer.writes
        ] == expected


async def test_failed_poke_does_not_consume_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        qq = replay.core.qq
        assert qq is not None
        for source in (7101, 7102, 7103):
            await replay.receive(event(source, SENDER, "合成戳一戳来源", group=GROUP))
        action = QQChatAction("poke", str(SENDER))
        peer.failure = "reject"
        first = send_action(qq, 7101, action)
        await settle(replay)
        assert first.failed and not first.delivered
        assert peer.writes == [POKE]

        peer.failure = ""
        peer.seen.clear()
        peer.hold = asyncio.Event()
        second = send_action(qq, 7102, action)
        try:
            await asyncio.wait_for(peer.seen.wait(), 2)
            cooldown = timedelta(seconds=qq._config.poke_cooldown_seconds)
            clock.advance(cooldown)
        finally:
            peer.hold.set()
        await settle(replay)
        assert second.delivered == [True] and not second.failed
        assert peer.writes == [POKE, POKE]

        cooling_down = send_action(qq, 7103, action)
        await settle(replay)
        assert cooling_down.failed and not cooling_down.delivered
        assert peer.writes == [POKE, POKE]

        clock.advance(cooldown)
        ready = send_action(qq, 7103, action)
        await settle(replay)
        assert ready.delivered == [True] and not ready.failed
        assert peer.writes == [POKE, POKE, POKE]


@pytest.mark.parametrize("outbound_first", [False, True])
async def test_received_and_sent_pokes_have_independent_cooldowns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, outbound_first: bool
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        qq = replay.core.qq
        assert qq is not None
        notices: list[Perception] = []
        monkeypatch.setattr(qq, "_on_social_notice", notices.append)
        await replay.receive(event(7101, SENDER, "合成戳一戳来源", group=GROUP))

        async def inbound_poke() -> None:
            count = len(qq._recent_notices)
            await peer.send(
                replay.remote,
                post_type="notice",
                notice_type="notify",
                sub_type="poke",
                self_id=ACCOUNT,
                user_id=SENDER,
                target_id=ACCOUNT,
                group_id=GROUP,
                time=int(clock.now().timestamp()),
            )
            await until(lambda: len(qq._recent_notices) == count + 1)

        if not outbound_first:
            await inbound_poke()
            assert len(notices) == 1
        sent = send_action(qq, 7101, QQChatAction("poke", str(SENDER)))
        await settle(replay)
        assert sent.delivered == [True] and not sent.failed
        assert peer.writes == [POKE]
        await inbound_poke()
        await inbound_poke()
        assert len(notices) == 1 and notices[0].sender_id == str(SENDER)
