"""反馈预期差改变真实浓度，并通过时间线保留依据。"""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import HormonesConfig, MoodConfig
from aureus.feedback import (
    COMMITMENT_KEPT,
    PROACTIVE_CONTACT,
    FeedbackError,
    FeedbackStore,
    Outcome,
)
from aureus.feedback.store import SELF_TALK_CONTINUATION
from aureus.heartbeat import heartbeat_flow
from aureus.heartbeat.events import EVENT_HORMONE_TRIGGERED, EVENT_MESSAGE
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.hormones import HormoneKind, Hormones, make_triggers_from_feedback
from aureus.mood import Mood
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_hormones_behavior import Env
from tests.heartbeat.test_hormones_behavior import env as env


@pytest.mark.asyncio
@pytest.mark.parametrize("category", [PROACTIVE_CONTACT, COMMITMENT_KEPT, SELF_TALK_CONTINUATION])
@pytest.mark.parametrize(
    ("expected", "outcome", "kind"),
    [(0.9, Outcome.FAILURE, HormoneKind.HURT), (0.2, Outcome.SUCCESS, HormoneKind.JOY)],
)
async def test_resolved_feedback_changes_hormones_once(
    env: Env, tmp_path: Path, category: str, expected: float, outcome: Outcome, kind: HormoneKind
) -> None:
    rig, hormones = env.build([], config=HormonesConfig(surprise_at=0.35))
    assert hormones is not None
    timeline = rig.timeline
    source = timeline.append(EVENT_MESSAGE, "合成反馈来源", ActorType.ME)
    store = FeedbackStore(tmp_path / "aureus.db", clock=env.clock)
    store.open()
    try:
        feedback_id = store.record_expectation(category, expected, source.id)
        settle = FeedbackHormones(hormones, None, timeline, env.clock)
        await settle.record_async(store.record_outcome(feedback_id, outcome))
        with pytest.raises(FeedbackError, match="只能补写一次"):
            store.record_outcome(feedback_id, outcome)
        assert store.latest_outcome_category() == category
        assert hormones.level(kind, env.clock.now()) > 0
        assert hormones.effects(env.clock.now(), person_id=None, viewer_is_user=True).surprised
        assert await rig.heartbeat._surprised()
        events = rig.records(EVENT_HORMONE_TRIGGERED)
        assert {event.metadata["kind"] for event in events} == {kind.value, "surprise"}
        assert len(events) == 2
        assert all(event.visibility is VisibilityScope.PRIVATE for event in events)
        assert all(event.metadata["feedback_category"] == category for event in events)
        env.clock.advance(timedelta(seconds=1))
        restarted, restored = env.build([], config=HormonesConfig(surprise_at=0.35))
        assert restored is not None
        assert restored.level(kind, env.clock.now()) == hormones.level(kind, env.clock.now())
        assert len(restarted.records(EVENT_HORMONE_TRIGGERED)) == 2
    finally:
        store.close()


KEY = ConversationKey("terminal", "", "local", "local")


@pytest.mark.asyncio
@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("elapsed_halves", [0, 1])
async def test_surprise_keeps_direction(
    env: Env, tmp_path: Path, sign: int, elapsed_halves: int
) -> None:
    # Isolate surprise from the joy/hurt that the same settlement normally carries.
    config = HormonesConfig(joy_enabled=False, hurt_enabled=False)
    rig, hormones = env.build([], config=config)
    assert hormones is not None
    mood = Mood(MoodConfig())
    settle = FeedbackHormones(hormones, mood, rig.timeline, env.clock)
    store = FeedbackStore(tmp_path / "aureus.db", clock=env.clock)
    store.open()
    try:

        async def record(direction: int) -> None:
            source = rig.timeline.append(EVENT_MESSAGE, "合成来源", ActorType.ME)
            identifier = store.record_expectation(COMMITMENT_KEPT, float(direction < 0), source.id)
            result = Outcome.SUCCESS if direction > 0 else Outcome.FAILURE
            await settle.record_async(store.record_outcome(identifier, result))
            event = hormones.triggers[-1]
            assert event.feedback_id == identifier and event.surprise_direction == direction
            assert event.rise == config.max_single_rise == 0.4

        await record(sign)
        heart = rig.heartbeat
        single = heartbeat_flow.expression(heart, KEY)
        assert single.affect.surprise == sign * 0.4
        assert single.affect.positive == max(sign * 0.4, 0)
        assert single.affect.negative == max(-sign * 0.4, 0)
        assert (single.pace(1.0) < 1.0) is (sign > 0)
        assert single.emoji_threshold(0.5) == pytest.approx(0.5 if sign > 0 else 0.532)
        assert (single.emoji_cooldown(60) < 60) is (sign > 0)
        assert not single.affect.cooling and not await heart._surprised()
        assert config.surprise_at == 0.5
        env.clock.advance(timedelta(seconds=elapsed_halves * config.surprise_half_life_seconds))
        await record(-sign)
        levels = heart._hormone_levels(())
        assert levels and levels["surprise"] == pytest.approx(0.4 * (1 + 0.5**elapsed_halves))
        assert await heart._surprised()
        combined = heartbeat_flow.expression(heart, KEY)
        assert combined.affect.surprise == pytest.approx(sign * 0.4 * (0.5**elapsed_halves - 1))
        reading = mood.read(env.clock.now())
        assert reading.valence == 0 and not reading.cautious
        assert not rig.organs.requests
        restarted, restored = env.build([], config=config)
        assert restored and set(restored.triggers) == set(hormones.triggers)
        assert await restarted.heartbeat._surprised()
        assert heartbeat_flow.expression(restarted.heartbeat, KEY) == combined
        assert restarted.heartbeat._hormone_levels(()) == levels
        assert len(restarted.records(EVENT_HORMONE_TRIGGERED)) == 2
    finally:
        store.close()


def test_unknown_direction_and_switches_preserve_attention_contract(env: Env) -> None:
    config = HormonesConfig()
    now = env.clock.now()
    _, surprise = make_triggers_from_feedback(
        expected=1,
        succeeded=False,
        source_record_id=1,
        source_visibility=VisibilityScope.PRIVATE,
        now=now,
        config=config,
    )
    legacy = surprise.to_metadata()
    del legacy["surprise_direction"]
    legacy["reason"] = "意外顺利"
    hormones = Hormones(config)
    assert hormones.restore([legacy, {**legacy, "surprise_direction": True}], now) == 2
    assert hormones.level(HormoneKind.SURPRISE, now) == pytest.approx(0.8)
    assert hormones.surprise_for_expression(now) == 0
    positive = replace(surprise, surprise_direction=1)
    hormones.add([surprise] * 4 + [positive] * 3, now)
    assert hormones.level(HormoneKind.SURPRISE, now) == 1.0
    assert hormones.surprise_for_expression(now) == pytest.approx(-0.4)
    for disabled in (HormonesConfig(enabled=False), HormonesConfig(surprise_enabled=False)):
        off = Hormones(disabled)
        off.restore([surprise.to_metadata()], now)
        assert off.level(HormoneKind.SURPRISE, now) == 0
        assert off.surprise_for_expression(now) == 0


@pytest.mark.asyncio
async def test_restart_recovers_live_bound_channel_from_legacy_inbound_row(env: Env) -> None:
    rig, _ = env.build([])
    await rig.exchange("打开终端留下的真实来源")
    rig.timeline.append(
        EVENT_MESSAGE,
        "离线通道消息",
        ActorType.USER,
        "owner",
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "other", "trust": "verified_user"},
    )
    restarted, _ = env.build([])
    target = restarted.heartbeat._last_user_contact
    assert target is not None
    assert target.channel == "terminal"
    assert target.sender_id == "local"


@pytest.mark.asyncio
async def test_two_unexpected_outcomes_skip_the_default_fatigue_wait(
    env: Env, tmp_path: Path
) -> None:
    rig, hormones = env.build([])
    heartbeat = rig.heartbeat
    assert hormones is not None and heartbeat._body is not None
    source = rig.timeline.append(EVENT_MESSAGE, "合成反馈来源", ActorType.ME)
    assert heartbeat.submit(
        Perception(
            "terminal",
            "friend",
            "冒泡",
            VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_CONTACT,
        )
    )
    await heartbeat._take_in_perceptions()
    reading = heartbeat._body.read()
    heartbeat._reading = replace(reading, fatigue=replace(reading.fatigue, high=True))
    assert await heartbeat._batch_wait_remaining() > 0

    store = FeedbackStore(tmp_path / "aureus.db", clock=env.clock)
    store.open()
    try:
        settle = FeedbackHormones(hormones, None, rig.timeline, env.clock)
        for category in (COMMITMENT_KEPT, PROACTIVE_CONTACT):
            feedback_id = store.record_expectation(category, 0.9, source.id)
            await settle.record_async(store.record_outcome(feedback_id, Outcome.FAILURE))
        assert await heartbeat._batch_wait_remaining() == 0
    finally:
        store.close()
