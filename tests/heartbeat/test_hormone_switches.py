"""Adoption and next-turn effects of hormone switches (D69, D73, D400)."""

import json

import pytest

from aureus.common import BodyConfig, EmpathyConfig, HormonesConfig, MoodConfig, PeopleConfig
from aureus.feedback import COMMITMENT_KEPT, FeedbackStore, Outcome
from aureus.heartbeat.events import EVENT_EMPATHY, EVENT_HORMONE_TRIGGERED, EVENT_JUDGMENT
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.people import AffinityBook, AffinityReason
from tests.heartbeat.test_hormones_flow import Env
from tests.heartbeat.test_hormones_flow import env as env
from tests.heartbeat.test_judging_flow import CALENDAR, CHANNEL
from tests.planner_fixtures import is_reply_review
from tests.prompt_assertions import current_state

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize(
    ("stimulus", "kind", "reason", "sign"),
    [
        ("offense", "anger", "被冒犯了", -1),
        ("praise", "joy", "被夸了", 1),
        ("rejection", "hurt", "被拒绝或冷落了", -1),
    ],
)
async def test_direct_switch_controls_next_turn_mood(
    env: Env, stimulus: str, kind: str, reason: str, sign: int, enabled: bool
) -> None:
    item = {"kind": stimulus, "intensity": 1, "confidence": 1}
    report = json.dumps({"others": [], "toward_me": [item]})
    config = HormonesConfig.model_validate({f"{kind}_enabled": enabled})
    rig, _ = env.build(
        [report, report, '{"others": [], "toward_me": []}'],
        hormone_config=config,
        body_config=BodyConfig(stress_enabled=False),
        with_mood=True,
    )

    # Freeze the clock so that the second rise is exactly 0.30 after repeat decay.
    for text, magnitude in (("第一次", 0.0), ("第二次", 0.20), ("后来呢", 0.35)):
        await rig.exchange(text)
        planner, replyer, review = rig.organs.requests[-3:]
        assert is_reply_review(review)
        assert (planner.organ_id, replyer.organ_id) == ("planner", "replyer")
        expected = sign * magnitude if enabled and magnitude else 0.0
        for request in (planner, replyer):
            state = current_state(request)
            assert f"心情 {expected:+.2f}" in state
            assert (reason in state) is (expected != 0)
            assert ("谨慎状态" in state) is (expected < -0.30)
            assert ("允许质疑、反驳" in state) is (kind == "anger" and expected < -0.30)
            assert ("回复长度上限调整为" in state) is (kind == "hurt" and expected < -0.30)

    assert len(rig.records(EVENT_JUDGMENT)) == 3
    events = rig.records(EVENT_HORMONE_TRIGGERED)
    assert [event.metadata["kind"] for event in events] == ([kind, kind] if enabled else [])
    assert [event.metadata["rise"] for event in events] == ([0.4, 0.3] if enabled else [])
    mood = await rig.heartbeat._async_read_mood(None, viewer_is_user=True)
    assert mood is not None
    assert mood.valence == pytest.approx(sign * 0.35 if enabled else 0.0)
    assert mood.cautious is (enabled and sign < 0)


@pytest.mark.parametrize(
    "config",
    [
        HormonesConfig(),
        HormonesConfig(hurt_enabled=False),
        HormonesConfig(surprise_enabled=False),
        HormonesConfig(enabled=False),
    ],
    ids=["enabled", "hurt-off", "surprise-off", "master-off"],
)
async def test_switches_preserve_affinity_and_feedback_outcomes(
    env: Env, config: HormonesConfig
) -> None:
    report = (
        '{"others": [{"subject": "sender", "emotion": "hurt", "intensity": 1, "confidence": 1}],'
        '"toward_me": [{"kind": "rejection", "intensity": 1, "confidence": 1},'
        '{"kind": "praise", "intensity": 1, "confidence": 1}]}'
    )
    db_path = env.tmp_path / "aureus.db"
    affinity = AffinityBook(db_path, env.clock, PeopleConfig(), CALENDAR, min_confidence=0.3)
    feedback = FeedbackStore(db_path, clock=env.clock)
    affinity.open()
    feedback.open()
    try:
        rig, hormones = env.build(
            [report],
            hormone_config=config,
            body_config=BodyConfig(stress_enabled=False),
            with_mood=True,
            empathy=EmpathyConfig(),
            affinity=affinity,
            feedback=feedback,
        )
        await rig.exchange("我很难过，你很棒，但我拒绝。")
        [judgment] = rig.records(EVENT_JUDGMENT)
        user = env.people[0].find(CHANNEL, "local")
        assert user is not None
        history = affinity.history(user.id)
        assert any(
            change.reason is AffinityReason.REJECTION
            and change.delta < 0
            and change.source_record_id == judgment.id
            for change in history
        )
        hurt = config.enabled and config.hurt_enabled
        direct = [event.metadata["kind"] for event in rig.records(EVENT_HORMONE_TRIGGERED)]
        assert direct == (["hurt"] if hurt else []) + (["joy"] if config.enabled else [])
        assert [e.metadata["kind"] for e in rig.records(EVENT_EMPATHY)] == (
            ["hurt"] if hurt else []
        )
        before = await rig.heartbeat._async_read_mood(user.id, viewer_is_user=True)
        assert before is not None
        assert ("替对方难过" in before.summary) is hurt

        assert feedback.confidence(COMMITMENT_KEPT).samples == 0
        feedback_id = feedback.record_expectation(COMMITMENT_KEPT, 0.9, judgment.id)
        outcome = feedback.record_outcome(feedback_id, Outcome.FAILURE)
        settle = FeedbackHormones(hormones, rig.heartbeat._mood, rig.timeline, env.clock)
        await settle.record_async(outcome)
        triggers = [
            event.metadata
            for event in rig.records(EVENT_HORMONE_TRIGGERED)
            if event.metadata.get("feedback_id") == feedback_id
        ]
        surprise = config.enabled and config.surprise_enabled
        assert [item["kind"] for item in triggers] == (["hurt"] if hurt else []) + (
            ["surprise"] if surprise else []
        )
        assert all(item["rise"] == 0.4 for item in triggers)
        if surprise:
            assert triggers[-1]["surprise_direction"] == -1
        assert affinity.history(user.id) == history
        assert feedback.get(feedback_id) == outcome and outcome.outcome is Outcome.FAILURE
        confidence = feedback.confidence(COMMITMENT_KEPT)
        assert confidence.samples == 1 and confidence.insufficient
        assert confidence.value == pytest.approx(0.45)
        after = await rig.heartbeat._async_read_mood(user.id, viewer_is_user=True)
        assert after is not None
        # R69/D73 applies one cap to the failure and its own hurt. Surprise carries no mood.
        policy = MoodConfig()
        assert policy.failure_amount == 0.10 and policy.max_single_change == 0.20
        if hurt:
            assert policy.failure_amount + policy.hormone_weight * triggers[0][
                "rise"
            ] == pytest.approx(0.30)
        expected = policy.max_single_change if hurt else policy.failure_amount
        assert after.valence - before.valence == pytest.approx(-expected)
    finally:
        feedback.close()
        affinity.close()
