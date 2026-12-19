"""主动联系使用真实的会话权限、路线和交付结果（D338）。"""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from aureus.common import BodyConfig, HeartbeatConfig, InitiativeConfig, MoodConfig
from aureus.heartbeat import MessageKind, Perception, TrustLevel
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.hormones import HormoneKind, HormoneTrigger
from aureus.mood import Mood
from aureus.organs import assemble_messages
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, env, finish

__all__ = ["env"]

pytestmark = pytest.mark.asyncio


async def test_quiet_group_without_bound_user_uses_online_authorized_route(env: Env) -> None:
    mood = Mood(MoodConfig())
    rig = env.build(
        body=BodyConfig(sleep_enabled=False),
        heartbeat=HeartbeatConfig(
            inbox_attention_enabled=False,
            unified_lobby_wakeup_enabled=False,
            focus_working_memory_enabled=False,
        ),
        policy=InitiativeConfig(enabled=True, allow_friends=False),
        mood=mood,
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
    user = env.people.user_accounts()[0]
    person = env.people.find(*user)
    assert person is not None
    reason = "来自绑定用户私聊的情绪原由"
    mood.add_triggers(
        [
            HormoneTrigger(
                HormoneKind.JOY,
                0.6,
                env.clock.now(),
                person.id,
                reason,
                1,
                VisibilityScope.USER_ONLY,
            ),
        ],
        env.clock.now(),
    )
    assert await heartbeat._maybe_start_initiative(forced_reasons=("约好和群友讨论新活动",))
    assert heartbeat.is_thinking
    await finish(rig)
    await heartbeat._flush_deferred_records()
    interaction.note_interaction.assert_not_awaited()
    [sent] = [item for item in rig.sent if item.kind is MessageKind.REPLY]
    assert sent.route is not None and sent.route.recipient_id == "allowed"
    plan, reply = [
        request
        for request in env.organs.requests
        if request.context.get("task") in {"initiative_plan", "initiative_reply"}
    ]
    for request in (plan, reply):
        system, prompt = assemble_messages(request)
        assert "不要向对方透露" in request.system_suffix
        assert system["content"].endswith(request.system_suffix)
        assert "不要向对方透露" not in prompt["content"]
    assert "群聊" in reply.prompt
    assert reason in "\n".join(
        request.system_context + "\n" + str(request.prompt) for request in env.organs.requests
    )
    [message] = [record for record in rig.records("message") if record.metadata.get("initiative")]
    assert message.metadata["to_user"] is False and message.visibility is VisibilityScope.GROUP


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
