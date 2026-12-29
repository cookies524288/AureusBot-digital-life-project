"""D428 foreground caption recall must have a viable source before fetching bytes."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import get_ident

import pytest

from aureus.common import ManualClock
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import read_only_connection, write_transaction
from aureus.heartbeat.inbox_captions import _EXACT, _SIMILAR, CaptionMatch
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


def test_lookup_uses_indexed_originals_without_scanning_the_inbox(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    InboxStore(path, ManualClock(NOW))
    index = InboxImageIndex(path, _unexpected_call, lambda: False)
    with read_only_connection(path) as database:
        index.prepare_picture_queries(database)
        for query in (_EXACT, _SIMILAR):
            plan = database.execute(
                "EXPLAIN QUERY PLAN " + query,
                {"requests": "[]", "exclude": None, "space": "mock"},
            )
            steps = [row["detail"] for row in plan]
            assert not any(step.startswith(("SCAN m ", "SCAN c ")) for step in steps)
            assert any(step.startswith("SEARCH m USING INTEGER PRIMARY KEY") for step in steps)
            if query == _EXACT:
                assert any("idx_inbox_media_digest (digest=?)" in step for step in steps)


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
        files=InboxMediaFiles(tmp_path / "media", 4096),
        spaces=lambda: () if case == "no_spaces" else ((1, "mock"),),
        allows=lambda key: case != "denied" or key != original.conversation,
    )
    main = get_ident()
    probes = []
    probe = index.caption_source_edges

    def count(*, allow_similar: bool = True) -> frozenset[int]:
        assert get_ident() != main
        probes.append(True)
        return probe(allow_similar=allow_similar)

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
        if case in ("vector", "vector_off"):
            assert index._save(original.id, "original", "mock", (1.0, 0.0))
        else:
            archive = InboxMediaArchive(
                db, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
            )
            archive.save(original, origin.attachments[0], raw, "image/png")
        assert store.save_image_note(
            original.id, origin, 0, InboxImageNote("vlm_direct", "合成说明")
        )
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
    assert store.save_image_note(source.id, second, 0, InboxImageNote("vlm_direct", "绿色原图"))
    reads = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        reads.append(item.file_id)
        return raw, "image/png"

    media = InboxMedia(_unexpected_call, inbox_store=store)
    media.read = read
    media.caption_index = InboxImageIndex(
        path, _unexpected_call, lambda: False, files=InboxMediaFiles(tmp_path / "media", 4096)
    )
    # The newest message has an uncaptioned image too. Exclude itself but keep the next lookup.
    result = await media.recall_earlier_images(
        [inbox_message_to_record(target), inbox_message_to_record(source)],
        target.conversation,
        ModelPreference.PREFERRED,
    )
    assert reads == ["first"]
    assert "绿色原图" in result[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        "source_recalled",
        "source_permission",
        "target_permission",
        "source_note",
        "source_content",
        "target_sender",
        "source_link",
        "target_link",
        "missing",
        "corrupt",
        "unavailable",
        "target_note",
        "digest",
        "unarchived",
        "unchanged",
    ],
)
async def test_exact_copy_requires_both_originals_and_current_grants(
    tmp_path: Path, change: str
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "inbox.db"
    files = InboxMediaFiles(tmp_path / "media", 4096)
    store = InboxStore(path, clock)
    archive = InboxMediaArchive(
        path, files.directory, clock, max_bytes=files.max_bytes, total_bytes=8192, retention_days=1
    )
    original = Perception(
        "qq",
        "friend",
        "[图片]",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "one", "first"),
        attachments=(MediaReference("image", "one"),),
    )
    query = replace(
        original,
        route=MessageRoute("bot", "group", "two", "second"),
        attachments=(MediaReference("image", "two"),),
    )
    source = store.add(original)
    target = store.add(query)
    assert source and target
    direct = InboxImageNote("vlm_direct", "合成说明")
    data = _png("yellow")
    digest = sha256(data).hexdigest()
    archive.save(source, original.attachments[0], data, "image/png")
    assert store.save_image_note(source.id, original, 0, direct)
    allowed = {source.conversation, target.conversation}
    images = InboxImageIndex(
        path, _unexpected_call, lambda: False, files=files, allows=allowed.__contains__
    )
    request = (target.conversation, query.visibility, digest)
    match = await images.recall_exact_caption(*request, exclude_message_id=target.id)
    assert match and match.kind == "exact" and match.text == direct.value
    assert images.exact_captions_for([request, request]) == {request: match}
    assert images.caption_current(match, *request[:2], exclude_message_id=target.id)
    assert not await images.recall_exact_caption(*request, exclude_message_id=source.id)
    if change == "source_recalled":
        store.mark_recalled(source.conversation, "first")
    elif change == "source_permission":
        allowed.remove(source.conversation)
    elif change == "target_permission":
        allowed.remove(target.conversation)
    elif change in ("source_note", "target_note"):
        victim = source if change == "source_note" else target
        assert store.save_image_note(
            victim.id,
            victim.perception,
            0,
            InboxImageNote("vlm_direct", "不同说明"),
            expected_note=direct if change == "source_note" else None,
        )
    elif change in ("source_content", "target_sender", "source_link", "unavailable"):
        with write_transaction(path, operation="test.change_source") as db:
            if change == "source_content":
                db.execute("UPDATE inbox_messages SET content='changed' WHERE id=?", (source.id,))
            elif change == "target_sender":
                db.execute("UPDATE inbox_messages SET sender_id='changed' WHERE id=?", (target.id,))
            elif change == "source_link":
                db.execute("UPDATE inbox_media_links SET file_id='changed'")
            else:
                db.execute("UPDATE inbox_media_assets SET available=0")
    elif change == "target_link":
        archive.save(target, query.attachments[0], _png("blue"), "image/png")
    elif change == "missing":
        files.path(digest).unlink()
    elif change == "corrupt":
        files.path(digest).write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    elif change == "digest":
        digest = "0" * 64
    elif change == "unchanged":
        archive.save(target, query.attachments[0], data, "image/png")
    note = InboxImageNote("vlm_exact", direct.value)
    assert store.save_image_note(
        target.id, query, 0, note, match=match, digest=digest, allows=allowed.__contains__
    ) is (change in ("unchanged", "unarchived"))
    if change == "unarchived":
        with pytest.raises(ValueError, match="补绑"):
            archive.save(target, query.attachments[0], data, "image/png")
        assert not await images.recall_exact_caption(*request, exclude_message_id=source.id)
        assert store.get_visible_image(target.conversation, target.id, 0) == (
            query,
            query.attachments[0],
            note,
        )
    if change == "unchanged":
        store.mark_recalled(source.conversation, "first")
        second = await images.recall_exact_caption(*request)
        assert second and second.source_inbox_id == target.id and second.witness.note == note
        assert not store.save_image_note(target.id, query, 0, direct)
        assert store.save_image_note(target.id, query, 0, direct, expected_note=note)
        assert not store.save_image_note(
            target.id, query, 0, note, expected_note=direct, match=match, digest=digest
        )
    elif change in {
        "source_permission",
        "target_permission",
        "missing",
        "corrupt",
        "source_link",
        "source_recalled",
        "unavailable",
    }:
        assert not images.exact_captions_for([request])


def test_caption_origins_permissions_positions_and_vector_revision(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    clock = ManualClock(NOW)
    store = InboxStore(path, clock)
    files = InboxMediaFiles(tmp_path / "media", 4096)
    archive = InboxMediaArchive(
        path, files.directory, clock, max_bytes=files.max_bytes, total_bytes=8192, retention_days=1
    )
    prior = Perception(
        "qq",
        "friend",
        "[图片]",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
        route=MessageRoute("bot", "private", "friend", "m1"),
        attachments=(
            MediaReference("image", "first"),
            MediaReference("image", "other"),
            MediaReference("image", "forward", forward_sender="quoted"),
            MediaReference("image", "sticker", is_emoji=True),
            MediaReference("file", "letter"),
        ),
    )
    source = store.add(prior)
    target = store.add(replace(prior, route=MessageRoute("bot", "private", "friend", "m2")))
    assert source and target
    data = _png("orange")
    digest = sha256(data).hexdigest()
    direct = InboxImageNote("vlm_direct", "第一位置")
    legacy = InboxImageNote("vlm", "历史位置")
    for i in (3, 4):
        assert not store.save_image_note(source.id, prior, i, direct)
    for i in (0, 1, 2):
        archive.save(source, prior.attachments[i], data, "image/png")
    assert store.save_image_note(source.id, prior, 0, legacy)
    assert store.save_image_note(source.id, prior, 2, direct)
    index = InboxImageIndex(
        path, _unexpected_call, lambda: True, files=files, spaces=lambda: ((1, "space"),)
    )
    for item in prior.attachments[:4]:
        assert index._save(source.id, item.file_id, "space", (1.0, 0.0))
    assert index.caption_source_edges(allow_similar=False) == {source.id}
    room = replace(target.conversation, kind="group", recipient_id="elsewhere")
    request = target.conversation, prior.visibility, digest
    assert not index.exact_captions_for([request])

    def similar() -> CaptionMatch | None:
        return index._similar_caption_by_vector(
            target.conversation, prior.visibility, "space", (1.0, 0.0), target.id, 0.90
        )

    assert similar() is None
    picture = next(item for item in index.browse(None, 10) if item["position"] == 0)
    assert picture["origin"] == "legacy" and picture["text"] == legacy.value
    assert store.save_image_note(source.id, prior, 0, direct, expected_note=legacy)
    assert store.save_image_note(source.id, prior, 1, InboxImageNote("vlm_direct", "第二位置"))
    batch = index.exact_captions_for([request, (room, VisibilityScope.GROUP, digest)])
    assert list(batch) == [request] and batch[request].source_position == 0
    hint = similar()
    assert hint and hint.kind == "similar" and hint.score == 1 and hint.source_position == 0
    assert index.caption_current(hint, target.conversation, prior.visibility)
    assert not index.caption_current(hint, room, VisibilityScope.GROUP)
    assert not store.save_image_note(
        target.id,
        target.perception,
        0,
        InboxImageNote("vlm_exact", hint.text),
        match=hint,
        digest=digest,
    )
    assert not store.save_image_note(target.id, target.perception, 0, direct, match=hint)
    assert not store.save_image_note(
        source.id,
        prior,
        1,
        direct,
        expected_note=InboxImageNote("vlm_direct", "第二位置"),
        digest="0" * 64,
    )
    assert store.save_image_note(target.id, target.perception, 0, direct, digest=digest)
    assert index.caption_current(
        hint,
        target.conversation,
        prior.visibility,
        exclude_message_id=target.id,
        target=target.perception,
        target_position=0,
        digest=digest,
    )
    with write_transaction(path, operation="test.replace_vector") as db:
        db.execute("UPDATE inbox_image_vectors SET vector='[NaN,0]' WHERE attachment='first'")
    assert not index.caption_current(hint, target.conversation, prior.visibility)
    other = similar()
    assert other and other.source_position == 1
    store.mark_read([source.id])
    assert (
        store.list_read_history(
            source.conversation, prior.visibility, before_id=None, keyword="第二位置", limit=1
        )[0].id
        == source.id
    )
