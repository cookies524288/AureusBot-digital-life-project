"""D443: category history affects the next expectation and its emotional consequences."""

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.feedback import COMMITMENT_KEPT, PROACTIVE_CONTACT, FeedbackStore, Outcome
from aureus.feedback.store import SELF_TALK_CONTINUATION
from aureus.heartbeat.events import (
    EVENT_HORMONE_TRIGGERED,
    EVENT_INITIATIVE_CONSIDERED,
    EVENT_MESSAGE,
)
from aureus.heartbeat.perception import TrustLevel
from aureus.hormones import HormoneKind
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat import test_initiative_flow
from tests.heartbeat.test_hormones_flow import Env
from tests.heartbeat.test_hormones_flow import env as env

initiative_env = test_initiative_flow.env


@pytest.fixture
def store(tmp_path: Path, env: Env) -> Iterator[FeedbackStore]:
    feedback = FeedbackStore(tmp_path / "aureus.db", clock=env.clock)
    feedback.open()
    try:
        yield feedback
    finally:
        feedback.close()


def test_only_last_fifty_known_results_in_same_category_count(store: FeedbackStore) -> None:
    category = SELF_TALK_CONTINUATION
    store.record_outcome(store.record_expectation(COMMITMENT_KEPT, 0.5), Outcome.SUCCESS)
    assert store.confidence(category).value is None
    for index in range(51):
        record = store.record_expectation(category, 0.5)
        store.record_outcome(record, Outcome.SUCCESS if index in (0, 1) else Outcome.FAILURE)
        store.record_expectation(category, 0.5)
    reading = store.confidence(category)
    assert reading.samples == 50 and not reading.insufficient
    assert reading.value == pytest.approx(1 / 50)
    assert store.confidence(COMMITMENT_KEPT).value == pytest.approx(0.55)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("successes", "failures", "expected"),
    [(0, 0, 0.5), (0, 1, 0.45), (0, 9, 0.05), (0, 10, 0.0), (10, 0, 1.0)],
)
async def test_same_success_changes_mood_by_its_expectation_gap(
    env: Env, store: FeedbackStore, successes: int, failures: int, expected: float
) -> None:
    category = SELF_TALK_CONTINUATION
    for outcome in [Outcome.SUCCESS] * successes + [Outcome.FAILURE] * failures:
        store.record_outcome(store.record_expectation(category, 0.5), outcome)
    reading = store.confidence(category)
    assert reading.insufficient == (successes + failures < 10)
    assert reading.value == (expected if successes + failures else None)

    # Move the old outcomes outside the mood window while keeping category history.
    env.clock.advance(timedelta(days=3))
    rig, hormones = env.build([], feedback=store, with_mood=True)
    feedback = rig.heartbeat._dialogue_feedback
    mood = rig.heartbeat._mood
    assert feedback and hormones and mood
    await feedback.delivered(
        category,
        channel="terminal",
        account_id=None,
        recipient=None,
        conversation_kind=None,
        person_account="local",
        visibility=VisibilityScope.USER_ONLY,
    )
    [pending] = store.pending_dialogue()
    assert pending.expected == expected
    assert not rig.records(EVENT_HORMONE_TRIGGERED)
    assert mood.read(env.clock.now()).valence == 0
    await rig.timeline.async_append(
        EVENT_MESSAGE,
        "A response",
        ActorType.USER,
        "local",
        VisibilityScope.USER_ONLY,
        {"channel": "terminal", "trust": TrustLevel.VERIFIED_USER.value},
    )
    await feedback.settle()
    settled = store.get(pending.id)
    assert settled and settled.outcome is Outcome.SUCCESS and settled.expected == expected
    rise = min((1 - expected) * hormones.config.base_amount, hormones.config.max_single_rise)
    assert hormones.level(HormoneKind.JOY, env.clock.now()) == pytest.approx(rise)
    # Isolate hormonal valence from the shared direct contribution of one successful outcome.
    assert mood.read(env.clock.now()).valence == pytest.approx(
        min(rise * mood.config.hormone_weight, mood.config.max_single_change)
    )
    events = rig.records(EVENT_HORMONE_TRIGGERED)
    assert bool(events) == (expected < 1)
    assert all(event.metadata["feedback_id"] == pending.id for event in events)
    await feedback.settle()
    assert rig.records(EVENT_HORMONE_TRIGGERED) == events


@pytest.mark.asyncio
@pytest.mark.parametrize("prior", [Outcome.FAILURE, Outcome.SUCCESS])
async def test_confidence_alone_does_not_veto_an_eligible_contact(
    initiative_env: test_initiative_flow.Env, prior: Outcome
) -> None:
    # Hold the reason, body and channel fixed and isolate confidence from mood.
    rig = initiative_env.build(due_reminder=True)
    feedback = initiative_env.feedback
    for _ in range(10):
        feedback.record_outcome(feedback.record_expectation(PROACTIVE_CONTACT, 0.5), prior)
    await rig.exchange("你好")
    rig.sent.clear()
    await test_initiative_flow.consider(initiative_env, rig)
    [message] = rig.sent
    [decision] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert decision.metadata["sent"] is True
    assert decision.metadata["message_id"] == message.timeline_id
    expectation = feedback.get(decision.metadata["feedback_id"])
    assert expectation and expectation.source_id == message.timeline_id
    assert expectation.expected == (1.0 if prior is Outcome.SUCCESS else 0.0)
