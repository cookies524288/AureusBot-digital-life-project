"""主动联系使用真实的会话权限、路线和交付结果（D338）。"""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from aureus.common import BodyConfig, HeartbeatConfig, InitiativeConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, env, finish

__all__ = ["env"]

pytestmark = pytest.mark.asyncio


async def test_quiet_group_never_uses_the_legacy_scheduler(env: Env) -> None:
    rig = env.build(
        body=BodyConfig(sleep_enabled=False),
        heartbeat=HeartbeatConfig(
            inbox_attention_enabled=False,
            unified_lobby_wakeup_enabled=False,
            focus_working_memory_enabled=False,
        ),
        policy=InitiativeConfig(enabled=True, allow_friends=False),
    )
    heartbeat = rig.heartbeat
    env.people.meet("qq", "allowed", "同号联系人")
    interaction = AsyncMock()
    heartbeat._social_ledger = interaction
    heartbeat.attach_channel("qq", rig.sent.append)
    store = InboxStore(env.path / "aureus.db", env.clock)
    heartbeat._platform_inbox = InboxAttention(
        store,
        rig.timeline,
        env.people,
        (),
        enabled=False,
        read_limit=10,
        clock=env.clock,
        residence_seconds=0,
        mention_pull_enabled=False,
    )
    for group_id in ("allowed", "muted"):
        store.add(
            Perception(
                "qq",
                "member",
                "以前的群消息",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                MessageRoute("bot", "group", group_id, group_id),
            ),
            conversation_name=group_id,
        )
    heartbeat.set_inbox_route_filter(lambda key: key.recipient_id == "allowed")
    await heartbeat.beat()
    assert not heartbeat.is_thinking
    env.clock.advance(timedelta(minutes=90))
    assert not await heartbeat._maybe_start_initiative(forced_reasons=("约好和群友讨论新活动",))
    assert not heartbeat.is_thinking
    assert not rig.sent
    interaction.note_interaction.assert_not_awaited()
    assert not any(
        request.context.get("task") in {"initiative_plan", "initiative_reply"}
        for request in env.organs.requests
    )


async def test_unshared_reflection_can_trigger_once_after_restart(env: Env) -> None:
    body = BodyConfig(sleep_enabled=False, boredom_enabled=False)
    rig = env.build(
        body=body,
        heartbeat=HeartbeatConfig(unified_lobby_wakeup_enabled=False),
    )
    await rig.exchange("之前聊过")
    await rig.heartbeat.shut_down()
    reflection = rig.timeline.append(
        "nightly_reflection",
        "记得昨晚那场雨",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={"day": env.clock.now().date().isoformat()},
    )
    restored = env.build(
        body=body,
        heartbeat=HeartbeatConfig(unified_lobby_wakeup_enabled=False),
    )
    await restored.heartbeat.beat()
    assert restored.heartbeat.is_thinking
    await finish(restored)
    await restored.heartbeat.beat()
    [shared] = restored.records("proactive_shared")
    assert shared.metadata["reflection_id"] == reflection.id
    assert any("那场雨" in request.prompt for request in env.organs.requests)
    env.clock.advance(timedelta(hours=8))
    await restored.heartbeat.beat()
    assert not restored.heartbeat.is_thinking


@pytest.mark.parametrize("before_reply", [True, False])
async def test_private_share_rechecks_permission_after_plan_and_at_adoption(
    env: Env, before_reply: bool
) -> None:
    body = BodyConfig(sleep_enabled=False, boredom_enabled=False)
    rig = env.build(body=body)
    await rig.exchange("之前聊过")
    await rig.heartbeat.shut_down()
    rig.timeline.append(
        "nightly_reflection",
        "清晨的反思",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
    )
    restored = env.build(body=body)
    heart = restored.heartbeat
    release = env.organs.block = asyncio.Event()
    await heart.beat()
    try:
        await asyncio.wait_for(env.organs.started.wait(), timeout=5)
        if not before_reply:
            release.set()
            await heart.wait_for_thought()
        heart._initiative.config = heart._initiative.config.model_copy(
            update={"share_reflection_independently": False}
        )
    finally:
        release.set()
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    tasks = [row.context["task"] for row in env.organs.requests]
    assert "initiative_plan" in tasks
    assert ("initiative_reply" in tasks) is (not before_reply)
    assert not restored.sent
    assert not restored.records("proactive_shared")
