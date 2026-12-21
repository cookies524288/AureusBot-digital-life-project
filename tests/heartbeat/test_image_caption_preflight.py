"""D428 foreground caption recall must have a viable source before fetching bytes."""

from dataclasses import replace
from pathlib import Path
from threading import get_ident

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_vision_and_emoji_context import NOW, _png


async def _unexpected_call(request: OrganRequest) -> OrganResponse:
    raise AssertionError(request.organ_id)


def test_standalone_image_index_without_archive(tmp_path: Path) -> None:
    index = InboxImageIndex(tmp_path / "legacy.db", _unexpected_call, lambda: False)
    assert not index.caption_source_edges()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["empty", "exact", "no_spaces", "vector", "vector_off", "private", "denied", "recalled"]
)
async def test_foreground_caption_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    clock = ManualClock(NOW)
    db = tmp_path / "inbox.db"
    store = InboxStore(db, clock)
    origin = Perception(
        "qq",
        "friend",
        "[图片]",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "original"),
        attachments=(MediaReference("image", "original"),),
    )
    if case == "private":
        origin = replace(
            origin,
            route=MessageRoute("bot", "private", "friend", "original"),
            visibility=VisibilityScope.USER_ONLY,
            trust=TrustLevel.VERIFIED_USER,
        )
    query = replace(
        origin,
        route=MessageRoute("bot", "group", "query", "q"),
        visibility=VisibilityScope.GROUP,
        trust=TrustLevel.VERIFIED_CONTACT,
        attachments=(MediaReference("image", "one"), MediaReference("image", "two")),
    )
    original = store.add(origin)
    target = store.add(query)
    assert original and target
    raw = _png("purple")
    calls = []
    reads = []

    async def embed(request: OrganRequest) -> OrganResponse:
        calls.append(request.organ_id)
        return OrganResponse(
            "image_embedding", "", embeddings=((1.0, 0.0),), metadata={"embedding_space": "mock"}
        )

    async def read(source: Perception, item: MediaReference) -> tuple[bytes, str]:
        reads.append(item.file_id)
        return raw, "image/png"

    index = InboxImageIndex(
        db,
        embed,
        lambda: case in ("vector", "no_spaces"),
        clock=clock,
        spaces=lambda: () if case == "no_spaces" else ((1, "mock"),),
        allows=lambda key: case != "denied" or key != original.conversation,
    )
    main = get_ident()
    probes = []
    probe = index.caption_source_edges

    def count() -> frozenset[int]:
        assert get_ident() != main
        probes.append(True)
        return probe()

    monkeypatch.setattr(index, "caption_source_edges", count)
    media = InboxMedia(embed, inbox_store=store)
    media.read = read
    media.caption_index = index
    key = target.conversation
    preference = ModelPreference.PREFERRED
    record = inbox_message_to_record(target)
    text = store.add(
        replace(
            query,
            route=MessageRoute("bot", "group", "query", "text"),
            attachments=(),
            content="纯文字",
        )
    )
    assert text
    await media.recall_earlier_images([inbox_message_to_record(text)], key, preference)
    await media.recall_earlier_images(
        [record], key, preference, direct_vision={(target.id, 0), (target.id, 1)}
    )
    assert not probes and not reads
    if case != "empty":
        assert store.save_image_note(original.id, origin, 0, InboxImageNote("vlm", "合成说明"))
        if case in ("vector", "vector_off"):
            assert index._save(original.id, "original", "mock", (1.0, 0.0))
        else:
            archive = InboxMediaArchive(
                db, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
            )
            archive.save(original, origin.attachments[0], raw, "image/png")
            if case == "recalled":
                store.mark_recalled(original.conversation, "original")
    [result] = await media.recall_earlier_images([record], key, preference)
    assert len(probes) == 1
    assert reads == ([] if case in ("empty", "recalled", "vector_off") else ["one", "two"])
    assert calls == (["image_embedding"] * 2 if case == "vector" else [])
    assert ("合成说明" in result.content) is (case in ("exact", "no_spaces", "vector"))


@pytest.mark.asyncio
async def test_single_source_only_excludes_itself_within_a_batch(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    first = Perception(
        "qq",
        "friend",
        "[图片]",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "first"),
        attachments=(MediaReference("image", "first"),),
    )
    second = replace(
        first,
        route=MessageRoute("bot", "group", "room", "second"),
        attachments=(MediaReference("image", "second"), MediaReference("image", "extra")),
    )
    target, source = store.add(first), store.add(second)
    assert source and target
    raw = _png("green")
    archive = InboxMediaArchive(
        path, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )
    archive.save(source, second.attachments[0], raw, "image/png")
    assert store.save_image_note(source.id, second, 0, InboxImageNote("vlm", "绿色原图"))
    reads = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        reads.append(item.file_id)
        return raw, "image/png"

    media = InboxMedia(_unexpected_call, inbox_store=store)
    media.read = read
    media.caption_index = InboxImageIndex(path, _unexpected_call, lambda: False)
    # The newest message has an uncaptioned image too. Exclude itself but keep the next lookup.
    result = await media.recall_earlier_images(
        [inbox_message_to_record(target), inbox_message_to_record(source)],
        target.conversation,
        ModelPreference.PREFERRED,
    )
    assert reads == ["first"]
    assert "绿色原图" in result[0].content
