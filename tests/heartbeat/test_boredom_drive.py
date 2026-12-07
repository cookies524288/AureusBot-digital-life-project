"""无聊驱动由实际动作完成清零（D338）。"""

import asyncio
from datetime import timedelta

import pytest

from aureus.common import BodyConfig, HeartbeatConfig
from aureus.heartbeat import MessageKind, Perception, TrustLevel
from aureus.heartbeat.boredom_drive import BoredomActionKind
from aureus.heartbeat.events import EVENT_BOREDOM_RELIEVED, EVENT_BOREDOM_TRIGGERED
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import SKIP, Env, finish, submit
from tests.heartbeat.test_initiative_flow import env as test_env

__all__ = ["test_env"]
pytestmark = pytest.mark.asyncio


def body_config() -> BodyConfig:
    return BodyConfig(
        sleep_enabled=False,
        circadian_enabled=False,
        social_need_enabled=False,
        boredom_time_constant_hours=0.1,
        boredom_allow_at_night=True,
    )


async def test_chat_relief_waits_for_web_delivery(test_env: Env) -> None:
    env = test_env
    rig = env.build(body=body_config(), heartbeat=HeartbeatConfig(typing_delay_enabled=False))
    heartbeat = rig.heartbeat
    heartbeat.attach_channel("web", rig.sent.append)
    submit(rig, channel="web")
    await heartbeat.beat()
    await finish(rig)
    initial = next(item for item in rig.sent if item.kind is MessageKind.REPLY)
    assert initial.confirm_platform_delivery is not None
    initial.confirm_platform_delivery("first")
    await heartbeat.beat()
    rig.sent.clear()

    env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    assert heartbeat._boredom_drive.action is BoredomActionKind.CHAT_OUTREACH
    await finish(rig)
    [sent] = rig.sent
    assert not any(
        row.metadata["action"] == "chat_outreach" for row in rig.records(EVENT_BOREDOM_RELIEVED)
    )
    assert heartbeat._reading is not None and heartbeat._reading.boredom.high

    assert sent.confirm_platform_delivery is not None
    sent.confirm_platform_delivery("delivered")
    await heartbeat.beat()
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "chat_outreach"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0


async def test_planner_skip_preserves_boredom_then_reminiscence_relaxes(test_env: Env) -> None:
    env = test_env
    rig = env.build(body=body_config())
    heartbeat = rig.heartbeat
    await rig.exchange("先聊一句")
    heartbeat.update_available_organs(frozenset({"summarizer", "planner", "replyer"}))
    rig.timeline.append(
        "diary_written",
        "以前看过流星",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
    )
    await heartbeat.beat()
    env.organs.plans = [SKIP]
    env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    await finish(rig)
    assert [row.metadata["action"] for row in rig.records(EVENT_BOREDOM_TRIGGERED)] == [
        "chat_outreach",
        "memory_reminisce",
    ]
    assert heartbeat._reading is not None and heartbeat._reading.boredom.high
    await finish(rig)
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "memory_reminisce"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0


async def test_incoming_message_resets_boredom_before_idle_actions(test_env: Env) -> None:
    rig = test_env.build(body=body_config())
    heartbeat = rig.heartbeat
    await rig.exchange("先聊一句")
    test_env.clock.advance(timedelta(minutes=20))
    submit(rig)
    await heartbeat.beat()
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "incoming"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0
    assert not rig.records(EVENT_BOREDOM_TRIGGERED)


async def test_halt_during_reminiscence_cancels_without_reply_notice(
    test_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = test_env.build(body=body_config())
    heartbeat = rig.heartbeat
    heartbeat.update_available_organs(frozenset({"summarizer"}))
    rig.timeline.append("diary_written", "过去读完一本书", ActorType.ME)
    await heartbeat.beat()
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "boredom_reminisce"
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(test_env.organs, "call", blocked)
    test_env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    assert heartbeat._boredom_drive.action is BoredomActionKind.MEMORY_REMINISCE
    await asyncio.wait_for(entered.wait(), timeout=1)
    assert heartbeat.halt("测试急停")
    await heartbeat.beat()
    await asyncio.wait_for(cancelled.wait(), timeout=1)
    await heartbeat.beat()
    assert not heartbeat.is_thinking and not rig.sent
    assert all(
        row.metadata["action"] != "memory_reminisce" for row in rig.records(EVENT_BOREDOM_RELIEVED)
    )


async def test_low_battery_chooses_private_reminiscence_and_rotates(test_env: Env) -> None:
    config = body_config().model_copy(update={"social_battery_private_cost": 0.3})
    rig = test_env.build(body=config)
    heartbeat = rig.heartbeat
    for _ in range(4):
        await rig.exchange("继续聊天")
    heartbeat.update_available_organs(frozenset({"summarizer", "planner", "replyer"}))
    rig.timeline.append(
        "diary_written",
        "过去读完一本书",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
    )
    await heartbeat.beat()
    test_env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    assert heartbeat._reading is not None and heartbeat._reading.social_battery.low
    assert heartbeat._boredom_drive.action is BoredomActionKind.MEMORY_REMINISCE
    await finish(rig)
    test_env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    assert heartbeat._boredom_drive.action is None
    assert [row.metadata["action"] for row in rig.records(EVENT_BOREDOM_TRIGGERED)] == [
        "memory_reminisce",
    ]


async def test_inbox_relieves_only_after_entering_conversation(
    test_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = test_env.build(body=body_config())
    heartbeat = rig.heartbeat
    store = InboxStore(test_env.path / "aureus.db", test_env.clock)
    inbox = InboxAttention(
        store,
        rig.timeline,
        test_env.people,
        (),
        enabled=True,
        read_limit=10,
        clock=test_env.clock,
        residence_seconds=60,
        mention_pull_enabled=False,
    )
    heartbeat._platform_inbox = inbox
    heartbeat.attach_channel("qq", rig.sent.append)
    original_call = test_env.organs.call

    async def select(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "inbox_select":
            return OrganResponse("planner", '{"conversation": 1, "count": 1}')
        return await original_call(request)

    monkeypatch.setattr(test_env.organs, "call", select)
    test_env.clock.advance(timedelta(minutes=20))
    new = store.add(
        Perception(
            "qq",
            "member",
            "还没读过的群聊",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            MessageRoute("bot", "group", "group", "1"),
        )
    )
    assert new is not None
    await heartbeat.beat()
    assert heartbeat._boredom_drive.action is BoredomActionKind.READ_INBOX
    assert not rig.records(EVENT_BOREDOM_RELIEVED)
    await finish(rig)
    assert inbox.active_conversation == new.conversation
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "read_inbox"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0
