"""主动联系使用真实的会话权限、路线和交付结果（D338）。"""

from datetime import timedelta

import pytest

from aureus.common import BodyConfig, HeartbeatConfig, InitiativeConfig
from aureus.heartbeat import MessageKind, Perception, TrustLevel
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, env, finish  # noqa: F401

pytestmark = pytest.mark.asyncio


async def test_quiet_group_without_bound_user_uses_online_authorized_route(env: Env) -> None:
    rig = env.build(
        body=BodyConfig(sleep_enabled=False),
        heartbeat=HeartbeatConfig(inbox_attention_enabled=False),
        policy=InitiativeConfig(enabled=True, allow_friends=False),
    )
    heartbeat = rig.heartbeat
    heartbeat.attach_channel("qq", rig.sent.append)
    store = InboxStore(env.path / "aureus.db", env.clock)
    heartbeat._platform_inbox = InboxAttention(
        store, rig.timeline, env.people, (), enabled=False, read_limit=10,
        clock=env.clock, residence_seconds=0, mention_pull_enabled=False,
    )
    for group_id in ("allowed", "muted"):
        store.add(Perception(
            "qq", "member", "以前的群消息", VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            MessageRoute("bot", "group", group_id, group_id),
        ), conversation_name=group_id)
    heartbeat.set_inbox_route_filter(lambda key: key.recipient_id == "allowed")
    await heartbeat.beat()
    assert not heartbeat.is_thinking
    env.clock.advance(timedelta(minutes=90))
    await heartbeat.beat()
    assert heartbeat.is_thinking
    await finish(rig)
    [sent] = [item for item in rig.sent if item.kind is MessageKind.REPLY]
    assert sent.route is not None and sent.route.recipient_id == "allowed"
    assert "群聊" in env.organs.requests[-1].prompt
    [message] = [record for record in rig.records("message") if record.metadata.get("initiative")]
    assert message.metadata["to_user"] is False and message.visibility is VisibilityScope.GROUP


async def test_unshared_reflection_can_trigger_once_after_restart(env: Env) -> None:
    rig = env.build(body=BodyConfig(sleep_enabled=False, social_need_enabled=False))
    await rig.exchange("之前聊过")
    await rig.heartbeat.shut_down()
    reflection = rig.timeline.append(
        "nightly_reflection", "记得昨晚那场雨", ActorType.ME,
        visibility=VisibilityScope.PRIVATE, metadata={"day": env.clock.now().date().isoformat()},
    )
    restored = env.build(body=BodyConfig(sleep_enabled=False, social_need_enabled=False))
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
