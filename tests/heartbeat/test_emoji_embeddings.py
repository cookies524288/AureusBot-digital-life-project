"""用合成图片和假器官回放表情标签/图片向量选择。"""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import HeartbeatConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.heartbeat.planning import EmojiIntent
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.memory import EmojiStore, EmojiTags
from aureus.organs import ModelPreference, OrganRequest, OrganResponse


def synthetic_image(color: str = "red") -> bytes:
    with Image.new("RGB", (12, 12), color) as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def synthetic_gif() -> bytes:
    frames = [Image.new("RGB", (12, 12), color) for color in ("red", "blue")]
    with BytesIO() as buffer:
        frames[0].save(buffer, format="GIF", save_all=True, append_images=frames[1:])
        return buffer.getvalue()


def oversized_gif() -> bytes:
    """超过 200 帧上限的合成 GIF，每帧颜色不同以免被合并。"""
    frames = [Image.new("RGB", (1, 1), (index % 256, 0, 0)) for index in range(201)]
    with BytesIO() as buffer:
        frames[0].save(buffer, format="GIF", save_all=True, append_images=frames[1:])
        return buffer.getvalue()


def vector_retries(database: Path) -> list[tuple[str, str, str, str, int, str, str]]:
    """读取表情向量退避记录，按内容地址排序。"""
    with closing(open_connection(database)) as connection:
        return [
            (
                row["digest"],
                row["kind"],
                row["axis"],
                row["space"],
                row["attempts"],
                row["retry_after"],
                row["reason"],
            )
            for row in connection.execute("SELECT * FROM emoji_vector_retries ORDER BY digest")
        ]


def make_store(
    tmp_path: Path,
    *items: tuple[bytes, EmojiTags],
    registration_limit: int = 100,
) -> tuple[EmojiStore, list[str]]:
    store = EmojiStore(
        tmp_path / "emoji.db", tmp_path / "media", ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    )
    store.registration_limit = registration_limit
    store.open()
    digests = []
    for index, (data, tags) in enumerate(items):
        entry = store.collect(data, register=False)
        assert entry.digest is not None
        if not tags.content:
            tags = EmojiTags(tags.emotion, (f"content{index}",))
        assert store.register_recognition(entry.digest, tags)
        digests.append(entry.digest)
    return store, digests


def vector_response(
    request: OrganRequest, vectors: dict[str | bytes, tuple[float, ...]]
) -> OrganResponse:
    return OrganResponse(
        request.organ_id,
        "",
        metadata={"embedding_space": request.embedding_space},
        embeddings=tuple(vectors[item] for item in request.embedding_inputs),
    )


@pytest.mark.asyncio
async def test_default_visual_setting_does_not_skip_emotion_vectors(tmp_path: Path) -> None:
    store, digests = make_store(
        tmp_path,
        (synthetic_image(), EmojiTags(emotion=("高兴",), content=("猫",))),
        (synthetic_image("blue"), EmojiTags(emotion=("难过",), content=("狗",))),
    )
    for digest in digests:
        store.update_catalog(digest, is_registered=True)
    store.record_use(digests[1])
    store.write_vector(digests[0], "tag", "emotion", "text-space", (1.0, 0.0), expected_text="高兴")
    store.write_vector(digests[1], "tag", "emotion", "text-space", (0.0, 1.0), expected_text="难过")
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return vector_response(request, {"庆祝": (1.0, 0.0)})

    selector = EmojiSelector(
        store, call, ManualClock(datetime(2026, 11, 23, tzinfo=UTC)), HeartbeatConfig(), UTC
    )
    selector.update_spaces(((1, "text-space"),), ())
    result = await selector.select(
        EmojiIntent(emotion="庆祝"), (), "用户", ModelPreference.PREFERRED, has_embedding=True
    )

    assert result == EmojiReplyPart(digests[0])
    assert [request.organ_id for request in calls] == ["text_embedding"]
    assert calls[0].embedding_inputs == ("庆祝",)
    assert calls[0].embedding_space == "text-space"


@pytest.mark.asyncio
async def test_text_query_never_reads_or_uses_image_vectors(tmp_path: Path) -> None:
    store, digests = make_store(tmp_path, (synthetic_image(), EmojiTags(content=("猫",))))
    store.update_catalog(digests[0], is_registered=True)
    store.write_vector(digests[0], "image", "", "image-space", (1.0, 0.0))
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse(request.organ_id, '{"selected": 1}')

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(qq_emoji_visual_enabled=False),
        UTC,
    )
    selector.update_spaces(((1, "text-space"),), ((1, "image-space"),))
    result = await selector.select(
        EmojiIntent(emotion="高兴"), (), "用户", ModelPreference.PREFERRED, has_embedding=True
    )

    assert result == EmojiReplyPart(digests[0])
    assert len(calls) == 1 and calls[0].context == {"task": "emoji"}
    assert not calls[0].embedding_inputs


@pytest.mark.asyncio
async def test_sticker_duel_image_query_uses_image_space_and_bounded_gif_sheet(
    tmp_path: Path,
) -> None:
    store, digests = make_store(tmp_path, (synthetic_image(), EmojiTags(content=("反应",))))
    store.update_catalog(digests[0], is_registered=True)
    store.write_vector(digests[0], "image", "", "image-space", (1.0, 0.0))
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        if request.organ_id == "image_embedding":
            return vector_response(request, {request.embedding_inputs[0]: (1.0, 0.0)})
        return OrganResponse(request.organ_id, '{"selected": 1}')

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(qq_emoji_visual_enabled=False),
        UTC,
    )
    selector.update_spaces((), ((1, "image-space"),))
    gif = synthetic_gif()
    result = await selector.select(
        EmojiIntent(),
        (),
        "用户",
        ModelPreference.PREFERRED,
        has_embedding=False,
        image_query=(gif, "image/gif"),
    )

    assert result == EmojiReplyPart(digests[0])
    assert [request.organ_id for request in calls] == ["image_embedding"]
    query = calls[0]
    assert query.embedding_space == "image-space"
    assert isinstance(query.embedding_inputs[0], bytes)
    with Image.open(BytesIO(query.embedding_inputs[0])) as prepared:
        assert prepared.format == "JPEG"
        assert prepared.width <= 200 * 15
        assert prepared.height == 200


@pytest.mark.asyncio
async def test_image_backfill_builds_gif_vectors_and_reports_more(tmp_path: Path) -> None:
    store, digests = make_store(
        tmp_path,
        (synthetic_gif(), EmojiTags(content=("animated",))),
    )
    store.update_catalog(digests[0], is_registered=True)
    received: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        received.append(request)
        assert request.organ_id == "image_embedding"
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": "image-space"},
            embeddings=tuple((1.0, 0.0) for _ in request.embedding_inputs),
        )

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(),
        UTC,
    )
    more, did = await selector.prebuild_image_cache(((1, "image-space"),), 1)
    assert not more and did
    [request] = received
    assert len(request.embedding_inputs) == 1
    [image_input] = request.embedding_inputs
    assert isinstance(image_input, bytes)
    with Image.open(BytesIO(image_input)) as prepared:
        assert prepared.format == "JPEG"
        assert prepared.height == 200
    assert store.read_vector(digests[0], "image", "", "image-space") == (1.0, 0.0)
    second = store.collect(synthetic_image("blue"), description="static blue", register=True)
    assert second.digest is not None
    more, did = await selector.prebuild_image_cache(((1, "image-space"),), 1)
    assert not more and did
    [static_request] = received[1:]
    [static_input] = static_request.embedding_inputs
    assert isinstance(static_input, bytes)
    with Image.open(BytesIO(static_input)) as prepared:
        assert prepared.format == "PNG"
    assert store.read_vector(second.digest, "image", "", "image-space") == (1.0, 0.0)


@pytest.mark.asyncio
async def test_model_space_change_does_not_reuse_old_tag_vectors(tmp_path: Path) -> None:
    store, digests = make_store(
        tmp_path, (synthetic_image(), EmojiTags(emotion=("高兴",), content=("开心",)))
    )
    store.update_catalog(digests[0], is_registered=True)
    store.write_vector(digests[0], "tag", "emotion", "old-space", (1.0, 0.0), expected_text="高兴")
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        if request.context.get("task") == "emoji":
            return OrganResponse(request.organ_id, '{"selected": 0}')
        return vector_response(request, {"高兴": (0.0, 1.0)})

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(qq_emoji_visual_enabled=False),
        UTC,
    )
    selector.update_spaces(((2, "new-space"),), ())
    result = await selector.select(
        EmojiIntent(emotion="高兴"), (), "用户", ModelPreference.PREFERRED, has_embedding=True
    )

    assert result is None
    assert calls[-1].context == {"task": "emoji"}
    assert all(request.embedding_space != "old-space" for request in calls)


@pytest.mark.asyncio
async def test_candidate_limit_samples_after_considering_full_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, digests = make_store(
        tmp_path,
        *(
            (synthetic_image(f"#{index:06x}"), EmojiTags(content=(f"label{index}",)))
            for index in range(8)
        ),
        registration_limit=100,
    )
    for digest in digests:
        assert store.update_catalog(digest, is_registered=True)
    monkeypatch.setattr(
        "aureus.heartbeat.emoji_selection.random.sample",
        lambda population, count: [max(population)],
    )
    prompts = []

    async def call(request: OrganRequest) -> OrganResponse:
        prompts.append(request.prompt)
        return OrganResponse(request.organ_id, '{"selected": 1}')

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(qq_emoji_visual_enabled=False, qq_emoji_candidate_limit=1),
        UTC,
    )
    result = await selector.select(
        EmojiIntent(), (), "用户", ModelPreference.PREFERRED, has_embedding=False
    )

    assert result is not None
    assert result.digest == max(digests)
    assert result.digest[:8] in prompts[0]
    assert selector.candidate_count() == 1


@pytest.mark.asyncio
async def test_image_vector_backfill_reaches_late_catalog_items(tmp_path: Path) -> None:
    records = [
        (synthetic_image(f"#{index:06x}"), EmojiTags(content=(f"label{index}",)))
        for index in range(5)
    ]
    store, digests = make_store(tmp_path, *records, registration_limit=10)
    for digest in digests:
        store.update_catalog(digest, is_registered=True)
    requests: list[tuple[bytes, ...]] = []

    async def call(request: OrganRequest) -> OrganResponse:
        image_inputs = tuple(item for item in request.embedding_inputs if isinstance(item, bytes))
        assert len(image_inputs) == len(request.embedding_inputs)
        requests.append(image_inputs)
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": request.embedding_space},
            embeddings=tuple((1.0, 0.0) for _ in image_inputs),
        )

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(qq_emoji_candidate_limit=2),
        UTC,
    )
    targets = store.candidates()
    for offset in (0, 1):
        assert store.write_vector(targets[offset].digest or "", "image", "", "space", (1.0, 0.0))
    more, did = await selector.prebuild_image_cache(((1, "space"),), 2)
    assert more and did
    more, did = await selector.prebuild_image_cache(((1, "space"),), 2)
    assert not more and did
    assert len(requests) == 2
    assert all(
        store.read_vector(record.digest or "", "image", "", "space") == (1.0, 0.0)
        for record in targets
    )


@pytest.mark.asyncio
async def test_prebuild_image_cache_skips_oversized_gif_and_backs_off(tmp_path: Path) -> None:
    """坏 GIF 只跳过自己并记退避，同批正常表情照常写入（D151）。"""
    store, digests = make_store(
        tmp_path,
        (oversized_gif(), EmojiTags(content=("坏动画",))),
        (synthetic_image(), EmojiTags(content=("静态",))),
    )
    oversized, normal = digests
    # Simulate a legacy registration that predates the current size check.
    store.set_status(oversized, is_registered=True, is_banned=False)
    store.update_catalog(normal, is_registered=True)
    start = datetime(2026, 11, 23, tzinfo=UTC)
    clock = ManualClock(start)
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": "image-space"},
            embeddings=tuple((1.0, 0.0) for _ in request.embedding_inputs),
        )

    selector = EmojiSelector(store, call, clock, HeartbeatConfig(), UTC)
    more, did = await selector.prebuild_image_cache(((1, "image-space"),), 2)

    assert not more and did
    assert len(requests) == 1
    assert store.read_vector(normal, "image", "", "image-space") == (1.0, 0.0)
    assert store.read_vector(oversized, "image", "", "image-space") is None
    [row] = vector_retries(tmp_path / "emoji.db")
    assert row[0] == oversized
    assert row[4] == 1
    assert row[5] == (start + timedelta(minutes=30)).isoformat(timespec="microseconds")
    assert row[6] == "GIF 帧数或总像素过大。"
    assert store.iter_vector_targets("image", "", "image-space", 10, now=start) == []

    clock.advance(timedelta(minutes=31))
    due = store.iter_vector_targets("image", "", "image-space", 10, now=clock.now())
    assert [record.digest for record in due] == [oversized]

    more, did = await selector.prebuild_image_cache(((1, "image-space"),), 2)

    assert (more, did) == (False, False)
    assert len(requests) == 1
    [row] = vector_retries(tmp_path / "emoji.db")
    assert row[4] == 2
    assert row[5] == (start + timedelta(minutes=91)).isoformat(timespec="microseconds")
    assert store.iter_vector_targets("image", "", "image-space", 10, now=clock.now()) == []


@pytest.mark.asyncio
async def test_prebuild_image_cache_missing_media_records_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """候选仍在目录里但原件读不到时只记退避，不调用嵌入模型。"""
    store, digests = make_store(tmp_path, (synthetic_image(), EmojiTags(content=("坏原件",))))
    store.update_catalog(digests[0], is_registered=True)
    monkeypatch.setattr(store, "read_sendable", lambda digest: None)

    async def call(request: OrganRequest) -> OrganResponse:
        raise AssertionError("没有可读原件时不应调用嵌入模型")

    selector = EmojiSelector(
        store, call, ManualClock(datetime(2026, 11, 23, tzinfo=UTC)), HeartbeatConfig(), UTC
    )
    more, did = await selector.prebuild_image_cache(((1, "space"),), 1)

    assert (more, did) == (False, False)
    [row] = vector_retries(tmp_path / "emoji.db")
    assert row[:4] == (digests[0], "image", "", "space")
    assert row[6] == "原件不可用"


@pytest.mark.asyncio
async def test_vector_ranking_includes_match_beyond_candidate_limit(tmp_path: Path) -> None:
    records = [
        (synthetic_image(f"#{index:06x}"), EmojiTags(emotion=(f"标签{index}",)))
        for index in range(151)
    ]
    store, digests = make_store(tmp_path, *records, registration_limit=200)
    for index, digest in enumerate(digests):
        store.update_catalog(digest, is_registered=True)
        store.write_vector(
            digest,
            "tag",
            "emotion",
            "text-space",
            (0.0, 1.0) if index < 150 else (1.0, 0.0),
            expected_text=f"标签{index}",
        )

    async def call(request: OrganRequest) -> OrganResponse:
        if request.embedding_inputs:
            assert request.embedding_inputs == ("目标内容",)
            return vector_response(request, {"目标内容": (1.0, 0.0)})
        return OrganResponse(request.organ_id, '{"selected": 1}')

    selector = EmojiSelector(
        store,
        call,
        ManualClock(datetime(2026, 11, 23, tzinfo=UTC)),
        HeartbeatConfig(qq_emoji_visual_enabled=False, qq_emoji_candidate_limit=20),
        UTC,
    )
    selector.update_spaces(((1, "text-space"),), ())
    result = await selector.select(
        EmojiIntent(emotion="目标内容"), (), "用户", ModelPreference.PREFERRED, has_embedding=True
    )

    assert result == EmojiReplyPart(digests[150]), digests.index(result.digest) if result else None
