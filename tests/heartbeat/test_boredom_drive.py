"""无聊驱动由实际动作完成清零（D338）。"""

import asyncio
from datetime import timedelta
from typing import Never

import pytest

from aureus.common import BodyConfig, HeartbeatConfig
from aureus.heartbeat import MessageKind, Perception, TrustLevel
from aureus.heartbeat.boredom_drive import BoredomActionKind
from aureus.heartbeat.boredom_stimulation import EffectiveActivity
from aureus.heartbeat.chat_plugins import ChatPluginTools
from aureus.heartbeat.events import (
    EVENT_BOREDOM_RELIEVED,
    EVENT_BOREDOM_TRIGGERED,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, WEB_KEY
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, finish, submit
from tests.heartbeat.test_initiative_flow import env as test_env

__all__ = ["test_env"]
pytestmark = pytest.mark.asyncio


def body_config() -> BodyConfig:
    return BodyConfig(
        sleep_enabled=False,
        boredom_time_constant_hours=0.1,
        boredom_allow_at_night=True,
    )


@pytest.mark.parametrize("delivered", [True, False])
async def test_chat_relief_waits_for_web_delivery(
    test_env: Env,
    monkeypatch: pytest.MonkeyPatch,
    delivered: bool,
) -> None:
    env = test_env
    config = body_config()
    rig = env.build(
        body=config,
        heartbeat=HeartbeatConfig(
            typing_delay_enabled=False,
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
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
    original = env.organs.call

    async def open_web(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "lobby":
            return OrganResponse(
                "planner",
                "",
                tool_calls=(
                    ToolCall(
                        "enter_conversation",
                        "web",
                        {"platform": "web", "kind": "private", "recipient_id": "local"},
                    ),
                ),
            )
        return await original(request)

    monkeypatch.setattr(env.organs, "call", open_web)

    env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    assert heartbeat._boredom_drive.action is BoredomActionKind.CHAT_OUTREACH
    await finish(rig)
    await finish(rig)
    [sent] = rig.sent
    assert not any(
        row.metadata["action"] == "chat_outreach" for row in rig.records(EVENT_BOREDOM_RELIEVED)
    )
    assert heartbeat._reading is not None and heartbeat._reading.boredom.high
    assert heartbeat._navigation.hops == 1

    if not delivered:
        assert sent.report_delivery_failure is not None
        sent.report_delivery_failure("合成投递失败")
        await heartbeat.beat()
        [failure] = rig.records(EVENT_REPLY_DELIVERY_FAILED)
        assert failure.metadata["reply_id"] == sent.timeline_id
        assert heartbeat._navigation.boredom_reply_id is None
        assert heartbeat._boredom_drive._available_after[BoredomActionKind.CHAT_OUTREACH] == (
            env.clock.now() + timedelta(minutes=config.boredom_retry_cooldown_minutes)
        )
        assert all(
            row.metadata["action"] != "chat_outreach" for row in rig.records(EVENT_BOREDOM_RELIEVED)
        )
        return

    assert sent.confirm_platform_delivery is not None
    sent.confirm_platform_delivery("delivered")
    await heartbeat.beat()
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "chat_outreach"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0
    assert heartbeat._navigation.hops == 0


@pytest.mark.parametrize("exit_mode", ["cancelled", "permission_lost", "wait_not_scheduled"])
async def test_interrupted_navigation_enters_retry_cooldown(
    test_env: Env,
    monkeypatch: pytest.MonkeyPatch,
    exit_mode: str,
) -> None:
    config = body_config()
    rig = test_env.build(
        body=config,
        heartbeat=HeartbeatConfig(
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)

    async def plan(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "lobby":
            action = ToolCall(
                "enter_conversation",
                "open",
                {
                    "platform": "web",
                    "kind": "private",
                    "recipient_id": WEB_KEY.recipient_id,
                },
            )
        elif exit_mode == "wait_not_scheduled":
            action = ToolCall("wait", "wait", {"seconds": 5})
        else:
            action = ToolCall("stop", "finish", {})
        return OrganResponse("planner", "", tool_calls=(action,))

    monkeypatch.setattr(test_env.organs, "call", plan)
    await heart.beat()
    test_env.clock.advance(timedelta(minutes=20))
    await heart.beat()
    assert heart._boredom_drive.action is BoredomActionKind.CHAT_OUTREACH
    await finish(rig)
    thought = heart._thought
    assert thought is not None and thought.task.get_name() == ENTERED_TASK
    assert heart._navigation.boredom
    if exit_mode == "cancelled":
        thought.task.cancel()
    elif exit_mode == "permission_lost":
        await heart.wait_for_thought()
        monkeypatch.setattr(heart, "_session_enabled", lambda key: key != WEB_KEY)
    else:
        await heart.wait_for_thought()
        heart._navigation.current = None
    heart._boredom_drive._available_after[BoredomActionKind.READ_INBOX] = (
        test_env.clock.now() + timedelta(hours=1)
    )
    await finish(rig)
    assert not heart._navigation.boredom
    assert heart._navigation.boredom_reply_id is None
    assert heart._boredom_drive._available_after[BoredomActionKind.CHAT_OUTREACH] == (
        test_env.clock.now() + timedelta(minutes=config.boredom_retry_cooldown_minutes)
    )
    assert not rig.records(EVENT_BOREDOM_RELIEVED)


async def test_planner_skip_preserves_boredom_then_reminiscence_relaxes(
    test_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = test_env
    rig = env.build(
        body=body_config(),
        heartbeat=HeartbeatConfig(
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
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
    heartbeat.attach_channel("web", rig.sent.append)
    original = env.organs.call

    async def stop_lobby(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "lobby":
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "stop", {}),))
        return await original(request)

    monkeypatch.setattr(env.organs, "call", stop_lobby)
    env.clock.advance(timedelta(minutes=20))
    await heartbeat.beat()
    await finish(rig)
    await finish(rig)
    assert [row.metadata["action"] for row in rig.records(EVENT_BOREDOM_TRIGGERED)] == [
        "chat_outreach",
        "read_inbox",
        "memory_reminisce",
    ]
    assert heartbeat._reading is not None and heartbeat._reading.boredom.high
    await finish(rig)
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "memory_reminisce"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0


async def test_passive_arrival_does_not_reset_boredom(test_env: Env) -> None:
    rig = test_env.build(
        body=body_config(),
        heartbeat=HeartbeatConfig(
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heartbeat = rig.heartbeat
    await rig.exchange("先聊一句")
    test_env.clock.advance(timedelta(minutes=20))
    submit(rig)
    await heartbeat.beat()
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "reply_delivered"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.high
    assert not rig.records(EVENT_BOREDOM_TRIGGERED)


async def test_halt_during_reminiscence_cancels_without_reply_notice(
    test_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = test_env.build(
        body=body_config(),
        heartbeat=HeartbeatConfig(
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heartbeat = rig.heartbeat
    heartbeat.update_available_organs(frozenset({"summarizer"}))
    rig.timeline.append("diary_written", "过去读完一本书", ActorType.ME)
    await heartbeat.beat()
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked(request: OrganRequest) -> Never:
        assert request.context["task"] == "boredom_reminisce"
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()
        pytest.fail("反刍必须由急停取消")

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


async def test_high_fatigue_chooses_private_reminiscence_and_rotates(test_env: Env) -> None:
    config = body_config().model_copy(update={"fatigue_free_calls": 0, "fatigue_full_calls": 1})
    rig = test_env.build(
        body=config,
        heartbeat=HeartbeatConfig(
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heartbeat = rig.heartbeat
    heartbeat.update_available_organs(frozenset({"summarizer", "planner", "replyer"}))
    rig.timeline.append(
        "diary_written",
        "过去读完一本书",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
    )
    await heartbeat.beat()
    rig.timeline.append(EVENT_REPLY_DELIVERED, "合成送达", ActorType.ME)
    await heartbeat.beat()
    test_env.clock.advance(timedelta(minutes=8))
    await heartbeat.beat()
    assert heartbeat._reading is not None and heartbeat._reading.fatigue.high
    ranked = heartbeat._boredom_drive.rank(high_fatigue=True, now=test_env.clock.now())
    assert ranked[-1].action is BoredomActionKind.CHAT_OUTREACH
    assert heartbeat._boredom_drive.action is BoredomActionKind.MEMORY_REMINISCE
    await finish(rig)
    test_env.clock.advance(timedelta(minutes=config.boredom_action_cooldown_minutes - 1))
    await heartbeat.beat()
    assert heartbeat._boredom_drive.action is None
    assert [row.metadata["action"] for row in rig.records(EVENT_BOREDOM_TRIGGERED)] == [
        "memory_reminisce",
    ]


@pytest.mark.parametrize("unified", [False, True], ids=["legacy", "unified"])
@pytest.mark.parametrize("wait", [False, True], ids=["reply", "wait"])
async def test_inbox_relieves_only_after_entering_conversation(
    test_env: Env,
    monkeypatch: pytest.MonkeyPatch,
    wait: bool,
    unified: bool,
) -> None:
    config = body_config()
    rig = test_env.build(
        body=config,
        heartbeat=HeartbeatConfig(
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heartbeat = rig.heartbeat
    heartbeat._config = heartbeat._config.model_copy(
        update={
            "unified_lobby_wakeup_enabled": unified,
            "lobby_idle_wakeup_minutes": 60,
        }
    )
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
        idle_before_reading_seconds=7200,
        mention_pull_enabled=False,
    )
    heartbeat._platform_inbox = inbox
    heartbeat.attach_channel("qq", rig.sent.append)
    heartbeat._navigation.directory._inbox = store
    chat = ChatPluginTools(store, test_env.clock, heartbeat._config)
    chat.allows = inbox.allows
    heartbeat._conversation.chat_plugins = chat
    heartbeat._conversation.planning.chat_plugins = chat

    async def no_names() -> list[tuple[str, str]]:
        return []

    heartbeat._navigation.register_qq("bot", no_names, no_names)
    heartbeat._boredom_drive._available_after[BoredomActionKind.CHAT_OUTREACH] = (
        test_env.clock.now() + timedelta(hours=1)
    )
    original_call = test_env.organs.call

    async def select(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "lobby":
            return OrganResponse(
                "planner",
                "",
                tool_calls=(
                    ToolCall(
                        "enter_conversation",
                        "group",
                        {
                            "platform": "qq",
                            "kind": "group",
                            "recipient_id": "group",
                            "read_count": 1,
                        },
                    ),
                ),
            )
        if wait and request.context.get("task") == "plan":
            assert any(tool.name == "wait" for tool in request.tools)
            action = ToolCall("wait", "wait", {"seconds": 5})
            return OrganResponse("planner", "", tool_calls=(action,))
        return await original_call(request)

    monkeypatch.setattr(test_env.organs, "call", select)
    await heartbeat.beat()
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
    if unified:
        reason = heartbeat._navigation.pending_lobby
        assert reason and "翻翻群" in reason
        await heartbeat.beat()
    else:
        assert heartbeat._boredom_drive.action is BoredomActionKind.READ_INBOX
    assert not rig.records(EVENT_BOREDOM_RELIEVED)
    await finish(rig)
    [read] = rig.records(EVENT_BOREDOM_RELIEVED)
    assert read.metadata["action"] == "read_inbox"
    assert inbox.active_conversation == new.conversation
    await finish(rig)
    if wait:
        assert chat.has_timed_items() and chat.remaining() == 5
        assert heartbeat._boredom_drive.action is None
        assert not heartbeat._navigation.boredom and not rig.sent
        assert rig.records(EVENT_BOREDOM_RELIEVED) == [read]
        if not unified:
            assert heartbeat._boredom_drive._available_after[BoredomActionKind.READ_INBOX] == (
                test_env.clock.now() + timedelta(minutes=config.boredom_action_cooldown_minutes)
            )
        inbox.interrupt()
        heartbeat._navigation.open_lobby("再打开同一个群")
        await heartbeat.beat()
        await finish(rig)
        assert rig.records(EVENT_BOREDOM_RELIEVED) == [read]
        return
    [sent] = rig.sent
    assert sent.confirm_platform_delivery is not None
    sent.confirm_platform_delivery("read-inbox")
    await heartbeat.beat()
    assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "reply_delivered"
    assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0


async def test_unified_idle_wakeup_retries_after_stop_and_cools_after_read(
    test_env: Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = test_env.build(body=body_config())
    heart = rig.heartbeat
    heart._config = heart._config.model_copy(
        update={
            "unified_lobby_wakeup_enabled": True,
            "lobby_idle_wakeup_minutes": 60,
        }
    )
    heart.attach_channel("web", rig.sent.append)

    async def stop(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "lobby"
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))

    monkeypatch.setattr(test_env.organs, "call", stop)
    await heart.beat()
    test_env.clock.advance(timedelta(minutes=15))
    await heart.beat()
    assert heart._navigation.pending_lobby
    await heart.beat()
    await finish(rig)
    assert not rig.records(EVENT_BOREDOM_RELIEVED)
    test_env.clock.advance(timedelta(minutes=2))
    await heart.beat()
    assert not heart._navigation.pending_lobby
    test_env.clock.advance(timedelta(minutes=1))
    await heart.beat()
    assert heart._navigation.pending_lobby
    await heart.beat()
    await finish(rig)
    await heart._boredom_stimulation.relieve(EffectiveActivity.READ_INBOX, 0.9, "已读")
    test_env.clock.advance(timedelta(minutes=14))
    await heart.beat()
    assert not heart._navigation.pending_lobby
    test_env.clock.advance(timedelta(minutes=1))
    await heart.beat()
    assert heart._navigation.pending_lobby
