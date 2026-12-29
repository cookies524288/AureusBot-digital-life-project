"""Keep original keys distinct across legacy timeline and current inbox batches."""

import json
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.language_runner import (
    MIN_LEARNING_MESSAGES,
    ExpressionQuality,
    TrimmedLearner,
    learn_language,
    previous_language_scope,
    trimmed_learning_sample,
)
from aureus.heartbeat.pending_learning_buffer import PendingLearningBuffer
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.memory import LanguageKind, LanguageProposal, LanguageSample
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_jargon_evidence import GROUP, SCOPE, LearningReplay
from tests.test_language_runtime import learning_samples


@pytest.fixture
def replay(tmp_path: Path) -> Iterator[LearningReplay]:
    rig = LearningReplay(tmp_path / "mixed.db")
    rig.store._old_source_scope = partial(previous_language_scope, rig.timeline)
    try:
        yield rig
    finally:
        rig.timeline.close()


def _legacy(replay: LearningReplay, sample: LanguageSample) -> LanguageSample:
    message = replay.inbox.get_visible_message(GROUP, sample.record_id)
    assert message is not None
    row = inbox_message_to_record(message)
    metadata = dict(row.metadata)
    del metadata["source_kind"]
    record = replay.timeline.append(
        "message", row.content, row.actor_type, row.actor_id, row.visibility, metadata
    )
    queued = trimmed_learning_sample(record)
    assert queued is not None and queued.sample.source_key == sample.previous_source_key
    return queued.sample


def _queue(kind: LanguageKind, samples: list[LanguageSample]) -> TrimmedLearner:
    learner = TrimmedLearner(kind, SCOPE, PendingLearningBuffer(lambda sample: sample.source_key))
    learner.pending.extend(samples)
    return learner


@pytest.mark.asyncio
async def test_legacy_extractions_retire_before_the_expression_limit(
    replay: LearningReplay,
) -> None:
    kind = LanguageKind.EXPRESSION
    samples = [replay.sample(True) for _ in range(30)]
    originals = [_legacy(replay, sample) for sample in samples[:11]]
    replay.store.observe(originals, ())
    replay.store.observe_extraction(
        kind, SCOPE, originals, {s.record_id: s.content for s in originals}, []
    )
    learner = _queue(kind, samples)
    batch = await learner.batch(replay.store)
    assert learner.pending.snapshot() == batch == samples[11:]

    async def answer(request: OrganRequest) -> OrganResponse:
        assert [item["text"] for item in learning_samples(request)] == [s.content for s in batch]
        return OrganResponse(request.organ_id, "[]")

    assert await learn_language(
        replay.store,
        "summarizer",
        answer,
        batch,
        conversation_key=SCOPE,
        minimum=MIN_LEARNING_MESSAGES,
        kinds=(kind,),
    )
    learner.pending.discard(batch)
    assert not learner.pending.snapshot()
    assert await _queue(LanguageKind.JARGON, samples).batch(replay.store) == samples
    with closing(open_connection(replay.store.database_path, read_only=True)) as db:
        extracted = db.execute(
            "SELECT source_key FROM language_extractions WHERE kind = ?", (kind,)
        )
        assert {key[0] for key in extracted} == {s.source_key for s in originals + batch}


@pytest.mark.asyncio
@pytest.mark.parametrize("prior_scope", ["same", "unknown", "other"])
async def test_pending_legacy_observations_do_not_block_fresh_work(
    replay: LearningReplay, prior_scope: str
) -> None:
    kind = LanguageKind.EXPRESSION
    samples = [replay.sample(True) for _ in range(30)]
    # Shift the original timeline IDs away from the corresponding inbox IDs.
    _legacy(replay, samples[-1])
    originals = [_legacy(replay, sample) for sample in samples[:11]]
    replay.store.observe(originals, ())
    if prior_scope != "same":
        replay.store._old_source_scope = lambda record, key: (
            None if prior_scope == "unknown" else "different"
        )
    learner = _queue(kind, samples)
    batch = await learner.batch(replay.store)
    assert batch == (samples[:20] if prior_scope == "other" else samples[11:])
    seen = []

    async def answer(request: OrganRequest) -> OrganResponse:
        seen.extend(item["text"] for item in learning_samples(request))
        return OrganResponse(request.organ_id, "[]")

    assert await learn_language(
        replay.store,
        "summarizer",
        answer,
        batch,
        conversation_key=SCOPE,
        minimum=MIN_LEARNING_MESSAGES,
        kinds=(kind,),
    )
    assert seen == [s.content for s in batch]
    assert replay.store.pending_extraction(kind, originals) == originals
    assert await _queue(kind, originals).batch(replay.store) == originals


@pytest.mark.asyncio
@pytest.mark.parametrize("observed", [False, True])
@pytest.mark.parametrize("legacy_first", [False, True])
@pytest.mark.parametrize("same_id", [False, True])
async def test_wrapper_and_original_cannot_satisfy_the_threshold_twice(
    replay: LearningReplay, observed: bool, legacy_first: bool, same_id: bool
) -> None:
    samples = [replay.sample(True) for _ in range(9)]
    if not same_id:
        _legacy(replay, samples[-1])
    original = _legacy(replay, samples[0])
    if observed:
        replay.store.observe([original], ())
    kind = LanguageKind.JARGON
    pair = [original, samples[0]] if legacy_first else [samples[0], original]
    offered = [*pair, *samples[1:]]
    learner = _queue(kind, offered)
    batch = await learner.batch(replay.store)
    assert batch == [original, *samples[1:]]
    assert original in learner.pending.snapshot()
    assert len(batch) < MIN_LEARNING_MESSAGES

    async def forbidden(request: OrganRequest) -> OrganResponse:
        pytest.fail("Nine different originals cannot qualify for extraction")

    assert not await learn_language(
        replay.store,
        "summarizer",
        forbidden,
        offered,
        conversation_key=SCOPE,
        minimum=MIN_LEARNING_MESSAGES,
        kinds=(kind,),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("same_id", [True, False])
async def test_already_extracted_inbox_blocks_the_matching_timeline_alias(
    replay: LearningReplay, same_id: bool
) -> None:
    kind = LanguageKind.JARGON
    samples = [replay.sample(True) for _ in range(10)]
    if not same_id:
        _legacy(replay, samples[-1])
    alias = _legacy(replay, samples[0])
    assert await learn_language(
        replay.store, "summarizer", replay.call, [samples[0]], conversation_key=SCOPE, kinds=(kind,)
    )
    learner = _queue(kind, [alias, *samples])
    assert await learner.batch(replay.store) == samples[1:]
    assert learner.pending.snapshot() == samples[1:]
    assert not await learn_language(
        replay.store,
        "summarizer",
        replay.call,
        [alias, *samples[1:]],
        conversation_key=SCOPE,
        minimum=MIN_LEARNING_MESSAGES,
        kinds=(kind,),
    )
    assert await _queue(LanguageKind.EXPRESSION, [alias]).batch(replay.store) == [alias]
    assert len(replay.requests) == 1
    assert replay.store.unseen([alias]) == [alias]
    replay.store.observe([alias], ())
    assert replay.store.merge_frequency_terms(SCOPE, [alias]) == 0
    assert not replay.store.frequency_terms(SCOPE)


@pytest.mark.asyncio
async def test_distinct_originals_with_identical_text_remain_eligible(
    replay: LearningReplay,
) -> None:
    samples = []
    for index in range(10):
        message = replay.inbox.add(
            Perception(
                "qq",
                "sender",
                "identical",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("42", "group", "10", str(index)),
                source_message_id=f"42:{index}",
            )
        )
        assert message is not None
        sample = trimmed_learning_sample(inbox_message_to_record(message))
        assert sample is not None
        samples.append(sample.sample)
    mixed = [_legacy(replay, samples[1]), samples[0], *samples[2:]]
    assert await _queue(LanguageKind.EXPRESSION, mixed).batch(replay.store) == mixed


@pytest.mark.asyncio
async def test_queue_preserves_unrelated_aliases_and_pauses_without_consent(
    replay: LearningReplay,
) -> None:
    samples = [replay.sample(True) for _ in range(10)]
    # This old timeline row points to the second inbox record, so their numeric IDs differ.
    original = _legacy(replay, samples[1])
    kind = LanguageKind.JARGON
    replay.store.observe([original], ())
    replay.store.observe_extraction(
        kind, SCOPE, [original], {original.record_id: original.content}, []
    )
    learner = _queue(kind, samples)
    replay.store.set_learning_source_filter(lambda scope: False)
    assert await learner.batch(replay.store) == []
    assert learner.pending.snapshot() == samples
    replay.store.set_learning_source_filter(lambda scope: scope == SCOPE)
    batch = await learner.batch(replay.store)
    assert batch == [samples[0], *samples[2:]]
    assert len(batch) < MIN_LEARNING_MESSAGES
    replay.store._old_source_scope = lambda record, key: "different"
    assert await _queue(kind, samples).batch(replay.store) == samples


@pytest.mark.asyncio
async def test_both_origins_can_reinforce_an_existing_expression(replay: LearningReplay) -> None:
    first, other, seed = [replay.sample(True) for _ in range(3)]
    legacy = _legacy(replay, other)
    assert legacy.record_id == first.record_id
    replay.store.observe(
        [seed], [LanguageProposal(LanguageKind.EXPRESSION, "GG", "example", (seed.record_id,))]
    )
    assert await replay.store.observe_learning_samples([first, legacy], SCOPE)
    with closing(open_connection(replay.store.database_path, read_only=True)) as db:
        keys = db.execute("SELECT source_key FROM language_evidence")
        assert {row[0] for row in keys} == {s.source_key for s in (first, legacy, seed)}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", list(LanguageKind))
@pytest.mark.parametrize("withdraw", [False, True])
async def test_timeline_and_inbox_id_collision_survives_acceptance(
    replay: LearningReplay, kind: LanguageKind, withdraw: bool
) -> None:
    samples = [replay.sample(True) for _ in range(10)]
    first = _legacy(replay, samples[1])
    assert first.record_id == samples[0].record_id
    mixed = [first, samples[0], *samples[2:]]
    learner = _queue(kind, mixed)
    batch = await learner.batch(replay.store)
    assert batch == mixed
    seen = []

    async def answer(request: OrganRequest) -> OrganResponse:
        if request.organ_id == "judge":
            return OrganResponse(request.organ_id, '{"suitable":true,"reason":"matched"}')
        seen.extend(item["text"] for item in learning_samples(request))
        if withdraw:
            replay.inbox.mark_recalled(GROUP, "2")
        result = [
            {
                "id": number,
                "style": sample.content,
                "situation": "example",
                "content": sample.content,
            }
            for number, sample in enumerate(mixed[:2], start=1)
        ]
        return OrganResponse(request.organ_id, json.dumps(result))

    assert await learn_language(
        replay.store,
        "summarizer",
        answer,
        batch,
        conversation_key=SCOPE,
        minimum=MIN_LEARNING_MESSAGES,
        kinds=(kind,),
        expression_quality=ExpressionQuality(
            "judge", ManualClock(datetime(2026, 1, 1, tzinfo=UTC))
        ),
    )
    assert seen == [s.content for s in mixed]
    live = mixed[int(withdraw) :]
    with closing(open_connection(replay.store.database_path, read_only=True)) as db:
        for route in (kind, "frequency"):
            keys = db.execute(
                "SELECT source_key FROM language_extractions WHERE kind = ?", (route,)
            )
            assert {key[0] for key in keys} == {s.source_key for s in live}
        matched = db.execute(
            "SELECT text, source_key FROM language_online_terms "
            "JOIN language_online_evidence ON id = term_id"
        )
        expected = {s.content: s.source_key for s in mixed[:2] if s in live}
        assert dict(matched) == expected
        if kind == LanguageKind.EXPRESSION:
            quality = db.execute(
                "SELECT text, source_key, record_id FROM language_expression_quality"
            )
            assert {tuple(row) for row in quality} == {(t, k, 1) for t, k in expected.items()}
