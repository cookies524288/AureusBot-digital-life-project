"""假时钟验证低速分组标签维护。"""

import asyncio
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import ManualClock
from aureus.heartbeat.emoji_maintenance import EmojiMaintenance
from aureus.memory import EmojiStore, EmojiTags
from aureus.organs import OrganRequest, OrganResponse
from tests.memory.test_emoji import _png

START = datetime(2026, 11, 27, tzinfo=UTC)


def _store(tmp_path: Path, count: int) -> tuple[ManualClock, EmojiStore]:
    clock = ManualClock(START)
    store = EmojiStore(tmp_path / "emoji.db", tmp_path / "media", clock)
    store.open()
    for number in range(count):
        image = BytesIO()
        color = (number * 51 % 256, number * 79 % 256, number * 113 % 256)
        with Image.new("RGB", (4, 4), color) as source:
            source.save(image, format="PNG")
        store.collect(
            image.getvalue(),
            description=f"内容 {number}",
            tags=("旧内容",),
        )
    return clock, store


async def _start(maintenance: EmojiMaintenance, clock: ManualClock) -> None:
    maintenance.maybe_start(clock.now())
    if maintenance._label_task is not None:
        await maintenance._label_task


@pytest.mark.asyncio
@pytest.mark.parametrize("scene", ["", "手工画面"])
@pytest.mark.parametrize("emotion", [(), ("手工情绪",)])
@pytest.mark.parametrize("content", [(), ("手工内容",)])
async def test_maintenance_completes_each_missing_field_independently(
    tmp_path: Path, scene: str, emotion: tuple[str, ...], content: tuple[str, ...]
) -> None:
    clock, store = _store(tmp_path, 0)
    image = _png("red")
    digest = store.collect(image).digest
    assert digest
    if emotion or content:
        assert store.register_recognition(digest, EmojiTags(emotion, content))
    assert store.update_catalog(digest, description=scene)
    calls = 0

    async def recognize(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        assert request.media_bytes == image
        return OrganResponse(
            "vlm",
            '{"description":"红色方块。","emotion_tags":["高兴"],"content_tags":["方块"]}',
        )

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    await _start(maintenance, clock)
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    assert calls == int(not (scene and emotion and content))
    assert not store.iter_incomplete_recognition(1)
    [record] = store.browse_page("", 0, 1)[0]
    assert record.description == (scene or "红色方块。")
    assert record.grouped_tags == EmojiTags(emotion or ("高兴",), content or ("方块",))
    assert set(record.tags) == {*record.emotion_tags, *record.content_tags}
    assert not record.is_registered and record.collection_count == 1


@pytest.mark.asyncio
async def test_emotion_only_sticker_keeps_partial_progress_across_passes(tmp_path: Path) -> None:
    clock, store = _store(tmp_path, 0)
    digest = store.collect(_png("blue")).digest
    assert digest and store.fill_missing_tags(digest, EmojiTags(emotion=("开心",)))
    responses = iter(
        (
            '{"emotion_tags":[],"content_tags":["蓝色"]}',
            '{"description":"蓝色方块。","emotion_tags":[],"content_tags":[]}',
        )
    )

    async def recognize(_request: OrganRequest) -> OrganResponse:
        return OrganResponse("vlm", next(responses))

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    await _start(maintenance, clock)
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    [partial] = store.iter_incomplete_recognition(1)
    assert partial.description == ""
    assert partial.grouped_tags == EmojiTags(("开心",), ("蓝色",))
    clock.advance(timedelta(minutes=1))
    await _start(maintenance, clock)
    assert maintenance._remaining == 0
    clock.advance(timedelta(hours=3) - timedelta(minutes=1))
    await _start(maintenance, clock)
    assert not store.iter_incomplete_recognition(1)
    assert store.read_incoming_catalog_match(digest, exact=True) == (
        "蓝色方块。",
        partial.grouped_tags,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", ["", "手工说明"])
async def test_label_maintenance_fills_only_missing_scene(tmp_path: Path, existing: str) -> None:
    clock, store = _store(tmp_path, 0)
    store.collect(_png("red"), description=existing, tags=("旧标签",))
    calls: list[OrganRequest] = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse(
            "vlm",
            '{"description":"红色方块占满画面。","emotion_tags":["惊讶"],"content_tags":["方块"]}',
        )

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    await _start(maintenance, clock)
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    assert len(calls) == 1
    [record], _ = store.browse_page("", 0, 1)
    assert record.description == (existing or "红色方块占满画面。")
    assert record.grouped_tags.emotion == ("惊讶",)
    assert record.grouped_tags.content == ("旧标签",)
    assert not record.is_registered


@pytest.mark.asyncio
async def test_label_batch_caps_at_thirty_and_waits_three_hours(tmp_path: Path) -> None:
    clock, store = _store(tmp_path, 31)
    calls: list[OrganRequest] = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse("vlm", '{"emotion_tags":["惊讶"],"content_tags":["新内容"]}')

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    await _start(maintenance, clock)
    assert not calls
    clock.advance(timedelta(hours=3))
    for index in range(30):
        await _start(maintenance, clock)
        assert len(calls) == index + 1
        clock.advance(timedelta(seconds=59))
        await _start(maintenance, clock)
        assert len(calls) == index + 1
        clock.advance(timedelta(seconds=1))
    assert len(calls) == 30
    clock.advance(timedelta(minutes=1))
    await _start(maintenance, clock)
    assert len(calls) == 30
    clock.advance(timedelta(hours=3) - timedelta(minutes=1))
    await _start(maintenance, clock)
    assert len(calls) == 31
    records, _ = store.browse_page("", 0, 31)
    assert all(record.grouped_tags.emotion == ("惊讶",) for record in records)
    assert all(record.grouped_tags.content == ("旧内容",) for record in records)


@pytest.mark.asyncio
async def test_cancelled_call_retries_same_digest_without_advancing_cursor(
    tmp_path: Path,
) -> None:
    clock, store = _store(tmp_path, 2)
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0
    expected = store.iter_incomplete_recognition(1)[0].digest

    async def recognize(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        assert request.media_bytes is not None
        if calls == 1:
            entered.set()
            await release.wait()
        return OrganResponse("vlm", '{"emotion_tags":["开心"],"content_tags":[]}')

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=3))
    maintenance.maybe_start(clock.now())
    first = maintenance._label_task
    assert first is not None
    await entered.wait()
    maintenance.cancel_label()
    await asyncio.gather(first, return_exceptions=True)
    assert maintenance._remaining == 30
    assert maintenance._after_digest == ""
    clock.advance(timedelta(minutes=1))
    maintenance._maybe_label(clock.now())
    second = maintenance._label_task
    assert second is not None
    await second
    assert calls == 2
    record = store.catalog_entry(f"asset:{expected}")
    assert record is not None
    assert record.grouped_tags.emotion == ("开心",)


@pytest.mark.asyncio
async def test_disabled_maintenance_makes_no_model_call(tmp_path: Path) -> None:
    clock, store = _store(tmp_path, 1)
    calls = 0

    async def recognize(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse("vlm", '{"emotion_tags":["开心"],"content_tags":[]}')

    enabled = False
    maintenance = EmojiMaintenance(store, recognize, lambda: enabled)
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    assert calls == 0


@pytest.mark.asyncio
async def test_pause_during_call_preserves_cursor_until_maintenance_resumes(
    tmp_path: Path,
) -> None:
    clock, store = _store(tmp_path, 1)
    entered = asyncio.Event()
    calls = 0
    enabled = True

    async def recognize(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            await asyncio.Event().wait()
        return OrganResponse("vlm", '{"emotion_tags":["平静"],"content_tags":[]}')

    maintenance = EmojiMaintenance(store, recognize, lambda: enabled)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=3))
    maintenance.maybe_start(clock.now())
    first = maintenance._label_task
    assert first is not None
    await entered.wait()
    enabled = False
    maintenance.cancel_label()
    await asyncio.gather(first, return_exceptions=True)
    assert maintenance._after_digest == ""
    enabled = True
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    [record] = store.browse_page("", 0, 1)[0]
    assert calls == 2 and record.grouped_tags.emotion == ("平静",)


@pytest.mark.asyncio
async def test_failed_call_does_not_advance_cursor(tmp_path: Path) -> None:
    clock, store = _store(tmp_path, 1)
    calls = 0

    async def recognize(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("合成失败")
        return OrganResponse("vlm", '{"emotion_tags":["安心"],"content_tags":[]}')

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=3))
    maintenance.maybe_start(clock.now())
    assert maintenance._label_task is not None
    await maintenance._label_task
    assert maintenance._after_digest == ""
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    assert calls == 2
    [record] = store.browse_page("", 0, 1)[0]
    assert record.grouped_tags.emotion == ("安心",)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unlabeled",
    [
        '{"emotion_tags":[],"content_tags":["主体"]}',
        '{"description":"画面是一块红色。","emotion_tags":[],"content_tags":[]}',
    ],
)
async def test_new_batch_continues_then_retries_unrecognized_emotion_after_wrap(
    tmp_path: Path, unlabeled: str
) -> None:
    clock, store = _store(tmp_path, 2)
    images: list[bytes] = []
    results = iter(
        (
            unlabeled,
            '{"emotion_tags":["下一张"],"content_tags":[]}',
            '{"emotion_tags":["再次识别"],"content_tags":[]}',
        )
    )

    async def recognize(request: OrganRequest) -> OrganResponse:
        assert request.media_bytes is not None
        images.append(request.media_bytes)
        return OrganResponse("vlm", next(results))

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    [first, second] = store.iter_incomplete_recognition(2)
    assert first.digest is not None and second.digest is not None
    assert maintenance._after_digest == first.digest

    clock.advance(timedelta(minutes=1))
    await _start(maintenance, clock)
    assert images[1] == store.read_media(second.digest)
    record = store.catalog_entry(f"asset:{second.digest}")
    assert record is not None and record.grouped_tags.emotion == ("下一张",)

    clock.advance(timedelta(minutes=1))
    await _start(maintenance, clock)
    assert maintenance._remaining == 0 and maintenance._after_digest == ""

    clock.advance(timedelta(hours=3) - timedelta(minutes=2))
    await _start(maintenance, clock)
    assert images[2] == images[0]
    record = store.catalog_entry(f"asset:{first.digest}")
    assert record is not None and record.grouped_tags.emotion == ("再次识别",)


@pytest.mark.asyncio
async def test_unreadable_first_image_does_not_block_next_label_candidate(
    tmp_path: Path,
) -> None:
    clock, store = _store(tmp_path, 2)
    [first, second] = store.iter_incomplete_recognition(2)
    assert first.digest is not None and second.digest is not None
    (tmp_path / "media" / "attachments" / first.digest).unlink()
    calls: list[bytes] = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        assert request.media_bytes is not None
        calls.append(request.media_bytes)
        return OrganResponse("vlm", '{"emotion_tags":["可用图"],"content_tags":[]}')

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=3))
    await _start(maintenance, clock)
    assert maintenance._after_digest == first.digest
    assert calls == []

    clock.advance(timedelta(minutes=1))
    await _start(maintenance, clock)
    assert calls == [store.read_media(second.digest)]
    record = store.catalog_entry(f"asset:{second.digest}")
    assert record is not None and record.grouped_tags.emotion == ("可用图",)


@pytest.mark.asyncio
async def test_thirty_unrecognized_images_do_not_starve_thirty_first(
    tmp_path: Path,
) -> None:
    clock, store = _store(tmp_path, 31)
    [*first_batch, thirty_first] = store.iter_incomplete_recognition(31)
    assert all(entry.digest is not None for entry in first_batch)
    assert first_batch[-1].digest is not None
    assert len(first_batch) == 30 and thirty_first.digest is not None
    expected = store.read_label_media(thirty_first.digest)
    assert expected is not None
    calls: list[bytes] = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        assert request.media_bytes is not None
        calls.append(request.media_bytes)
        if len(calls) <= 30:
            return OrganResponse("vlm", '{"emotion_tags":[],"content_tags":["仅内容"]}')
        return OrganResponse("vlm", '{"emotion_tags":["后续图"],"content_tags":[]}')

    maintenance = EmojiMaintenance(store, recognize, lambda: True)
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(hours=3))
    for _ in range(30):
        await _start(maintenance, clock)
        clock.advance(timedelta(minutes=1))
    assert len(calls) == 30 and calls[-1] == store.read_label_media(first_batch[-1].digest)
    assert maintenance._after_digest == first_batch[-1].digest

    clock.advance(timedelta(hours=3) - timedelta(minutes=1))
    await _start(maintenance, clock)
    assert calls[-1] == expected and len(calls) == 31
    record = store.catalog_entry(f"asset:{thirty_first.digest}")
    assert record is not None and record.grouped_tags.emotion == ("后续图",)


@pytest.mark.asyncio
async def test_integrity_refresh_runs_while_vision_model_is_unavailable(
    tmp_path: Path,
) -> None:
    clock = ManualClock(START)
    store = EmojiStore(tmp_path / "emoji.db", tmp_path / "media", clock)
    store.open()
    image = BytesIO()
    with Image.new("RGB", (4, 4), "red") as source:
        source.save(image, format="PNG")
    record = store.collect(image.getvalue(), description="已登记", register=True)
    assert record.digest is not None
    attachment = tmp_path / "media" / "attachments" / record.digest
    attachment.write_bytes(b"synthetic-corruption")
    maintenance = EmojiMaintenance(
        store, lambda _request: pytest.fail("不可调用VLM"), lambda: False
    )
    maintenance.maybe_start(clock.now())
    clock.advance(timedelta(minutes=10))
    maintenance.maybe_start(clock.now())
    await maintenance.wait()
    assert not store.candidates()
