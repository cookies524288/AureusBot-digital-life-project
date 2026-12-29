"""入站表情向量匹配只比较登记候选与同一图片空间。"""

from io import BytesIO
from types import SimpleNamespace
from typing import cast

import pytest
from PIL import Image

from aureus.common import HeartbeatConfig
from aureus.heartbeat.emoji_match import EmojiImageMatcher, primary_image_space
from aureus.memory import EmojiStore
from aureus.organs import OrganResponse


def synthetic_image() -> bytes:
    with Image.new("RGB", (4, 4), "blue") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


class FakeStore:
    def __init__(self) -> None:
        self.records = {
            "a" * 64: SimpleNamespace(
                digest="a" * 64,
                description="目标描述",
                grouped_tags=SimpleNamespace(emotion=("惊喜",), content=("庆祝",)),
            ),
            "b" * 64: SimpleNamespace(
                digest="b" * 64,
                description="次选描述",
                grouped_tags=SimpleNamespace(emotion=(), content=("其他",)),
            ),
        }
        self.vectors: dict[tuple[str, str, str], dict[str, tuple[float, ...]]] = {}

    def candidates(self):
        return list(self.records.values())

    def read_vectors(self, kind: str, axis: str, space: str):
        return self.vectors.get((kind, axis, space), {})


def make_matcher(
    store: FakeStore,
    vectors: tuple[tuple[int, str], ...],
    embedding: tuple[float, ...],
    *,
    threshold: float = 0.90,
    margin: float = 0.03,
) -> EmojiImageMatcher:
    async def call(request):
        assert request.organ_id == "image_embedding"
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": request.embedding_space},
            embeddings=(embedding,),
        )

    config = HeartbeatConfig(
        qq_emoji_inbound_match_threshold=threshold,
        qq_emoji_inbound_match_margin=margin,
    )
    return EmojiImageMatcher(cast(EmojiStore, store), call, config, lambda: vectors)


@pytest.mark.asyncio
async def test_image_match_uses_top_score_margin_and_grouped_labels() -> None:
    store = FakeStore()
    store.vectors[("image", "", "space-a")] = {
        "a" * 64: (0.96, 0.28),
        "b" * 64: (0.80, 0.60),
    }
    matcher = make_matcher(store, ((1, "space-a"),), (1.0, 0.0))

    match = await matcher.match(synthetic_image(), "image/png")

    assert match is not None
    assert match.digest == "a" * 64
    assert match.text == "目标描述"
    assert match.tags == ("惊喜", "庆祝")
    assert match.score == pytest.approx(0.96)
    assert match.runner_up_score == pytest.approx(0.80)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vectors", "threshold", "margin"),
    [
        ({"a" * 64: (0.89, 0.45)}, 0.90, 0.03),
        ({"a" * 64: (0.96, 0.28), "b" * 64: (0.95, 0.31)}, 0.90, 0.03),
    ],
)
async def test_image_match_rejects_low_score_or_ambiguous_top_two(
    vectors: dict[str, tuple[float, ...]], threshold: float, margin: float
) -> None:
    store = FakeStore()
    store.vectors[("image", "", "space-a")] = vectors
    matcher = make_matcher(store, ((1, "space-a"),), (1.0, 0.0), threshold=threshold, margin=margin)

    assert await matcher.match(synthetic_image(), "image/png") is None


@pytest.mark.asyncio
async def test_image_match_never_compares_vectors_across_spaces() -> None:
    store = FakeStore()
    store.vectors[("image", "", "old-space")] = {"a" * 64: (1.0, 0.0)}
    matcher = make_matcher(store, ((1, "new-space"),), (1.0, 0.0))

    assert await matcher.match(synthetic_image(), "image/png") is None


@pytest.mark.asyncio
async def test_primary_image_space_requires_one_distinct_space() -> None:
    store = FakeStore()
    store.vectors[("image", "", "space-a")] = {"a" * 64: (1.0, 0.0)}
    store.vectors[("image", "", "space-b")] = {"b" * 64: (1.0, 0.0)}
    calls = 0

    async def call(request):
        nonlocal calls
        calls += 1
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": request.embedding_space},
            embeddings=((1.0, 0.0),),
        )

    matcher = EmojiImageMatcher(
        cast(EmojiStore, store),
        call,
        HeartbeatConfig(),
        lambda: ((1, "space-a"), (2, "space-b")),
    )

    match = await matcher.match(synthetic_image(), "image/png")
    assert match is None
    assert calls == 0
    assert primary_image_space(((3, "first"), (4, "second"))) is None
    assert primary_image_space(((4, "second"), (3, "first"))) is None
    assert primary_image_space(((2, "same"), (1, "same"))) == "same"
    assert primary_image_space(((3, "first"),)) == "first"
    assert primary_image_space(()) is None


@pytest.mark.asyncio
async def test_image_match_uses_single_route_space_once() -> None:
    store = FakeStore()
    store.vectors[("image", "", "space-a")] = {"a" * 64: (1.0, 0.0)}
    calls = 0

    async def call(request):
        nonlocal calls
        calls += 1
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": request.embedding_space},
            embeddings=((1.0, 0.0),),
        )

    matcher = EmojiImageMatcher(
        cast(EmojiStore, store),
        call,
        HeartbeatConfig(),
        lambda: ((2, "space-a"),),
    )

    match = await matcher.match(synthetic_image(), "image/png")

    assert match is not None and match.digest == "a" * 64
    assert calls == 1


@pytest.mark.asyncio
async def test_image_match_collapses_identical_route_spaces() -> None:
    store = FakeStore()
    store.vectors[("image", "", "space-a")] = {"a" * 64: (1.0, 0.0)}
    calls = 0

    async def call(request):
        nonlocal calls
        calls += 1
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": request.embedding_space},
            embeddings=((1.0, 0.0),),
        )

    matcher = EmojiImageMatcher(
        cast(EmojiStore, store),
        call,
        HeartbeatConfig(),
        lambda: ((1, "space-a"), (2, "space-a")),
    )

    match = await matcher.match(synthetic_image(), "image/png")

    assert match is not None and match.digest == "a" * 64
    assert calls == 1


@pytest.mark.asyncio
async def test_disabled_matcher_does_not_embed() -> None:
    store = FakeStore()
    store.vectors[("image", "", "space-a")] = {"a" * 64: (1.0, 0.0)}
    calls = 0

    async def call(request):
        nonlocal calls
        calls += 1
        return OrganResponse(request.organ_id, "", embeddings=((1.0, 0.0),))

    matcher = EmojiImageMatcher(
        cast(EmojiStore, store),
        call,
        HeartbeatConfig(qq_emoji_inbound_match_enabled=False),
        lambda: ((1, "space-a"),),
    )

    assert await matcher.match(synthetic_image(), "image/png") is None
    assert calls == 0
