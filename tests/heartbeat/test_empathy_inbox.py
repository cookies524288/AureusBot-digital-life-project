"""Exercise empathy adoption with projected inbox originals (D360, D400)."""

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import EmpathyConfig, HeartbeatConfig, HormonesConfig
from aureus.heartbeat.conversation_round import _PendingJudgment
from aureus.heartbeat.events import (
    EVENT_EMPATHY,
    EVENT_HORMONE_TRIGGERED,
    EVENT_JUDGMENT,
    EVENT_MESSAGE,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_queries import InboxMessage
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.judging import Judgment, parse_judgment
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.hormones import HormoneTrigger
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_empathy_flow import SAD, SAD_CAT, Env
from tests.heartbeat.test_judging_flow import GOOD_JUDGMENT, GatedReplyer, Rig, ScriptedOrgans
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import current_state

pytestmark = pytest.mark.asyncio


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    environment = Env(tmp_path)
    yield environment
    environment.close()


def _incoming(store: InboxStore, rig: Rig, number: int) -> TimelineRecord:
    perception = Perception(
        "qq",
        "peer",
        f"难过 {number}",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
        route=MessageRoute("bot", "private", "peer", str(number)),
    )
    for index in range(1, number):
        store.add(replace(perception, route=MessageRoute("bot", "private", "peer", str(index))))
    message = store.add(perception)
    assert message and rig.heartbeat._people
    return inbox_message_to_record(
        message, person=rig.heartbeat._people.ensure_user("阿明", [("qq", "peer")])
    )


async def _retain(rig: Rig, record: TimelineRecord) -> None:
    await rig.heartbeat._focus_memory.record_rule_items(
        [record], reason="重点来信", scope_label="peer", now=record.timestamp
    )


def _sad_judgment() -> Judgment:
    judgment = parse_judgment(SAD)
    assert judgment is not None
    return judgment


async def _adopt(rig: Rig, record: TimelineRecord) -> None:
    await rig.heartbeat._adopt_judgment(
        _PendingJudgment(_sad_judgment(), (record,), 1, None, None, None)
    )


def _start_dm(
    env: Env,
    store: InboxStore,
    organs: ScriptedOrgans,
    *,
    curated: bool = True,
    mentioned: bool = False,
) -> tuple[Rig, InboxMessage]:
    config = HeartbeatConfig.model_validate(
        {"message_debounce_mode": "off", "focus_working_memory_enabled": curated}
    )
    rig, _, _ = env.build([], inbox_store=store, config=config, organs=organs)
    heart = rig.heartbeat
    heart.attach_channel("qq", rig.sent.append)
    assert heart._people
    heart._people.ensure_user("阿明", [("qq", "peer")])
    incoming = store.add(
        Perception(
            "qq",
            "peer",
            "我和小橘都很难过",
            VisibilityScope.USER_ONLY,
            TrustLevel.VERIFIED_USER,
            route=MessageRoute("bot", "private", "peer", "1"),
            mentioned=mentioned,
        )
    )
    assert incoming
    heart.on_inbox_message(incoming)
    return rig, incoming


@pytest.mark.parametrize("judgment_first", [False, True])
async def test_dm_repeat_decay_for_two_subjects(env: Env, judgment_first: bool) -> None:
    report = json.loads(SAD)
    report["others"].extend(json.loads(SAD_CAT)["others"])
    gate, started = asyncio.Event(), asyncio.Event()
    organs = GatedReplyer([json.dumps(report)], gate, started)
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, incoming = _start_dm(env, store, organs)
    await rig.heartbeat.beat()
    await asyncio.wait_for(started.wait(), timeout=3)
    try:
        if judgment_first:
            await rig.heartbeat.beat()
            assert not rig.records(EVENT_EMPATHY)
    finally:
        gate.set()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()
    await rig.settle_judgments()
    sender, cat = rig.records(EVENT_EMPATHY)
    assert sender.metadata["source_record_id"] == cat.metadata["source_record_id"] == incoming.id
    assert sender.metadata["empathy_for"] == "sender"
    assert sender.metadata["rise"] == pytest.approx(0.252)
    assert cat.metadata["empathy_for"] == "小橘"
    assert cat.metadata["rise"] == pytest.approx(0.132 * HormonesConfig().repeat_decay)


async def test_declined_dm_never_enters_focus(env: Env) -> None:
    class DecliningOrgans(ScriptedOrgans):
        def plan(self, request: OrganRequest) -> OrganResponse:
            return plan_response(request, {"reply": False, "reason": "不想回"})

    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, incoming = _start_dm(env, store, DecliningOrgans([SAD]))
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()
    await rig.settle_judgments()
    assert not rig.sent
    assert len(rig.records(EVENT_JUDGMENT)) == 1
    assert ("inbox", incoming.id) not in await rig.heartbeat._empathy_focus.sources()
    assert not rig.records(EVENT_EMPATHY)


@pytest.mark.parametrize(
    ("order", "direct"),
    [
        ("outcome_first", False),
        ("judgment_first", False),
        ("outcome_first", True),
        ("judgment_first", True),
        ("recalled", False),
        ("disabled", False),
        ("mentioned", False),
    ],
)
async def test_ordinary_dm_intake(env: Env, order: str, direct: bool) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    gate, started = asyncio.Event(), asyncio.Event()
    organs = GatedReplyer([GOOD_JUDGMENT if direct else SAD], gate, started)
    rig, incoming = _start_dm(
        env, store, organs, curated=order != "disabled", mentioned=order == "mentioned"
    )
    heart = rig.heartbeat
    await heart.beat()
    await asyncio.wait_for(started.wait(), timeout=3)
    try:
        [current] = [r for r in organs.requests if r.organ_id == "replyer"]
        assert "替对方难过" not in current_state(current)
        if order != "outcome_first":
            await heart.beat()
            assert len(rig.records(EVENT_JUDGMENT)) == 1
            assert len(rig.records(EVENT_HORMONE_TRIGGERED)) == int(direct)
            assert len(rig.records(EVENT_EMPATHY)) == int(incoming.perception.mentioned)
            retained = ("inbox", incoming.id) in await heart._empathy_focus.sources()
            assert retained == incoming.perception.mentioned
        if order == "recalled":
            store.mark_recalled(incoming.conversation, "1")
    finally:
        gate.set()
    await heart.wait_for_thought()
    await heart.beat()
    await rig.settle_judgments()
    assert len(rig.records(EVENT_JUDGMENT)) == 1
    assert len(rig.records(EVENT_HORMONE_TRIGGERED)) == int(direct)
    if order == "recalled":
        assert not rig.records(EVENT_EMPATHY)
        assert not await heart._empathy_focus.active()
        return
    assert len(rig.sent) == 1
    assert ("inbox", incoming.id) in await heart._empathy_focus.sources()
    [event] = rig.records(EVENT_EMPATHY)
    assert event.visibility == VisibilityScope.PRIVATE
    assert event.metadata["source_kind"] == "inbox"
    assert event.metadata["source_record_id"] == incoming.id
    assert event.metadata["empathy_affinity"] == 80
    assert event.metadata["rise"] == pytest.approx(0.252 * 0.6 * 0.8 if direct else 0.252)
    if direct:
        [trigger] = rig.records(EVENT_HORMONE_TRIGGERED)
        assert trigger.metadata["kind"] == "anger"
        assert trigger.metadata["rise"] == pytest.approx(0.7 * 0.9 * HormonesConfig().base_amount)
    else:
        assert "低落 0.25" in heart.describe_state()
        await env.say(rig, "后来呢")
        replyer = [r for r in organs.requests if r.organ_id == "replyer"][-1]
        state = current_state(replyer)
        assert "低落" in state and "替对方难过" in state and "心情 -0.13" in state


async def test_retained_inbox_source_restores_and_recall_removes_effect(env: Env) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, _, _ = env.build(['{"others":[],"toward_me":[]}'], inbox_store=store)
    number = rig.timeline.get_latest_id() + 10
    source = _incoming(store, rig, number)
    assert source.id > rig.timeline.get_latest_id()
    await _retain(rig, source)
    await _adopt(rig, source)
    await _adopt(rig, source)
    [event] = rig.records(EVENT_EMPATHY)
    assert event.visibility == VisibilityScope.PRIVATE
    assert event.metadata["source_kind"] == "inbox"
    assert event.metadata["source_record_id"] == source.id
    assert event.metadata["rise"] == pytest.approx(0.252)
    assert rig.records(EVENT_MESSAGE) == []
    assert store.get_focus_records([source.id])[source.id].content == source.content
    await env.say(rig, "后来呢")
    replyer = [r for r in rig.organs.requests if r.organ_id == "replyer"][-1]
    state = current_state(replyer)
    assert "低落" in state and "替对方难过" in state and "心情 -0.13" in state
    recovered, _, _ = env.build([], inbox_store=store)
    assert "低落 0.25" in recovered.heartbeat.describe_state()
    message = store.get_message_by_id(source.id)
    assert message is not None
    store.mark_recalled(message.conversation, str(number))
    assert not await recovered.heartbeat._empathy_focus.active()
    restarted, _, _ = env.build([], inbox_store=store)
    assert "低落 0.00" in restarted.heartbeat.describe_state()
    assert restarted.records(EVENT_EMPATHY) == [event]


async def test_legacy_evidence_round_trip_does_not_guess_store(env: Env) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, _, _ = env.build([], inbox_store=store)
    local = rig.timeline.append(EVENT_MESSAGE, "难过", ActorType.USER, metadata={"person_id": 1})
    inbox = _incoming(store, rig, local.id)
    assert inbox.id == local.id
    await _retain(rig, inbox)
    [pending] = await rig.heartbeat._conversation.judgment_triggers(_sad_judgment(), (inbox,), 1)
    metadata = pending.to_metadata()
    del metadata["source_kind"]
    legacy = rig.timeline.append(EVENT_EMPATHY, "archive", ActorType.ME, metadata=metadata)
    restored = HormoneTrigger.from_metadata(legacy.metadata)
    assert restored is not None and restored.source_kind is None
    assert restored.to_metadata() == metadata
    assert HormoneTrigger.from_metadata({**metadata, "source_kind": "invalid"}) is None
    restarted, _, _ = env.build([], inbox_store=store)
    focus = restarted.heartbeat._empathy_focus
    assert set(await focus.sources()) == {("timeline", local.id), ("inbox", inbox.id)}
    assert not focus.active_sync()
    assert not await focus.active()
    assert restarted.records(EVENT_EMPATHY) == [legacy]


async def test_retired_switch_keeps_old_and_new_inbox_and_local_empathy(env: Env) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, _, _ = env.build([], inbox_store=store)
    original = _incoming(store, rig, 1)
    await _retain(rig, original)
    await _adopt(rig, original)
    [event] = rig.records(EVENT_EMPATHY)
    assert await rig.heartbeat._empathy_focus.active()

    config = HeartbeatConfig.model_validate({"focus_working_memory_enabled": False})
    restarted, _, _ = env.build([SAD], inbox_store=store, config=config)
    focus = restarted.heartbeat._empathy_focus
    assert focus.active_sync() == await focus.active()
    assert (await focus.active())[0].source_record_id == original.id
    another = _incoming(store, restarted, 2)
    assert another.id != original.id
    await _retain(restarted, another)
    await _adopt(restarted, another)
    events = restarted.records(EVENT_EMPATHY)
    assert len(events) == 2 and events[0] == event
    assert (await focus.active())[0].source_record_id == another.id
    await env.say(restarted, "我很难过")
    [local] = await focus.active()
    assert local.source_kind == "timeline" and local.rise > 0
    assert focus.active_sync() == (local,)


async def test_ambiguous_batch_and_eviction_before_recording(env: Env) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, _, _ = env.build([], inbox_store=store, config=HeartbeatConfig(working_memory_retain=1))
    local = rig.timeline.append(EVENT_MESSAGE, "难过", ActorType.USER, metadata={"person_id": 1})
    inbox = _incoming(store, rig, local.id)
    await _retain(rig, inbox)
    explicit = parse_judgment(SAD.replace('"subject"', f'"source_record_id":{inbox.id}, "subject"'))
    assert explicit is not None
    evaluate = rig.heartbeat._conversation.judgment_triggers
    assert not await evaluate(explicit, (inbox, local), 1)
    [pending] = await evaluate(explicit, (inbox,), 1)
    env.clock.advance(timedelta(seconds=1))
    newer = rig.timeline.append("agenda_added", "next", ActorType.ME)
    await _retain(rig, newer)
    await rig.heartbeat._record_triggers([pending])
    assert not rig.records(EVENT_EMPATHY)
    assert not await rig.heartbeat._empathy_focus.active([pending])


async def test_same_number_sources_are_independently_eligible_and_deduplicated(env: Env) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    config = HeartbeatConfig(working_memory_capacity=20, working_memory_retain=5)
    rig, _, _ = env.build([], inbox_store=store, config=config)
    local = rig.timeline.append(EVENT_MESSAGE, "难过", ActorType.USER, metadata={"person_id": 1})
    env.clock.advance(timedelta(seconds=1))
    inbox = _incoming(store, rig, local.id)
    assert inbox.id == local.id
    await _adopt(rig, inbox)
    assert not rig.records(EVENT_EMPATHY)
    await _adopt(rig, local)
    await _retain(rig, inbox)
    await _adopt(rig, inbox)
    await _adopt(rig, local)
    await _adopt(rig, inbox)
    assert [r.metadata["source_kind"] for r in rig.records(EVENT_EMPATHY)] == ["timeline", "inbox"]
    [latest] = await rig.heartbeat._empathy_focus.active()
    assert latest.source_kind == "inbox"
    for _ in range(config.working_memory_retain):
        rig.timeline.append("agenda_added", "next", ActorType.ME)
    [remaining] = await rig.heartbeat._empathy_focus.active()
    assert remaining == latest
    assert not await rig.heartbeat._conversation.judgment_triggers(_sad_judgment(), (local,), 1)


async def test_latest_original_wins_across_stores_even_if_adopted_first(env: Env) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, _, _ = env.build([], inbox_store=store)
    local = rig.timeline.append(EVENT_MESSAGE, "难过", ActorType.USER, metadata={"person_id": 1})
    env.clock.advance(timedelta(seconds=1))
    inbox = _incoming(store, rig, 1)
    assert local.id > inbox.id
    await _retain(rig, inbox)
    await _adopt(rig, inbox)
    await _adopt(rig, local)
    [latest] = await rig.heartbeat._empathy_focus.active()
    assert latest.source_kind == "inbox"
    assert latest.rise == pytest.approx(0.252)
    rig.heartbeat.focus_memory_store.discard_missing_items([("inbox", inbox.id)])
    [remaining] = await rig.heartbeat._empathy_focus.active()
    assert remaining.source_kind == "timeline"


@pytest.mark.parametrize("enabled", [True, False])
async def test_inbox_respects_empathy_independently_of_legacy_memory_switch(
    env: Env, enabled: bool
) -> None:
    store = InboxStore(env.tmp_path / "aureus.db", env.clock)
    rig, _, _ = env.build(
        [],
        inbox_store=store,
        config=HeartbeatConfig.model_validate({"working_memory_enabled": enabled}),
        empathy=EmpathyConfig(enabled=not enabled),
    )
    source = _incoming(store, rig, 1)
    await _retain(rig, source)
    await _adopt(rig, source)
    assert bool(rig.records(EVENT_EMPATHY)) is not enabled
    assert bool(await rig.heartbeat._empathy_focus.active()) is not enabled
