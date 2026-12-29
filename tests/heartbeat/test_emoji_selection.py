"""用手动时钟和假器官检查 QQ 表情的文字与语义选择。"""

import asyncio
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from itertools import pairwise
from math import inf, nan, nextafter, sqrt
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from PIL import Image, ImageChops

from aureus.common import HeartbeatConfig, ManualClock
from aureus.common.prompt_text import PromptSlot
from aureus.heartbeat import (
    Heartbeat,
    MessageKind,
    MessageRoute,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.conversation_delivery import ConversationDelivery, _followup_query
from aureus.heartbeat.conversation_round import _Heard, _reply_job, _RoundRecall
from aureus.heartbeat.emoji_selection import EmojiSelector, _followup_scores
from aureus.heartbeat.flow import ConversationAffect, ExpressionReading
from aureus.heartbeat.heartbeat_delivery import _after_sticker_receipt
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.media_context import with_media_slots
from aureus.heartbeat.perception import MediaReference, MessageComponent
from aureus.heartbeat.planning import EmojiIntent, Plan, parse_plan
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.identity import Identity
from aureus.memory import EmojiStore, EmojiTags, LanguageStore
from aureus.organs import CallPurpose, ModelPreference, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError, EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope

PNG = b"\x89PNG\r\n\x1a\n"


def synthetic_emoji(color: str) -> bytes:
    with Image.new("RGB", (100, 100), color) as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _vector(score: float) -> tuple[float, float]:
    return (score, sqrt(1 - score**2))


def test_followup_score_floors_are_strict() -> None:
    for floor, threshold in ((0.35, 0.0), (0.42, 0.42), (0.73, 0.73)):
        content = dict(below=nextafter(floor, 0), at=floor, above=nextafter(floor, 1))
        assert _followup_scores(content, None, threshold) == {
            "at": floor,
            "above": content["above"],
        }
    assert not _followup_scores({"one": 1}, {}, 0)
    assert not _followup_scores({"one": 1}, {"two": 1}, 0)
    for bad in (nan, inf, -inf):
        assert not _followup_scores({"one": bad}, None, 0)
        assert not _followup_scores({"one": 1}, {"one": bad}, 0)
    assert _followup_scores({"one": 0.5}, {"one": 1.0}, 0.7) == {"one": 0.7}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "emotion", "threshold", "limit", "recent", "pool"),
    [
        ((0.34, 0.35, 0.50), (1.0, 0.525, 0.20), 0.42, 1, (), (1,)),
        ((0.50, 1.0, None), (0.50, None, 1.0), 0.42, 30, (), (0,)),
        ((0.56, 0.46, 0.459), (), 0.42, 30, (), (0, 1)),
        ((0.56, 0.46, 0.459), (), 0.42, 30, (0,), (1,)),
        ((0.56, 0.46, 0.459), (), 0.42, 30, (0, 1), (0, 1)),
        ((0.45, 0.41), (), 0.42, 30, (0,), (0,)),
        ((0.35, 0.349), (), 0.0, 30, (), (0,)),
        ((0.99, 1.0), (), 1.0, 30, (), (1,)),
        ((0.50, 0.49, 0.50, 0.51), (), 0.42, 3, (), (3, 0, 2)),
        ((0.50,) * 31, (), 0.42, 100, (), tuple(range(30))),
    ],
)
async def test_followup_filters_before_ranking_and_sampling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: tuple[float | None, ...],
    emotion: tuple[float | None, ...],
    threshold: float,
    limit: int,
    recent: tuple[int, ...],
    pool: tuple[int, ...],
) -> None:
    clock = ManualClock(datetime(2026, 12, 26, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    for index in range(len(content)):
        digest = store.collect(synthetic_emoji(f"#{index:06x}"), register=False).digest
        assert digest
        store.register_recognition(digest, EmojiTags(emotion=("开心",), content=("蛋糕",)))
        assert store.update_catalog(digest, is_registered=True)
    calls = []
    draws = []

    def draw(population: list[str], *, weights: list[float], k: int) -> list[str]:
        assert k == 1 and all(weight > 0 for weight in weights)
        draws.append(tuple(population))
        return population[:1]

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "text_embedding" and request.purpose is CallPurpose.OPTIONAL
        assert request.model_preference is ModelPreference.CHEAPEST
        calls.append(request.embedding_inputs)
        return OrganResponse(
            request.organ_id, "", metadata={"embedding_space": "test"}, embeddings=((1.0, 0.0),)
        )

    monkeypatch.setattr("aureus.heartbeat.emoji_selection.random.choices", draw)
    selector = EmojiSelector(
        store, call, clock, HeartbeatConfig(qq_emoji_candidate_limit=limit), UTC
    )
    selector.update_spaces(((1, "test"),), ())
    ordered = list(selector._candidates())
    for index, digest in reversed(list(enumerate(ordered))):
        if (score := content[index]) is not None:
            assert store.write_vector(
                digest, "tag", "content", "test", _vector(score), expected_text="蛋糕"
            )
        if emotion and (tone := emotion[index]) is not None:
            assert store.write_vector(
                digest, "tag", "emotion", "test", _vector(tone), expected_text="开心"
            )
    for index in recent:
        selector.record_sent(ordered[index])
    result = await selector.select_followup(
        query="蛋糕",
        emotion="高兴" if emotion else "",
        threshold=threshold,
        preference=ModelPreference.CHEAPEST,
    )
    assert calls == ([("蛋糕",), ("高兴",)] if emotion else [("蛋糕",)])
    assert draws == [tuple(ordered[index] for index in pool)]
    assert result == EmojiReplyPart(ordered[pool[0]], False)


@pytest.mark.asyncio
@pytest.mark.parametrize("visual", [True, False])
async def test_followup_miss_never_calls_picker(
    tmp_path: Path, visual: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(datetime(2026, 12, 26, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    calls = []
    mode = "normal"

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "text_embedding"
        space = request.embedding_space
        calls.append((space, request.embedding_inputs))
        if mode == "deny" or (mode == "deny-tone" and request.embedding_inputs == ("高兴",)):
            raise CallRejectedError(request.organ_id, "拒绝")
        if mode == "cancel":
            raise asyncio.CancelledError
        if mode == "ban":
            assert digest is not None
            store.set_status(digest, is_registered=True, is_banned=True)
        vector = {"zero": (0.0, 0.0), "nan": (nan, 0.0), "short": (1.0,)}.get(mode, (1.0, 0.0))
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": "wrong" if mode == "wrong" else space},
            embeddings=(vector,),
        )

    selector = EmojiSelector(
        store, call, clock, HeartbeatConfig(qq_emoji_visual_enabled=visual), UTC
    )

    async def choose(emotion: str = "") -> EmojiReplyPart | None:
        calls.clear()
        return await selector.select_followup(
            query="蛋糕", emotion=emotion, threshold=0.42, preference=ModelPreference.PREFERRED
        )

    selector.update_spaces(((1, "first"),), ())
    assert await choose() is None and not calls
    digest = store.collect(synthetic_emoji("red"), register=False).digest
    assert digest is not None
    store.register_recognition(digest, EmojiTags(emotion=("高兴",), content=("蛋糕",)))
    assert store.update_catalog(digest, is_registered=True)
    assert store.write_vector(digest, "tag", "emotion", "first", (1.0, 0.0), expected_text="高兴")
    assert await choose("高兴") is None and not calls
    assert await choose() is None and not calls
    assert store.write_vector(digest, "tag", "content", "second", (1.0, 0.0), expected_text="蛋糕")
    selector.update_spaces((), ())
    assert await choose() is None and not calls
    selector.update_spaces(((1, "first"), (2, "second")), ())
    assert await choose("高兴") is None and not calls
    assert await choose() == EmojiReplyPart(digest)
    assert calls == [("second", ("蛋糕",))]
    for vector in ((0.0, 0.0), (1.0,), (0.0, 1.0)):
        assert store.write_vector(digest, "tag", "content", "first", vector, expected_text="蛋糕")
        result = await choose()
        if vector == (0.0, 1.0):
            assert result is None and calls == [("first", ("蛋糕",))]
        else:
            assert result == EmojiReplyPart(digest)
    assert store.write_vector(digest, "tag", "content", "first", (1.0, 0.0), expected_text="蛋糕")
    selector.update_spaces(((1, "first"),), ())
    for mode in ("wrong", "zero", "nan", "short", "deny", "deny-tone"):
        assert await choose("高兴") is None
        assert len(calls) == (2 if mode == "deny-tone" else 1)
    mode = "cancel"
    with pytest.raises(asyncio.CancelledError):
        await choose()
    mode = "normal"
    second = store.collect(synthetic_emoji("blue"), description="蓝莓", register=True).digest
    assert second
    assert store.write_vector(
        second, "tag", "content", "first", _vector(0.95), expected_text="蓝莓"
    )
    reads = []

    def unreadable(winner: str) -> None:
        reads.append(winner)

    with monkeypatch.context() as patch:
        patch.setattr(store, "read_sendable", unreadable)
        assert await choose() is None and len(reads) == 1
    assert store.set_removed([f"asset:{second}"], True)
    mode = "ban"
    assert await choose() is None and calls == [("first", ("蛋糕",))]
    assert not store.allows_send(digest)


@pytest.mark.asyncio
async def test_global_corpus_upgrade_keeps_only_sendable_registered_emoji(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "old.db"
    store = EmojiStore(path, tmp_path, clock, review_auto_register=False)
    store.open()
    entries = {
        state: store.collect(synthetic_emoji(color), description=state, register=registered)
        for state, color, registered in (
            ("active", "red", True),
            ("disabled", "blue", True),
            ("removed", "green", True),
            ("pending", "purple", False),
            ("unregistered", "yellow", False),
            ("rejected", "cyan", True),
        )
    }
    disabled, unregistered, rejected = (
        entries[state].digest for state in ("disabled", "unregistered", "rejected")
    )
    assert disabled and unregistered and rejected
    store.set_status(disabled, is_registered=True, is_banned=True)
    assert store.set_removed([entries["removed"].entry_key], True)
    assert store.review_catalog(unregistered, "approved")
    assert store.review_catalog(rejected, "rejected")

    async def choose(request: OrganRequest) -> OrganResponse:
        assert "active" in request.prompt
        assert all(state not in request.prompt for state in entries if state != "active")
        return OrganResponse(request.organ_id, '{"selected": 1}')

    for _ in range(2):
        LanguageStore(path).open()
        store = EmojiStore(path, tmp_path, clock, review_auto_register=False)
        store.open()
        assert {record.digest for record in store.candidates()} == {entries["active"].digest}
        for state, entry in entries.items():
            assert entry.digest is not None and store.read_media(entry.digest) is not None
            assert store.allows_send(entry.digest) is (state == "active")
        selector = EmojiSelector(
            store, choose, clock, HeartbeatConfig(qq_emoji_visual_enabled=False), UTC
        )
        for recipient in ("合成甲群", "合成乙群"):
            selected = await selector.select(
                EmojiIntent(), (), recipient, ModelPreference.PREFERRED, has_embedding=False
            )
            assert selected is not None and selected.digest == entries["active"].digest


@pytest.mark.asyncio
async def test_visual_grid_filters_candidates_and_maps_labels_to_the_same_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "test.db", tmp_path, clock)
    store.open()
    colors = {"red": (255, 0, 0), "blue": (0, 0, 255), "green": (0, 128, 0)}
    entries = {
        color: store.collect(synthetic_emoji(color), description=color, register=True)
        for color in colors
    }
    monkeypatch.setattr(
        "aureus.heartbeat.emoji_selection.random.sample",
        lambda population, count: list(population)[:count],
    )
    red_digest = entries["red"].digest
    assert red_digest is not None
    store.record_use(red_digest)
    banned = store.collect(synthetic_emoji("yellow"), description="禁用", register=True)
    assert banned.digest is not None
    store.set_status(banned.digest, is_registered=True, is_banned=True)
    removed = store.collect(synthetic_emoji("purple"), description="移除", register=True)
    assert store.set_removed([removed.entry_key], True)
    store.collect(synthetic_emoji("cyan"), description="未登记", register=False)
    store.collect(PNG + b"invalid", description="坏图", register=True)
    ordered = [entry for entry in store.candidates() if entry.description in colors]
    assert len(ordered) == 3 and red_digest in {entry.digest for entry in ordered}
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        assert request.organ_id == "vlm" and request.purpose is CallPurpose.OPTIONAL
        assert request.model_preference is ModelPreference.CHEAPEST
        assert request.context == {"task": "emoji_visual_selection"}
        assert "2x2" in request.system_context and "范围是 1 到 3" in request.system_context
        assert "GIF" not in request.system_context
        assert "情绪意图：庆祝" in request.prompt and "候选总数: 3" in request.prompt
        assert request.media_type == "image/png" and request.media_bytes is not None
        with Image.open(BytesIO(request.media_bytes)) as sheet:
            assert sheet.size == (524, 524)
            badges = []
            for (left, top), entry in zip(((0, 0), (268, 0), (0, 268)), ordered, strict=True):
                assert sheet.getpixel((left + 128, top + 128)) == colors[entry.description]
                badge = sheet.crop((left + 14, top + 14, left + 78, top + 78)).convert("L")
                assert badge.getextrema() == (0, 255)
                badges.append(badge)
            assert all(
                ImageChops.difference(previous, current).getbbox() is not None
                for previous, current in pairwise(badges)
            )
            assert sheet.getpixel((396, 396)) == (255, 255, 255)
        return OrganResponse(request.organ_id, '{"emoji_index":3,"reason":"合成"}')

    selector = EmojiSelector(store, call, clock, HeartbeatConfig(qq_emoji_visual_enabled=True), UTC)
    selector.update_spaces((), ())
    selected = await selector.select(
        EmojiIntent("庆祝", True), (), "用户", ModelPreference.CHEAPEST, has_embedding=True
    )
    assert selected == EmojiReplyPart(red_digest, True)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_visual_gif_numbers_follow_filtered_badges(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "test.db", tmp_path, clock)
    store.open()
    with BytesIO() as buffer:
        frames = [Image.new("RGB", (32, 32), color) for color in ("red", "blue")]
        frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:])
        gif = buffer.getvalue()
    bad, still, animated = (
        store.collect(data, description="候选", register=True).digest
        for data in (PNG + b"invalid", synthetic_emoji("green"), gif)
    )
    assert bad and still and animated

    async def call(request: OrganRequest) -> OrganResponse:
        assert "候选总数: 2" in request.prompt
        assert "编号 2 为 GIF 动图" in request.system_context
        assert "从左到右、从上到下" in request.system_context
        return OrganResponse(request.organ_id, '{"emoji_index":2}')

    selector = EmojiSelector(store, call, clock, HeartbeatConfig(qq_emoji_visual_enabled=True), UTC)
    result = await selector._visual(
        EmojiIntent(), "", selector._candidates(), ModelPreference.PREFERRED, (bad, still, animated)
    )
    assert result == animated


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        '{"emoji_index":0}',
        '{"emoji_index":-1}',
        '{"emoji_index":2}',
        "{}",
        '{"emoji_index":true}',
        '{"emoji_index":"1"}',
        '{"emoji_index":1.0}',
        "not JSON",
        '{"emoji_index":1}',
    ],
)
async def test_visual_no_selection_and_late_moderation_do_not_try_text(
    tmp_path: Path, answer: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "test.db", tmp_path, clock)
    store.open()
    entry = store.collect(synthetic_emoji("red"), description="庆祝", register=True)
    assert entry.digest is not None
    digest = entry.digest
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request.organ_id)
        if answer == '{"emoji_index":1}':
            store.set_status(digest, is_registered=True, is_banned=True)
        return OrganResponse(request.organ_id, answer)

    config = HeartbeatConfig(qq_emoji_visual_enabled=True)
    selector = EmojiSelector(store, call, clock, config, UTC)
    selector.update_spaces(((1, "test"),), ())
    result = await selector.select(
        EmojiIntent(), (), "用户", ModelPreference.PREFERRED, has_embedding=True
    )
    assert result is None
    assert calls == ["vlm"]
    store.set_status(digest, is_registered=False, is_banned=False)
    result = await selector.select(
        EmojiIntent(), (), "用户", ModelPreference.PREFERRED, has_embedding=True
    )
    assert result is None
    assert calls == ["vlm"]


@pytest.mark.asyncio
async def test_removed_emoji_is_not_selected_and_recovery_keeps_moderation(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    active = store.collect(PNG + b"active", description="庆祝", register=True)
    banned = store.collect(PNG + b"banned", description="停用", register=True)
    assert active.digest and banned.digest
    store.set_status(banned.digest, is_registered=True, is_banned=True)
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        assert "庆祝" in request.prompt and "停用" not in request.prompt
        return OrganResponse(request.organ_id, '{"selected": 1}')

    # 默认已启用视觉选择（fa88456）；本用例测文字选择，所以显式关掉。
    config = HeartbeatConfig(qq_emoji_visual_enabled=False)
    selector = EmojiSelector(store, call, clock, config, UTC)

    async def select() -> EmojiReplyPart | None:
        return await selector.select(
            EmojiIntent(), (), "测试者", ModelPreference.PREFERRED, has_embedding=False
        )

    assert await select() is not None
    keys = [active.entry_key, banned.entry_key]
    assert store.set_removed(keys, True)
    assert await select() is None and len(calls) == 1
    assert store.read_sendable(active.digest) is None
    assert store.read_catalog_media(active.digest) == PNG + b"active"
    removed, total = store.browse_page("", 0, 20, removed=True)
    assert total == 2 and all(entry.is_removed for entry in removed)
    assert store.set_removed(keys, False)
    assert await select() is not None and len(calls) == 2
    assert store.read_sendable(banned.digest) is None
    assert store.read_catalog_media(banned.digest) == PNG + b"banned"


@pytest.mark.asyncio
async def test_semantic_selection_refreshes_incrementally_and_falls_back(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "test.db", tmp_path, clock)
    store.open()
    happy = store.collect(synthetic_emoji("orange"), register=False)
    sad = store.collect(synthetic_emoji("blue"), register=False)
    assert happy.digest is not None and sad.digest is not None
    store.register_recognition(happy.digest, EmojiTags(emotion=("高兴",), content=("笑脸",)))
    store.register_recognition(sad.digest, EmojiTags(emotion=("难过",), content=("哭脸",)))
    store.update_catalog(happy.digest, is_registered=True)
    store.update_catalog(sad.digest, is_registered=True)
    requests: list[tuple[str | bytes, ...]] = []
    vectors = {
        "笑脸": (1.0, 0.0, 0.0),
        "哭脸": (0.0, 1.0, 0.0),
        "问号": (0.0, 0.0, 1.0),
        "高兴": (1.0, 0.0, 0.0),
        "困惑": (0.0, 0.0, 1.0),
    }

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.purpose is CallPurpose.OPTIONAL
        if request.embedding_inputs:
            requests.append(request.embedding_inputs)
        if request.context.get("task") == "emoji":
            return OrganResponse(request.organ_id, '{"selected": 1}')
        if request.embedding_inputs == ("拒绝",):
            raise CallRejectedError(request.organ_id, "测试拒绝")
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": "test"},
            embeddings=tuple(vectors[str(text)] for text in request.embedding_inputs),
        )

    config = HeartbeatConfig(qq_emoji_visual_enabled=False)  # 本用例测语义选择，关掉默认的视觉选择
    selector = EmojiSelector(store, call, clock, config, UTC)
    selector.update_spaces(((1, "test"),), ())
    for entry, text in ((happy, "高兴"), (sad, "难过")):
        assert entry.digest is not None
        store.write_vector(
            entry.digest,
            "tag",
            "emotion",
            "test",
            (1.0, 0.0, 0.0) if text == "高兴" else (0.0, 1.0, 0.0),
            expected_text=text,
        )

    async def select(emotion: str) -> EmojiReplyPart | None:
        return await selector.select(
            EmojiIntent(emotion, True), (), "用户", ModelPreference.PREFERRED, has_embedding=True
        )

    assert await select("高兴") == EmojiReplyPart(happy.digest, True)
    assert requests[-1] == ("高兴",)
    await select("困惑")
    assert requests[-1] == ("困惑",)

    added = store.collect(synthetic_emoji("purple"), register=False)
    assert added.digest is not None
    store.register_recognition(added.digest, EmojiTags(emotion=("困惑",), content=("问号",)))
    store.update_catalog(added.digest, is_registered=True)
    store.write_vector(
        added.digest, "tag", "emotion", "test", (0.0, 0.0, 1.0), expected_text="困惑"
    )
    await select("困惑")
    assert requests[-1] == ("困惑",)
    clock.advance(timedelta(seconds=300))
    assert await select("困惑") == EmojiReplyPart(added.digest, True)
    assert requests[-1] == ("困惑",)
    fallback = await select("拒绝")
    assert fallback is not None and fallback.digest in {happy.digest, sad.digest, added.digest}
    assert requests[-1] == ("拒绝",)

    store.set_status(added.digest, is_registered=True, is_banned=True)
    result = await select("困惑")
    assert result is None or result.digest != added.digest
    assert requests[-1] == ("困惑",)


@pytest.mark.asyncio
async def test_no_embedding_uses_text_and_skips_missing_or_invalid_selection(
    tmp_path: Path,
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "test.db", tmp_path, clock)
    store.open()
    answers = iter((' {"selected": 2}', '{"selected": true}', '{"selected": 1}'))
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        assert not request.embedding_inputs
        assert request.context["task"] == "emoji"
        assert request.prompt.count("表示喜欢（#") == 2
        return OrganResponse(request.organ_id, next(answers))

    config = HeartbeatConfig(qq_emoji_visual_enabled=False)  # 本用例测文字选择，关掉默认的视觉选择
    selector = EmojiSelector(store, call, clock, config, UTC)
    plan = parse_plan('{"reply": true, "intent": "打招呼", "select_emoji": {"emotion": "喜欢"}}')
    assert plan is not None and plan.emoji is not None
    intent = plan.emoji

    async def select() -> EmojiReplyPart | None:
        return await selector.select(
            intent, (), "用户", ModelPreference.PREFERRED, has_embedding=False
        )

    assert await select() is None
    assert calls == []
    for data in (b"first", b"second"):
        store.collect(PNG + data, description="表示喜欢", register=True)
    second = await select()
    assert second is not None
    assert await select() is None
    selection = await select()
    assert selection is not None and selection.before_text is False
    assert selection.digest != second.digest


def test_selector_keeps_one_hundred_shared_descriptions_and_tags(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = EmojiStore(tmp_path / "test.db", tmp_path, clock)
    store.open()
    digests = {
        store.collect(
            synthetic_emoji(f"#{index:06x}"), description="笑脸", tags=("笑",), register=True
        ).digest
        for index in range(100)
    }

    async def call(request: OrganRequest) -> OrganResponse:
        raise AssertionError(request.organ_id)

    candidates = EmojiSelector(store, call, clock, HeartbeatConfig(), UTC)._candidates()
    assert set(candidates) == digests and len(candidates) == 100


class GatedHeartbeatOrgans:
    """规划器直接给出表情意图；回复器和表情选择各有一道闸门，控制完成顺序。"""

    def __init__(self, *, ignore_emoji_cancel: bool = False) -> None:
        self.requests: list[OrganRequest] = []
        self.reply_started = asyncio.Event()
        self.emoji_started = asyncio.Event()
        self.emoji_done = asyncio.Event()
        self.reply_gate = asyncio.Event()
        self.emoji_gate = asyncio.Event()
        self.emoji_cancelled = asyncio.Event()
        self.emoji_release = asyncio.Event()
        self.ignore_emoji_cancel = ignore_emoji_cancel

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        task = request.context.get("task")
        if task == "plan":
            from tests.planner_fixtures import plan_response

            return plan_response(
                request,
                {"reply": True, "intent": "回应", "select_emoji": {"emotion": "高兴"}},
            )
        if task == "emoji":
            self.emoji_started.set()
            try:
                await self.emoji_gate.wait()
            except asyncio.CancelledError:
                self.emoji_cancelled.set()
                if not self.ignore_emoji_cancel:
                    raise
                await self.emoji_release.wait()
            self.emoji_done.set()
            return OrganResponse(request.organ_id, '{"selected": 1}')
        self.reply_started.set()
        await self.reply_gate.wait()
        return OrganResponse(request.organ_id, "好的")


def make_qq_heartbeat(
    tmp_path: Path, organs: GatedHeartbeatOrgans, **config: Any
) -> tuple[Heartbeat, list[OutgoingMessage], str, TimelineDatabase]:
    """让 QQ 群消息直接进心跳，省掉真的 QQ 连接。"""
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    store = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    store.open()
    entry = store.collect(synthetic_emoji("red"), register=False)
    assert entry.digest is not None
    store.register_recognition(entry.digest, EmojiTags(emotion=("高兴",), content=("开心",)))
    assert store.update_catalog(entry.digest, is_registered=True)
    emergency_stop = EmergencyStop(tmp_path / "halt.json", clock)
    beating = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "小测", "birthday": "2008-01-01"},
                "user": {"name": "阿明"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(
            qq_emoji_visual_enabled=False,
            qq_emoji_followup_enabled=False,
            typing_delay_enabled=False,
            **config,
        ),
        permissions=PermissionChecker(emergency_stop),
        emergency_stop=emergency_stop,
        timezone=UTC,
        emoji_store=store,
    )
    sent: list[OutgoingMessage] = []
    beating.attach_channel("qq", sent.append)
    beating.wake_up()
    return beating, sent, entry.digest, timeline


def submit_group_message(beating: Heartbeat, content: str = "你好") -> None:
    assert beating.submit(
        Perception(
            channel="qq",
            sender_id="member",
            content=content,
            visibility=VisibilityScope.GROUP,
            trust=TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "group-1", "message-1"),
        )
    )


@pytest.fixture
def made(tmp_path: Path) -> Iterator[list[TimelineDatabase]]:
    timelines: list[TimelineDatabase] = []
    yield timelines
    for timeline in timelines:
        timeline.close()


@pytest.mark.asyncio
async def test_emoji_selection_runs_parallel_with_replyer(
    made: list[TimelineDatabase], tmp_path: Path
) -> None:
    """D117：回复器还在等模型时，表情选择已经在途；表情先完成就随正文一起发。"""
    organs = GatedHeartbeatOrgans()
    beating, sent, digest, timeline = make_qq_heartbeat(tmp_path, organs)
    made.append(timeline)
    submit_group_message(beating)
    await beating.beat()
    await asyncio.wait_for(
        asyncio.gather(organs.reply_started.wait(), organs.emoji_started.wait()), timeout=5
    )

    organs.emoji_gate.set()
    await asyncio.wait_for(organs.emoji_done.wait(), timeout=5)
    organs.reply_gate.set()
    await beating.wait_for_thought()
    await beating.beat()

    [body] = [
        message
        for message in sent
        if message.kind is MessageKind.REPLY and message.content == "好的"
    ]
    assert body.emoji_digest is None
    assert body.confirm_platform_delivery is not None
    assert not any(message.emoji_digest == digest for message in sent)

    body.confirm_platform_delivery("synthetic-message-id")
    await beating.beat()

    assert any(message.emoji_digest == digest for message in sent)


@pytest.mark.asyncio
async def test_emoji_selection_past_grace_is_skipped(
    made: list[TimelineDatabase], tmp_path: Path
) -> None:
    """D117：过了宽限时间表情还没回来，就取消它，只发正文。"""
    organs = GatedHeartbeatOrgans()
    beating, sent, _, timeline = make_qq_heartbeat(
        tmp_path, organs, emoji_selection_grace_seconds=0.01
    )
    made.append(timeline)
    submit_group_message(beating)
    await beating.beat()
    await asyncio.wait_for(
        asyncio.gather(organs.reply_started.wait(), organs.emoji_started.wait()), timeout=5
    )

    organs.reply_gate.set()
    await beating.wait_for_thought()
    await beating.beat()

    assert organs.emoji_cancelled.is_set()
    assert [message.content for message in sent if message.kind is MessageKind.REPLY] == ["好的"]
    assert not any(message.emoji_digest for message in sent)


@pytest.mark.asyncio
async def test_stop_emoji_selection_awaits_normal_cancel() -> None:
    started = asyncio.Event()

    async def selection() -> EmojiReplyPart | None:
        started.set()
        try:
            await asyncio.Future[None]()
        except asyncio.CancelledError:
            return None

    task = asyncio.create_task(selection())
    await started.wait()
    await ConversationDelivery._stop_emoji_selection(task, 0.05)
    assert task.done()


@pytest.mark.asyncio
async def test_stop_emoji_selection_returns_after_cancel_timeout(
    caplog: pytest.LogCaptureFixture,
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def selection() -> EmojiReplyPart | None:
        started.set()
        try:
            await asyncio.Future[None]()
        except asyncio.CancelledError:
            await release.wait()
        return None

    task = asyncio.create_task(selection())
    await started.wait()
    await asyncio.wait_for(ConversationDelivery._stop_emoji_selection(task, 0.01), timeout=0.2)
    assert "仍未停止，忽略其结果" in caplog.text
    release.set()
    await asyncio.wait_for(task, timeout=0.2)


@pytest.mark.asyncio
async def test_finish_reply_does_not_block_on_stuck_emoji(
    made: list[TimelineDatabase], tmp_path: Path
) -> None:
    organs = GatedHeartbeatOrgans(ignore_emoji_cancel=True)
    beating, sent, _, timeline = make_qq_heartbeat(
        tmp_path,
        organs,
        emoji_selection_grace_seconds=0.01,
        emoji_selection_cancel_wait_seconds=0.1,
    )
    made.append(timeline)
    submit_group_message(beating)
    await beating.beat()
    await asyncio.wait_for(
        asyncio.gather(organs.reply_started.wait(), organs.emoji_started.wait()), timeout=5
    )
    organs.reply_gate.set()
    await asyncio.wait_for(beating.wait_for_thought(), timeout=1)
    await beating.beat()

    assert organs.emoji_cancelled.is_set()
    assert [message.content for message in sent if message.kind is MessageKind.REPLY] == ["好的"]
    organs.emoji_release.set()
    await asyncio.wait_for(organs.emoji_done.wait(), timeout=1)


def test_sample_respects_last_used_when_recent_sends_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    fresh = store.collect(synthetic_emoji("red"), description="新图", register=True)
    used = store.collect(synthetic_emoji("blue"), description="刚发过", register=True)
    outside = store.collect(synthetic_emoji("green"), description="较远", register=True)
    assert fresh.digest and used.digest and outside.digest
    store.record_use(used.digest)

    async def unused_call(request: OrganRequest) -> OrganResponse:
        raise AssertionError(request.organ_id)

    selector = EmojiSelector(store, unused_call, clock, HeartbeatConfig(), UTC)
    candidates = selector._candidates()
    scores = {fresh.digest: 0.9, used.digest: 0.9}
    captured_weights: list[float] = []
    captured_pool: list[str] = []

    def fake_choices(population: list[str], *, weights: list[float], k: int) -> list[str]:
        captured_weights.extend(weights)
        captured_pool.extend(population)
        return [population[0]]

    monkeypatch.setattr("aureus.heartbeat.emoji_selection.random.choices", fake_choices)
    selected = selector._sample((fresh.digest, used.digest), scores, candidates, 0.5)
    assert selected == fresh.digest
    assert len(captured_weights) == 2
    assert captured_weights[0] == pytest.approx(1.0)
    assert captured_weights[1] == pytest.approx(0.05)
    captured_pool.clear()
    planned = {fresh.digest: 0.95, used.digest: 0.75, outside.digest: 0.74}
    selector._sample(tuple(planned), planned, candidates, 0.5)
    assert captured_pool == [fresh.digest, used.digest]


def test_sample_hard_dedup_excludes_recent_and_falls_back(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    colors = ["red", "green", "blue", "yellow", "purple", "cyan"]
    entries = [store.collect(synthetic_emoji(c), description=c, register=True) for c in colors]
    digests = [entry.digest for entry in entries]
    assert all(digest is not None for digest in digests)
    all_digests = [digest for digest in digests if digest is not None]

    async def unused_call(request: OrganRequest) -> OrganResponse:
        raise AssertionError(request.organ_id)

    selector = EmojiSelector(store, unused_call, clock, HeartbeatConfig(), UTC)
    candidates = selector._candidates()
    scores = dict.fromkeys(all_digests, 0.95)

    for digest in all_digests[:5]:
        selector.record_sent(digest)
    # 池中仍有第 6 张未被近期发送过：应稳定选中第 6 张
    for _ in range(10):
        assert selector._sample(all_digests, scores, candidates, 0.5) == all_digests[5]

    # 全池均在最近 5 次窗口内时应退回而不返回 None
    selector.record_sent(all_digests[5])
    fallback_pick = selector._sample(all_digests, scores, candidates, 0.5)
    assert fallback_pick in set(all_digests)


def test_after_sticker_receipt_records_sent(made: list[TimelineDatabase], tmp_path: Path) -> None:
    organs = GatedHeartbeatOrgans()
    beating, _sent, _digest, timeline = make_qq_heartbeat(tmp_path, organs)
    made.append(timeline)
    selector = beating._conversation.emoji_selector
    assert selector is not None
    key = ConversationKey("qq", "bot", "group", "group-1")
    perception = Perception(
        channel="qq",
        sender_id="member",
        content="你好",
        visibility=VisibilityScope.GROUP,
        trust=TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "group-1", "msg-1"),
    )

    _after_sticker_receipt(
        beating, key, perception, EmojiReplyPart("digest-fail"), False, "followup"
    )
    assert list(selector._recent_sends) == []

    _after_sticker_receipt(
        beating, key, perception, EmojiReplyPart("digest-followup"), True, "followup"
    )
    _after_sticker_receipt(beating, key, perception, EmojiReplyPart("digest-late"), True, "")
    assert list(selector._recent_sends) == ["digest-followup", "digest-late"]


@pytest.mark.asyncio
async def test_tag_semantic_fuses_emotion_and_content_axes(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    e_both = store.collect(synthetic_emoji("red"), register=False)
    e_emotion_only = store.collect(synthetic_emoji("blue"), register=False)
    e_content_only = store.collect(synthetic_emoji("green"), register=False)
    assert e_both.digest and e_emotion_only.digest and e_content_only.digest

    store.register_recognition(e_both.digest, EmojiTags(emotion=("开心",), content=("鼓掌",)))
    store.register_recognition(e_emotion_only.digest, EmojiTags(emotion=("笑",)))
    store.register_recognition(e_content_only.digest, EmojiTags(content=("猫",)))
    for record in (e_both, e_emotion_only, e_content_only):
        assert record.digest is not None
        store.update_catalog(record.digest, is_registered=True)
    store.write_vector(e_both.digest, "tag", "emotion", "test", (1.0, 0.0), expected_text="开心")
    store.write_vector(e_both.digest, "tag", "content", "test", (1.0, 0.0), expected_text="鼓掌")
    store.write_vector(
        e_emotion_only.digest, "tag", "emotion", "test", (0.8, 0.6), expected_text="笑"
    )
    store.write_vector(
        e_content_only.digest, "tag", "content", "test", (0.9, sqrt(1 - 0.81)), expected_text="猫"
    )

    seen_inputs: list[tuple[str | bytes, ...]] = []

    async def call(request: OrganRequest) -> OrganResponse:
        seen_inputs.append(request.embedding_inputs)
        if request.embedding_inputs == ("开心",):
            return OrganResponse(
                request.organ_id, "", metadata={"embedding_space": "test"}, embeddings=((0.0, 1.0),)
            )
        return OrganResponse(
            request.organ_id, "", metadata={"embedding_space": "test"}, embeddings=((1.0, 0.0),)
        )

    selector = EmojiSelector(
        store,
        call,
        clock,
        HeartbeatConfig(qq_emoji_visual_enabled=False),
        UTC,
    )
    selector.update_spaces(((1, "test"),), ())
    long_prefix = "旧对话" * 200
    dialogue = f"{long_prefix}，最新的尾巴在这里"

    # 1. 有情绪意图且有对话：联合查询 emotion (0.65) + content (0.35)
    # e_emotion_only: emotion=0.6 -> 0.6
    # e_both: emotion=0.0, content=1.0 -> 0.65*0 + 0.35*1.0 = 0.35
    # e_content_only: content=0.9 -> 0.9
    selected, ranked = await selector._tag_semantic(
        EmojiIntent("开心"),
        dialogue,
        selector._candidates(),
        ModelPreference.PREFERRED,
        0.5,
    )
    assert selected == e_content_only.digest
    assert ranked == (e_content_only.digest, e_emotion_only.digest, e_both.digest)
    assert seen_inputs[0] == ("开心",)
    assert "最新的尾巴在这里" in str(seen_inputs[1][0])
    assert len(str(seen_inputs[1][0])) <= 500

    # 2. 无情绪意图：主查 content 轴，缺失 content 的 e_emotion_only 由 emotion 轴补充
    seen_inputs.clear()
    selected_no_emotion, ranked_no_emotion = await selector._tag_semantic(
        EmojiIntent(""),
        "最新的尾巴在这里",
        selector._candidates(),
        ModelPreference.PREFERRED,
        0.5,
    )
    assert len(seen_inputs) == 1
    assert seen_inputs[0] == ("最新的尾巴在这里",)
    assert set(ranked_no_emotion) == {e_both.digest, e_content_only.digest, e_emotion_only.digest}
    assert selected_no_emotion in {e_both.digest, e_content_only.digest, e_emotion_only.digest}


@pytest.mark.asyncio
async def test_followup_embeds_resolved_target_and_clean_reply(
    made: list[TimelineDatabase], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = GatedHeartbeatOrgans()
    beating, _, digest, timeline = make_qq_heartbeat(tmp_path, organs)
    made.append(timeline)
    flow = beating._conversation
    delivery = flow.delivery
    delivery._config = delivery._config.model_copy(update={"qq_emoji_followup_enabled": True})
    selector = flow.emoji_selector
    assert selector is not None
    assert selector._store.write_vector(
        digest, "tag", "content", "test", (1.0, 0.0), expected_text="开心"
    )
    selector.update_spaces(((1, "test"),), ())
    delivery._capabilities.has_text_embedding = True
    seen = []

    async def fake_call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "reply":
            return OrganResponse(request.organ_id, "<think>哈哈 隐藏草稿</think>记下了///明天  见")
        assert request.organ_id == "text_embedding"
        seen.append(request.embedding_inputs)
        return OrganResponse(
            request.organ_id, "", metadata={"embedding_space": "test"}, embeddings=(_vector(0.45),)
        )

    selector._call = delivery._call = fake_call

    def heard(
        identifier: int,
        text: str,
        *attachments: MediaReference,
        components: tuple[MessageComponent, ...] = (),
    ) -> _Heard:
        perception = Perception(
            channel="qq",
            sender_id=f"member-{identifier}",
            content=text,
            visibility=VisibilityScope.GROUP,
            trust=TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "group-1", f"message-{identifier}"),
            attachments=attachments,
            components=components,
        )
        message = InboxMessage(
            identifier,
            ConversationKey.from_perception(perception),
            perception,
            "成员",
            "群",
            beating._clock.now(),
            "pending",
        )
        return _Heard(perception, inbox_message_to_record(message), False)

    target = heard(
        1,
        "@bot 明天\n  七点吗 [合并转发] …",
        components=(
            MessageComponent("at", 0, target_account_id="bot"),
            MessageComponent("text", 1, text="明天\n  七点吗"),
            MessageComponent("forward", 2, forward_id="ticket"),
        ),
    )
    newer = heard(2, "最新的无关消息")
    job = await _reply_job((target, newer), beating._conversation_job)
    plan = Plan(True, "记录", None, "无关计划", target_record_id=1)
    outcome = await flow._reply_with_review(job, plan, _RoundRecall(), None)
    assert outcome.response and outcome.response.suggestion == "记下了\n明天  见"
    assert not seen and outcome.after_text_selection is not None
    task = outcome.after_text_selection()
    assert task is not None and await task == EmojiReplyPart(digest, False)
    assert seen == [("明天 七点吗\n记下了 明天 见",)]

    # A stronger effective threshold must reach the lazy selector too.
    tired = replace(job, expression=ExpressionReading(True, affect=ConversationAffect(hurt=1.0)))
    start = delivery._choose_after_text(tired, plan, outcome, None)
    assert start is not None
    task = start()
    assert task is not None and await task is None
    assert seen == [("明天 七点吗\n记下了 明天 见",)] * 2
    delivery._capabilities.has_text_embedding = False
    assert delivery._choose_after_text(job, plan, outcome, None) is None
    delivery._capabilities.has_text_embedding = True
    assert (
        delivery._choose_after_text(job, replace(plan, emoji=EmojiIntent()), outcome, None) is None
    )
    with monkeypatch.context() as patch:
        query = Mock(wraps=_followup_query)
        patch.setattr("aureus.heartbeat.conversation_delivery._followup_query", query)
        veto = replace(plan, allow_sticker_followup=False)
        assert delivery._choose_after_text(job, veto, outcome, None) is None
        query.assert_not_called()
        assert delivery._choose_after_text(job, plan, outcome, None) is not None
        query.assert_called_once()

    assert (
        _followup_query(job, replace(plan, target_record_id=None), "收到") == "最新的无关消息\n收到"
    )
    assert _followup_query(job, plan, "  ") is None
    assert _followup_query(replace(job, target_candidates=(newer,)), plan, "收到") is None
    for missing in (-1, 3):
        assert _followup_query(job, replace(plan, target_record_id=missing), "收到") is None
    row = target.record
    for messages in ((), (row, row), (row.model_copy(update={"actor_type": ActorType.ME}),)):
        assert _followup_query(replace(job, messages=messages), plan, "收到") is None
    for changes in (
        {"inbox_message_id": 2},
        {"message_id": "stale"},
        {"source_kind": "timeline"},
        {"recipient_id": "other"},
        {"qq_social_notice": "reaction"},
    ):
        stale = row.model_copy(update={"metadata": {**row.metadata, **changes}})
        assert _followup_query(replace(job, messages=(stale, newer.record)), plan, "收到") is None

    long = heard(1, "前" + "甲" * 600)
    wide = replace(job, messages=(long.record,), target_candidates=(long,))
    body = "首" + "乙" * 600
    assert _followup_query(wide, plan, body) == "甲" * 249 + "\n" + "乙" * 250
    assert _followup_query(wide, plan, "短") == "甲" * 498 + "\n短"
    assert _followup_query(job, plan, body) == "明天 七点吗\n" + "乙" * 493
    image = heard(1, "[图片]", MediaReference("image", "synthetic"))
    bare = replace(job, messages=(image.record,), target_candidates=(image,))
    assert _followup_query(bare, plan, body) == "乙" * 500
    slot = PromptSlot(0, 4, (1, 0), 1, "image", described=True, description="白猫")
    captioned = replace(bare, messages=(with_media_slots(image.record, (slot,)),))
    assert _followup_query(captioned, plan, "可爱") == "白猫\n可爱"


def test_visual_ranked_pushes_recent_back_and_samples_wider_pool(
    tmp_path: Path,
) -> None:
    clock = ManualClock(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    digests: list[str] = []
    for index in range(6):
        entry = store.collect(
            synthetic_emoji(f"#{index:02x}0000"), description=f"d{index}", register=True
        )
        assert entry.digest is not None
        digests.append(entry.digest)

    async def unused_call(request: OrganRequest) -> OrganResponse:
        raise AssertionError(request.organ_id)

    selector = EmojiSelector(
        store,
        unused_call,
        clock,
        HeartbeatConfig(qq_emoji_candidate_limit=3),
        UTC,
    )
    candidates = selector._candidates()

    # 1. ranked 为空且总数 <= limit 时保持确定性顺序
    small_candidates = {d: candidates[d] for d in digests[:3]}
    assert selector._select_fallback_order(small_candidates, (), 3) == digests[:3]

    # 2. ranked 非空：把近期发过的 digests[0] 后置，非近期优先且在 2 * limit 范围内随机抽样
    selector.record_sent(digests[0])
    picked_sets: list[tuple[str, ...]] = []
    seen_counts: Counter[str] = Counter()
    for _ in range(40):
        order = selector._select_fallback_order(candidates, digests, 3)
        assert len(order) == 3
        assert digests[0] not in order  # 还有 5 个非近期候选，近期候选不该挤进前 3
        picked_sets.append(tuple(sorted(order)))
        seen_counts.update(order)
    assert len(set(picked_sets)) > 1
    assert len(seen_counts) >= 4
