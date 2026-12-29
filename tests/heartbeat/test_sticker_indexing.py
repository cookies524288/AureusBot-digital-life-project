"""D459 and J08. Exercise persisted builds, real incoming matching and background pacing."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, IndexingConfig
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import EmbeddingSpaces
from aureus.heartbeat import MediaReference, Perception, heartbeat_indexing
from aureus.heartbeat.planning import EmojiIntent
from aureus.organs import LOCAL_EXPRESSION_EMBEDDING, ModelPreference, OrganRequest, OrganResponse
from tests.heartbeat.test_emoji_selection import synthetic_emoji
from tests.heartbeat.test_index_building import (
    IMAGE_SPACE,
    SPACE,
    START,
    TEXT_SPACE,
    Harness,
    _runtime,
    image_message,
)
from tests.heartbeat.test_main_loop import ScriptedOrgans, said

IMAGE_ROUTES = ((1, IMAGE_SPACE),)
ORIGINAL = synthetic_emoji("#000000")
NEAR = synthetic_emoji("#000001")


async def describe(rig: Harness, data: bytes) -> str:
    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return data, "image/png"

    message = replace(
        image_message("room", "1"), attachments=(MediaReference("image", "1", is_emoji=True),)
    )
    notes, _ = await rig.heartbeat._conversation.inbox_media._describe(
        message, ModelPreference.PREFERRED, read, None, "", []
    )
    return "".join(notes)


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", [False, True])
@pytest.mark.parametrize("similarity", [False, True])
async def test_fresh_library_matches_independently_of_outgoing(
    tmp_path: Path, selection: bool, similarity: bool
) -> None:
    rig = Harness(
        tmp_path,
        emoji=1,
        config=HeartbeatConfig(
            qq_emoji_selection_enabled=selection,
            qq_emoji_image_similarity_enabled=similarity,
            qq_emoji_maintenance_enabled=False,
        ),
    )
    heart = rig.heartbeat
    assert rig.emoji_store and (heart.emoji_selector is not None) == selection
    models = _runtime(tmp_path)
    progress = EmbeddingProgress(
        models, emoji_store=rig.emoji_store, emoji_selector=heart.emoji_selector
    )
    assert ORIGINAL != NEAR
    try:
        for space in (IMAGE_SPACE, "replacement"):
            models.embedding_spaces = EmbeddingSpaces(image=((1, space),))
            rig.call.image_space = space
            heart.update_available_organs(
                frozenset({"image_embedding"}), image_spaces=((1, space),)
            )
            before = await progress.emoji_coverage()
            assert before and before["image_vectors"] == {"eligible": 1, "established": 0}
            rig.call.requests.clear()
            assert not await describe(rig, NEAR)
            assert "表情00" in await describe(rig, ORIGINAL)
            assert rig.call.requests == []
            await rig.beat_and_wait()
            [build] = rig.call.requests
            assert build.organ_id == "image_embedding" and build.embedding_space == space
            assert len(build.embedding_inputs) == 1
            after = await progress.emoji_coverage()
            assert after and after["image_vectors"] == {"eligible": 1, "established": 1}
            await rig.beat_and_wait()
            assert rig.call.requests == [build]
            assert "表情00" in await describe(rig, NEAR)
            assert [req.embedding_space for req in rig.call.requests] == [space, space]
        if selection and similarity:
            selector = heart.emoji_selector
            assert selector is not None
            chosen = await selector.select(
                EmojiIntent(),
                (),
                "user",
                ModelPreference.PREFERRED,
                has_embedding=False,
                image_query=(NEAR, "image/png"),
            )
            assert chosen and chosen.digest == rig.emoji_store.candidates()[0].digest
        assert rig.emoji_store.candidates()[0].last_used_at is None
    finally:
        await heart.shut_down()
        rig.timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario", ["disabled", "manual", "cached", "missing", "ambiguous", "unavailable"]
)
async def test_incoming_only_respects_build_and_route_gates(tmp_path: Path, scenario: str) -> None:
    rig = Harness(
        tmp_path,
        emoji=1,
        config=HeartbeatConfig(
            qq_emoji_inbound_match_enabled=scenario != "disabled",
            qq_emoji_selection_enabled=False,
            qq_emoji_maintenance_enabled=False,
        ),
        indexing=IndexingConfig(
            auto_build_enabled=scenario not in {"manual", "cached"}, interval_seconds=0
        ),
    )
    heart = rig.heartbeat
    assert rig.emoji_store and heart.emoji_selector is None
    [entry] = rig.emoji_store.candidates()
    assert entry.digest is not None
    if scenario == "cached":
        assert rig.emoji_store.write_vector(entry.digest, "image", "", IMAGE_SPACE, (1.0, 0.0))
    spaces = {"ambiguous": (*IMAGE_ROUTES, (2, "other")), "missing": ()}.get(scenario, IMAGE_ROUTES)
    organs = frozenset() if scenario == "unavailable" else frozenset({"image_embedding"})
    heart.update_available_organs(organs, image_spaces=spaces)
    try:
        await rig.beat_and_wait()
        assert not rig.call.requests
        assert ("表情00" in await describe(rig, ORIGINAL)) == (scenario != "disabled")
        assert not rig.call.requests
        assert ("表情00" in await describe(rig, NEAR)) == (scenario == "cached")
        assert len(rig.call.requests) == int(scenario == "cached")
    finally:
        await heart.shut_down()
        rig.timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("interval", [0.0, 5.0])
async def test_paced_mixed_batches_leave_chat_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interval: float
) -> None:
    rig = Harness(
        tmp_path,
        expressions=1,
        emoji=3,
        indexing=IndexingConfig(batch_size=2, interval_seconds=interval),
    )
    heart = rig.heartbeat
    heart.update_available_organs(
        frozenset({"text_embedding", "image_embedding", "planner", "replyer"}),
        expression_space=SPACE,
        text_spaces=((1, TEXT_SPACE),),
        image_spaces=IMAGE_ROUTES,
    )
    chat = ScriptedOrgans("ok")
    sent = []
    heart.attach_channel("terminal", sent.append)
    original = rig.call.call
    batches: list[tuple[str, int, float]] = []
    waits: list[float] = []
    paused, resume = asyncio.Event(), asyncio.Event()

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id in {"planner", "replyer"}:
            return await chat.call(request)
        batches.append(
            (
                request.organ_id,
                len(request.embedding_inputs),
                (rig.clock.now() - START).total_seconds(),
            )
        )
        return await original(request)

    async def sleep(delay: float) -> None:
        waits.append(delay)
        if len(waits) == 2:
            paused.set()
            await resume.wait()
        rig.clock.advance(timedelta(seconds=delay))
        await asyncio.sleep(0)

    monkeypatch.setattr(rig.call, "call", call)
    monkeypatch.setattr(heartbeat_indexing, "sleep", sleep)
    try:
        await heart.beat()
        task = heart._index_lifecycle.current
        assert task
        await asyncio.wait_for(paused.wait(), timeout=5)
        assert heart.submit(said("收到吗"))
        await heart.beat()
        await asyncio.wait_for(heart.wait_for_thought(), timeout=5)
        await heart.beat()
        assert len(sent) == 1 and [req.organ_id for req in chat.requests] == ["planner", "replyer"]
        assert len(batches) == 2
        resume.set()
        await task
        assert [(kind, size) for kind, size, _ in batches] == [
            (LOCAL_EXPRESSION_EMBEDDING, 1),
            ("text_embedding", 2),
            ("image_embedding", 2),
            ("text_embedding", 1),
            ("image_embedding", 1),
        ]
        assert [timestamp for _, _, timestamp in batches] == [n * interval for n in range(5)]
        assert waits[:4] == [interval] * 4
        assert rig.emoji_store and len(rig.emoji_store.read_vectors("image", "", IMAGE_SPACE)) == 3
    finally:
        resume.set()
        await heart.shut_down()
        rig.timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2])
@pytest.mark.parametrize("seconds", [0.0, 180.0])
async def test_vector_selection_recovers_across_chats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int, seconds: float
) -> None:
    rig = Harness(
        tmp_path,
        emoji=count,
        config=HeartbeatConfig(
            qq_emoji_cooldown_seconds=seconds,
            qq_emoji_maintenance_enabled=False,
        ),
    )
    heart, store = rig.heartbeat, rig.emoji_store
    heart.update_available_organs(frozenset({"image_embedding"}), image_spaces=IMAGE_ROUTES)
    selector = heart.emoji_selector
    assert selector and store
    observed: dict[str, float] = {}

    def choose(population: list[str], *, weights: list[float], k: int) -> list[str]:
        assert k == 1
        observed.clear()
        observed.update(zip(population, weights, strict=True))
        return [max(population, key=observed.__getitem__)]

    monkeypatch.setattr("aureus.heartbeat.emoji_selection.random.choices", choose)
    try:
        await rig.beat_and_wait()
        digests = [entry.digest for entry in store.candidates() if entry.digest]
        assert len(digests) == count
        used = digests[0]
        store.record_use(used)
        for elapsed in (0, 90, 180, 181):
            rig.clock.advance(START + timedelta(seconds=elapsed) - rig.clock.now())
            chosen = await selector.select(
                EmojiIntent(),
                (),
                "another chat",
                ModelPreference.PREFERRED,
                has_embedding=False,
                image_query=(NEAR, "image/png"),
            )
            expected = 1.0 if seconds == 0 else 0.05 + 0.95 * min(elapsed / seconds, 1.0)
            assert observed[used] == pytest.approx(expected)
            assert chosen and chosen.digest in digests
            if count == 1:
                assert chosen.digest == used
            else:
                assert observed[digests[1]] == pytest.approx(1.0)
                if expected < 1.0:
                    assert chosen.digest == digests[1]
        selector.record_sent(used)
        chosen = await selector.select(
            EmojiIntent(),
            (),
            "recent",
            ModelPreference.PREFERRED,
            has_embedding=False,
            image_query=(NEAR, "image/png"),
        )
        assert chosen and chosen.digest == digests[-1]
        if count == 2:
            assert used not in observed
    finally:
        await heart.shut_down()
        rig.timeline.close()


@pytest.mark.asyncio
async def test_image_build_cancels_during_replacement(tmp_path: Path) -> None:
    rig = Harness(
        tmp_path,
        emoji=3,
        config=HeartbeatConfig(
            qq_emoji_selection_enabled=False,
            qq_emoji_maintenance_enabled=False,
        ),
    )
    heart = rig.heartbeat
    rig.call.gate_at = 2
    available = frozenset({"image_embedding"})
    heart.update_available_organs(available, image_spaces=IMAGE_ROUTES)
    try:
        await heart.beat()
        task = heart._index_lifecycle.current
        assert task and rig.emoji_store
        await asyncio.wait_for(rig.call.reached.wait(), timeout=5)
        rig.call.image_space = "new"
        heart.update_available_organs(available, image_spaces=((1, "new"),))
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(rig.emoji_store.read_vectors("image", "", IMAGE_SPACE)) == 2
        rig.call.gate.set()
        await rig.beat_and_wait()
        assert len(rig.emoji_store.read_vectors("image", "", "new")) == 3
        assert not rig.emoji_store.read_vectors("image", "", IMAGE_SPACE)
    finally:
        rig.call.gate.set()
        await heart.shut_down()
        rig.timeline.close()


@pytest.mark.asyncio
async def test_outgoing_only_builds_images_without_incoming_matching(tmp_path: Path) -> None:
    rig = Harness(
        tmp_path,
        emoji=1,
        config=HeartbeatConfig(
            qq_emoji_inbound_match_enabled=False,
            qq_emoji_maintenance_enabled=False,
        ),
    )
    heart = rig.heartbeat
    heart.update_available_organs(frozenset({"image_embedding"}), image_spaces=IMAGE_ROUTES)
    try:
        await rig.beat_and_wait()
        assert len(rig.call.requests) == 1
        assert not await describe(rig, ORIGINAL) and not await describe(rig, NEAR)
        selector = heart.emoji_selector
        assert selector and rig.emoji_store
        chosen = await selector.select(
            EmojiIntent(),
            (),
            "member",
            ModelPreference.PREFERRED,
            has_embedding=False,
            image_query=(NEAR, "image/png"),
        )
        assert chosen and chosen.digest == rig.emoji_store.candidates()[0].digest
        assert len(rig.call.requests) == 2
    finally:
        await heart.shut_down()
        rig.timeline.close()


@pytest.mark.asyncio
async def test_empty_kinds_do_not_consume_batch_delay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Harness(tmp_path, emoji=1, indexing=IndexingConfig(interval_seconds=5))
    heart = rig.heartbeat
    heart.update_available_organs(
        frozenset({"text_embedding", "image_embedding"}),
        text_spaces=((1, TEXT_SPACE),),
        image_spaces=IMAGE_ROUTES,
    )
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        await asyncio.sleep(0)

    monkeypatch.setattr(heartbeat_indexing, "sleep", sleep)
    try:
        await rig.beat_and_wait()
        assert len(rig.call.requests) == 2
        delays.clear()
        rig.clock.advance(timedelta(seconds=5))
        await rig.beat_and_wait()
        assert not delays and len(rig.call.requests) == 2
    finally:
        await heart.shut_down()
        rig.timeline.close()
