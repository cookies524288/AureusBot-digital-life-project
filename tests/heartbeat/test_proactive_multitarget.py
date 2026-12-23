"""主动联系使用真实的会话权限、路线和交付结果（D338）。"""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from aureus.common import BodyConfig, HeartbeatConfig, InitiativeConfig
from aureus.common.config import SpeechRule, SpeechRuleGroup, SpeechRulesConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.conversation_round import _InitiativeJob, _RoundRecall
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.speech_rules import FACT_BOUNDARY
from aureus.organs import CallPurpose
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, env, finish

__all__ = ["env"]

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("mode", ["global", "override", "disabled"])
async def test_cl24_lifecycle(env: Env, mode: str) -> None:
    rig = env.build(heartbeat=HeartbeatConfig(fact_boundary_guard_enabled=mode != "disabled"))
    heart = rig.heartbeat
    target = Perception(
        "qq",
        "friend",
        "你好",
        VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_CONTACT,
        MessageRoute("bot", "private", "friend", "1"),
    )
    person = env.people.meet("qq", "friend", "好友")
    session = ConversationKey.from_perception(target).language_scope_key()
    delivery = heart._conversation.delivery
    delivery._speech_rules = SpeechRulesConfig(
        groups=(
            SpeechRuleGroup(name="默认", rules=(SpeechRule(text="全局简短发言"),)),
            SpeechRuleGroup(
                name="好友", rules=(SpeechRule(text="好友专属短句", enabled=mode != "disabled"),)
            ),
        ),
        active="默认",
        bindings={} if mode == "global" else {session: "好友"},
    )
    row = TimelineRecord(
        id=1,
        timestamp=env.clock.now(),
        actor_type=ActorType.PERSON,
        event_type="message",
        visibility=target.visibility,
        content=target.content,
    )
    normal = await heart._conversation_job(target, (row,), person.id, viewer_is_user=False)
    result = await delivery._reply(normal, Plan(True, "回应", None, ""), _RoundRecall(), None)
    assert result.response
    proactive = await heart._conversation_job(target, (), person.id, viewer_is_user=False)
    outcome = await heart._proactive.run(
        _InitiativeJob(proactive, ("想问近况",), (), destination=target, target_kind="friend")
    )
    assert outcome.response
    reply, planner, opening = env.organs.requests
    assert planner.context["task"] == "initiative_plan"
    assert opening.context == {"task": "initiative_reply"}
    assert opening.purpose == planner.purpose == CallPurpose.OPTIONAL
    assert "不要把好友当成绑定用户" in opening.prompt
    assert opening.system_suffix == reply.system_suffix and "qq:friend" in opening.system_suffix
    for request in (reply, opening):
        assert request.system_context.count(FACT_BOUNDARY) == int(mode != "disabled")
        assert request.system_context.count("全局简短发言") == int(mode == "global")
        assert request.system_context.count("好友专属短句") == int(mode == "override")


@pytest.mark.parametrize("hard", [False, True])
@pytest.mark.parametrize("stage", ["planning", "handoff", "other", "shared_source", "no_source"])
async def test_legacy_outreach_obeys_destination_clear(
    env: Env, monkeypatch: pytest.MonkeyPatch, hard: bool, stage: str
) -> None:
    rig = env.build(due_reminder=True, body=BodyConfig(sleep_enabled=False, boredom_enabled=False))
    heart = rig.heartbeat
    if stage == "no_source":
        # Supply only the destination. A prior turn would also populate shared working memory.
        heart._last_user_contact = Perception(
            "terminal", "local", "早先的消息", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
        )
    else:
        await rig.exchange("早先的消息")
        rig.sent.clear()
    destination = heart._last_user_contact
    assert destination and destination.channel == "terminal"
    source = (
        Perception(
            "web", "local", "/clear_soft", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
        )
        if stage in {"other", "shared_source", "no_source"}
        else destination
    )
    # Use both legacy scheduling branches. The Env fixture defaults to direct scheduling.
    if hard:
        heart._config = heart._config.model_copy(update={"impulse_arbiter_enabled": True})
    env.clock.advance(timedelta(hours=20))
    release = env.organs.block = asyncio.Event()
    await heart.beat()
    try:
        await asyncio.wait_for(env.organs.started.wait(), timeout=5)
        if stage in {"shared_source", "no_source"}:
            thought = heart._thought
            assert thought and thought.initiative and not thought.task.done()
            conversation = thought.initiative.conversation
            revision = conversation.working_revision
            assert (revision is not None) == (stage == "shared_source")
            assert heart._conversation.context.working_current(revision)
            assert env.organs.requests[-1].context["task"] == "initiative_plan"
            assert ("早先的消息" in env.organs.requests[-1].prompt) == (stage == "shared_source")
            await clear_working_memory(heart, source, before_id=None, hard=hard)
            assert heart._thought is thought and not thought.task.cancelling()
            assert heart._conversation.context.working_current(revision) == (stage == "no_source")
        elif stage == "planning":
            await clear_working_memory(heart, source, before_id=None, hard=hard)
    finally:
        release.set()
    await heart.wait_for_thought()
    with monkeypatch.context() as patch:
        if stage == "handoff":
            record = heart._initiative.record_message

            async def clear_after_record(
                text: str, visibility: VisibilityScope, metadata: dict[str, object]
            ) -> TimelineRecord:
                result = await record(text, visibility, metadata)
                await clear_working_memory(heart, source, before_id=None, hard=hard)
                return result

            patch.setattr(heart._initiative, "record_message", clear_after_record)
        elif stage == "other":
            # D433 clears the Web queue while the adopted terminal reply is still pending.
            patch.setattr(heart._reply_outbox, "_deliver_due", lambda *_: None)
        await heart._collect_finished_thought()
    if stage == "other":
        assert heart._reply_outbox.pending and not rig.sent
        await clear_working_memory(heart, source, before_id=None, hard=hard)
        assert heart._reply_outbox.pending and not rig.records("initiative_considered")
        heart._reply_outbox.deliver_due()
    await heart.flush_channel_records()
    [considered] = rig.records("initiative_considered")
    if stage == "shared_source":
        assert considered.metadata["failure"] == "待续话题或记忆来源已变化，本次不主动联系。"
        assert not any(r.context.get("task") == "initiative_reply" for r in env.organs.requests)
    should_send = stage in {"other", "no_source"}
    assert considered.metadata["sent"] is should_send
    assert len(rig.sent) == heart._initiative.state.contacts_today == int(should_send)
    assert not heart._reply_outbox.pending
    if should_send:
        assert rig.sent[0].channel == destination.channel
    else:
        env.clock.advance(timedelta(hours=8))
        await heart._initiative.begin_beat(env.clock.now())
        assert await heart._maybe_start_initiative(forced_reasons=("新的独立原因",))
        await heart.wait_for_thought()
        await heart._collect_finished_thought()
        await heart.flush_channel_records()
        assert len(rig.sent) == 1 and heart._initiative.state.contacts_today == 1
        assert rig.sent[0].channel == destination.channel


async def test_quiet_group_never_uses_the_legacy_scheduler(env: Env) -> None:
    rig = env.build(
        body=BodyConfig(sleep_enabled=False),
        heartbeat=HeartbeatConfig(
            inbox_attention_enabled=False,
            unified_lobby_wakeup_enabled=False,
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
