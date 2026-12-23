"""D439: compare real wake paths with the same running mood and clock."""

import threading
from datetime import timedelta

import pytest

from aureus.common import BodyConfig, HormonesConfig, MoodConfig
from aureus.feedback import COMMITMENT_KEPT, Outcome
from aureus.heartbeat.events import EVENT_HORMONE_TRIGGERED, EVENT_MOOD_CAUTION_CHANGED
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.hormones import HormoneKind, Hormones, HormoneTrigger
from aureus.organs import CallAttempt
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope
from tests.heartbeat import test_mood_flow
from tests.heartbeat.test_hormones_flow import Env
from tests.heartbeat.test_hormones_flow import env as env
from tests.heartbeat.test_judging_flow import NOW
from tests.prompt_assertions import current_state

pytestmark = pytest.mark.asyncio
mood_env = test_mood_flow.env
HALF_LIFE = timedelta(seconds=MoodConfig().half_life_seconds)
OFFENSE = '{"others":[],"toward_me":[{"kind":"offense","intensity":1,"confidence":1}]}'
NO_STRESS = BodyConfig(stress_enabled=False)


def _trigger(rise: float, *, empathy: bool = False) -> HormoneTrigger:
    return HormoneTrigger(
        HormoneKind.ANGER,
        rise,
        NOW,
        1,
        "offense",
        1,
        VisibilityScope.PRIVATE,
        empathy_for="sender" if empathy else None,
    )


@pytest.mark.parametrize("count", [999, 1000, 1001])
async def test_wake_recovers_all_in_window_triggers(env: Env, count: int) -> None:
    rig, _ = env.build([], with_mood=True)
    running = rig.heartbeat._mood
    assert running is not None
    # Losing the first event changes both valence and the initial caution decision.
    triggers = [_trigger(0.4), *[_trigger(0.0004)] * (count - 1)]
    for trigger in triggers:
        rig.timeline.append(
            EVENT_HORMONE_TRIGGERED, "test", ActorType.ME, metadata=trigger.to_metadata()
        )
    running.add_triggers(triggers, NOW)
    await rig.heartbeat.shut_down()
    env.clock.advance(timedelta(hours=1))
    expected = running.read(env.clock.now())
    assert expected.cautious
    resumed, _ = env.build([], with_mood=True)
    assert await resumed.heartbeat._async_read_mood(None, viewer_is_user=True) == expected


@pytest.mark.parametrize("master_off", [True, False])
async def test_disable_then_reenable_preserves_decay_and_caution(
    env: Env, master_off: bool
) -> None:
    rig, _ = env.build([OFFENSE, OFFENSE], with_mood=True, body_config=NO_STRESS)
    await rig.exchange("first")
    await rig.exchange("second")
    running = rig.heartbeat._mood
    assert running is not None
    initial = await rig.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert initial is not None and initial.cautious
    assert initial.valence == pytest.approx(-0.35)
    await rig.heartbeat.shut_down()

    env.clock.advance(HALF_LIFE)
    off, hormones = env.build(
        [OFFENSE],
        enabled=not master_off,
        hormone_config=HormonesConfig(
            anger_enabled=False, anger_half_life_seconds=HALF_LIFE.total_seconds()
        ),
        with_mood=True,
        body_config=NO_STRESS,
    )
    if hormones is not None:
        assert len(hormones.triggers) == 2
        assert hormones.level(HormoneKind.ANGER, env.clock.now()) == 0
    expected = running.read(env.clock.now())
    assert expected.valence == pytest.approx(-0.175) and expected.cautious
    assert await off.heartbeat._async_read_mood(None, viewer_is_user=True) == expected
    await off.exchange("while disabled")
    assert "谨慎状态" in current_state(off.organs.requests[-1])
    assert len(off.records(EVENT_HORMONE_TRIGGERED)) == 2
    assert await off.heartbeat._async_read_mood(None, viewer_is_user=True) == expected
    await off.heartbeat.shut_down()

    env.clock.advance(HALF_LIFE)
    resumed, _ = env.build([OFFENSE], with_mood=True, body_config=NO_STRESS)
    recovered = await resumed.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert recovered is not None and recovered == running.read(env.clock.now())
    assert not recovered.cautious
    await resumed.exchange("after re-enable")
    assert len(resumed.records(EVENT_HORMONE_TRIGGERED)) == 3
    await resumed.heartbeat.shut_down()
    again, _ = env.build([], with_mood=True)
    later = await again.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert later is not None and -0.30 < later.valence < -0.15 and not later.cautious
    transitions = again.records(EVENT_MOOD_CAUTION_CHANGED)
    assert [event.metadata["cautious"] for event in transitions] == [True, False]
    assert all(event.visibility is VisibilityScope.PRIVATE for event in transitions)


async def test_cutoff_expires_without_a_new_trigger_and_excludes_empathy(env: Env) -> None:
    rig, _ = env.build([], with_mood=True)
    mood = rig.heartbeat._mood
    assert mood is not None and mood.lookback() == timedelta(hours=48)
    await rig.heartbeat._record_triggers([_trigger(0.4)])
    for _ in range(2):
        rig.timeline.append(
            EVENT_HORMONE_TRIGGERED,
            "legacy empathy",
            ActorType.ME,
            metadata=_trigger(0.4, empathy=True).to_metadata(),
        )
    await rig.heartbeat.shut_down()
    env.clock.advance(mood.lookback() - timedelta(microseconds=1))
    render = mood.prepare_reading(
        env.clock.now(), (), stress_level=0.0, person_id=None, viewer_is_user=True
    )
    for offset in (-1, 0, 1):
        now = env.clock.now()
        resumed, _ = env.build([], with_mood=True)
        baseline = await resumed.heartbeat._async_read_mood(None, viewer_is_user=True)
        assert baseline is not None and baseline == mood.read(now) == render(now, ())
        assert baseline.valence == pytest.approx(-0.2 / 256 if offset <= 0 else 0)
        await resumed.heartbeat.shut_down()
        env.clock.advance(timedelta(microseconds=1))


async def test_background_wake_reads_bounded_history_off_loop(
    mood_env: test_mood_flow.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, _ = mood_env.build()
    await rig.heartbeat._record_triggers([_trigger(0.4)])
    await rig.heartbeat.shut_down()
    resumed, mood = mood_env.build(wake=False)
    assert mood is not None
    query = resumed.timeline.query
    loop_thread = threading.get_ident()
    seen: list[TimelineQuery] = []

    def inspect_query(spec: TimelineQuery) -> list[TimelineRecord]:
        if spec.event_type == EVENT_HORMONE_TRIGGERED:
            assert threading.get_ident() != loop_thread
            seen.append(spec)
        return query(spec)

    monkeypatch.setattr(resumed.timeline, "query", inspect_query)
    resumed.heartbeat.request_stop()
    await resumed.heartbeat.run()
    assert seen and seen[0].since_time == mood_env.clock.now() - mood.lookback()
    assert mood.read(mood_env.clock.now()).valence == pytest.approx(-0.2)


async def test_observation_does_not_change_caution_and_mixed_inputs_survive_restart(
    mood_env: test_mood_flow.Env,
) -> None:
    rig, mood = mood_env.build()
    assert mood is not None
    await rig.heartbeat._record_triggers([_trigger(0.2)])
    mood_env.tasks(Outcome.FAILURE, 1)
    failed = CallAttempt(
        model="fake",
        provider="fake",
        prompt_tokens=1,
        completion_tokens=0,
        succeeded=False,
        failure_reason="test",
    )
    for _ in range(BodyConfig().stress_window_calls // 2):
        rig.ledger.record("replyer", [failed])
    await rig.heartbeat._read_body()
    assert "谨慎中" in rig.heartbeat.describe_state()
    assert "谨慎中" in await rig.heartbeat.async_describe_state()
    assert not mood.cautious
    assert not rig.records(EVENT_MOOD_CAUTION_CHANGED)
    initial = await rig.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert initial is not None and initial.valence == pytest.approx(-0.35) and initial.cautious
    mood_env.clock.advance(HALF_LIFE)
    running = await rig.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert running is not None and running.valence == pytest.approx(-0.25) and running.cautious
    await rig.heartbeat.shut_down()
    restarted, _ = mood_env.build()
    await restarted.heartbeat._read_body()
    assert await restarted.heartbeat._async_read_mood(None, viewer_is_user=True) == running
    await restarted.heartbeat.shut_down()
    disabled, _ = mood_env.build(mood_enabled=False)
    assert await disabled.heartbeat._async_read_mood(None, viewer_is_user=True) is None
    assert len(disabled.records(EVENT_MOOD_CAUTION_CHANGED)) == 1


@pytest.mark.parametrize(
    ("expected", "count", "delta"), [(0.5, 1, -0.20), (0.2, 1, -0.15), (0.5, 2, -0.40)]
)
async def test_one_miss_one_cap(
    mood_env: test_mood_flow.Env, expected: float, count: int, delta: float
) -> None:
    rig, mood = mood_env.build()
    assert mood is not None and mood_env.feedback is not None
    await rig.heartbeat._record_triggers([_trigger(0.18)])
    sink = FeedbackHormones(rig.heartbeat._hormones, mood, rig.timeline, mood_env.clock)
    for _ in range(count):
        source = rig.timeline.append("synthetic_task", "task", ActorType.ME)
        key = mood_env.feedback.record_expectation(COMMITMENT_KEPT, expected, source.id)
        await sink.record_async(mood_env.feedback.record_outcome(key, Outcome.FAILURE))
    reading = await rig.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert reading is not None
    assert reading.valence == pytest.approx(-0.09 + delta)
    assert reading.cautious == (count == 2)
    await rig.heartbeat.shut_down()
    mood_env.clock.advance(HALF_LIFE)
    resumed, _ = mood_env.build()
    half = await resumed.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert half is not None
    assert half.valence == pytest.approx((-0.09 + delta) / 2)
    assert half.cautious == reading.cautious


async def test_disabled_hurt_keeps_outcome(mood_env: test_mood_flow.Env) -> None:
    rig, mood = mood_env.build()
    assert mood is not None and mood_env.feedback is not None
    for enabled in (True, False):
        hormones = Hormones(HormonesConfig(hurt_enabled=enabled))
        sink = FeedbackHormones(hormones, mood, rig.timeline, mood_env.clock)
        source = rig.timeline.append("synthetic_task", "task", ActorType.ME)
        key = mood_env.feedback.record_expectation(COMMITMENT_KEPT, 0.5, source.id)
        await sink.record_async(mood_env.feedback.record_outcome(key, Outcome.FAILURE))
        assert bool(hormones.level(HormoneKind.HURT, mood_env.clock.now())) == enabled
        if enabled:
            mood_env.clock.advance(HALF_LIFE)
    reading = await rig.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert reading is not None and reading.valence == pytest.approx(-0.20 / 2 - 0.10)
    await rig.heartbeat.shut_down()
    resumed, _ = mood_env.build()
    assert await resumed.heartbeat._async_read_mood(None, viewer_is_user=True) == reading


async def test_replay_preserves_caution(mood_env: test_mood_flow.Env) -> None:
    rig, _ = mood_env.build()
    assert mood_env.feedback is not None
    key = mood_env.feedback.record_expectation(COMMITMENT_KEPT, 0.5, 1)
    mood_env.feedback.record_outcome(key, Outcome.FAILURE)
    # An old trigger can match both time and source, yet lack a feedback ID.
    legacy = _trigger(0.25)
    assert "feedback_id" not in legacy.to_metadata()
    rig.timeline.append(
        EVENT_HORMONE_TRIGGERED, "legacy trigger", ActorType.ME, metadata=legacy.to_metadata()
    )
    await rig.heartbeat.shut_down()
    resumed, _ = mood_env.build()
    reading = await resumed.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert reading is not None and reading.valence == pytest.approx(-0.225)
    assert not reading.cautious and not resumed.records(EVENT_MOOD_CAUTION_CHANGED)
