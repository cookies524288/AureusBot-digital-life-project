"""D401. Rebuild saved image vectors only when their space has left the active routes."""

import asyncio
from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from threading import get_ident

import pytest
from PIL import Image

from aureus.common import ManualClock, VisionConfig
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import open_connection, write_transaction
from aureus.core.embedding_progress import EmbeddingProgress, IndexProgress
from aureus.core.model_runtime import EmbeddingSpaces
from aureus.heartbeat import inbox_images
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.organs import ModelsConfig, OrganRequest, OrganResponse
from tests.heartbeat.test_index_building import PNG, START, _runtime, image_message, retry_rows
from tests.heartbeat.test_vision_selection import image_bytes


class ImageRig:
    def __init__(self, root: Path) -> None:
        self.path = root / "images.sqlite"
        self.clock = ManualClock(START)
        self.store = InboxStore(self.path, self.clock)
        self.runtime = _runtime(root)
        self.configure("old")
        self.allowed = True
        self.ready = True
        self.calls: list[OrganRequest] = []
        self.reads: list[str] = []
        self.response: tuple[float, ...] = (3.0, 4.0)
        self.pause = asyncio.Event()
        self.pause.set()
        self.started = asyncio.Event()
        self.images = InboxImageIndex(
            self.path,
            self.embed,
            lambda: self.ready,
            clock=self.clock,
            allows=self.allows,
            spaces=lambda: self.runtime.embedding_spaces.image,
        )
        self.progress = EmbeddingProgress(
            self.runtime, images=self.images, allows_conversation=self.allows
        )

    def configure(self, *spaces: str) -> None:
        self.runtime.embedding_spaces = EmbeddingSpaces(image=tuple(enumerate(spaces, start=1)))

    def allows(self, key: ConversationKey) -> bool:
        return self.allowed and key.recipient_id == "room"

    async def embed(self, request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "image_embedding"
        assert request.embedding_inputs == (PNG,)
        self.calls.append(request)
        space = self.runtime.embedding_spaces.image[0][1]
        self.started.set()
        await self.pause.wait()
        return OrganResponse(
            request.organ_id, "", metadata={"embedding_space": space}, embeddings=(self.response,)
        )

    def add(self, name: str, room: str = "room") -> InboxMessage:
        row = self.store.add(image_message(room, name, f"file-{name}"))
        assert row is not None
        return row

    async def read(self, _source: Perception, item: MediaReference) -> tuple[bytes, str]:
        self.reads.append(item.file_id)
        return PNG, "image/png"

    async def backfill(self, limit: int = 5) -> tuple[bool, bool]:
        return await self.images.backfill_batch(self.store, self.read, self.allows, limit)

    async def index(self, row: InboxMessage) -> None:
        await self.images.index(row.perception, row.perception.attachments[0], PNG)

    def vectors(self) -> list[tuple[int, str, str]]:
        with closing(open_connection(self.path, read_only=True)) as db:
            return [
                (row[0], row[1], row[2])
                for row in db.execute(
                    "SELECT id, attachment, space FROM inbox_image_vectors ORDER BY id"
                )
            ]


@pytest.fixture
def rig(tmp_path: Path) -> ImageRig:
    return ImageRig(tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("side", [None, 768])
async def test_ordinary_image_embedding_sizes_only_the_model_copy(
    rig: ImageRig, tmp_path: Path, side: int | None
) -> None:
    original = image_bytes("blue", size=(3840, 2160))
    row = rig.add("photo")
    source = row.perception
    attachment = source.attachments[0]
    archive = InboxMediaArchive(
        rig.path,
        tmp_path / "media",
        rig.clock,
        max_bytes=len(original),
        total_bytes=len(original),
        retention_days=30,
    )
    archive.save(row, attachment, original, "image/png")
    assert rig.store.save_image_note(row.id, source, 0, InboxImageNote("vlm_direct", "蓝色"))
    calls: list[OrganRequest] = []

    async def embed(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse(
            "image_embedding", "", embeddings=((1.0,),), metadata={"embedding_space": "old"}
        )

    async def read(_source: Perception, _item: MediaReference) -> tuple[bytes, str]:
        return original, "image/png"

    index = InboxImageIndex(
        rig.path,
        embed,
        lambda: True,
        clock=rig.clock,
        files=InboxMediaFiles(tmp_path / "media", len(original)),
        allows=rig.allows,
        spaces=lambda: rig.runtime.embedding_spaces.image,
        image_max_side=side or VisionConfig().image_max_side,
        image_compression_threshold_mb=0 if side else VisionConfig().image_compression_threshold_mb,
    )
    await index.index(source, attachment, original)
    assert rig.vectors() == [(1, attachment.file_id, "old")]
    exact = await index.recall_similar_caption(
        row.conversation, source.visibility, original, "image/png"
    )
    assert exact and exact.kind == "exact" and exact.text == "蓝色"
    [picture] = index.browse(None, 1)
    assert picture["text"] == "蓝色" and picture["origin"] == "direct"
    assert len(calls) == 1
    other = rig.add("other")
    assert await index.backfill_batch(rig.store, read, rig.allows, 1) == (True, True)
    query = image_bytes("purple", size=(2160, 3840))
    similar = await index.recall_similar_caption(
        row.conversation, source.visibility, query, "image/png", exclude_message_id=other.id
    )
    assert similar and similar.kind == "similar" and similar.text == "蓝色" and similar.score == 1
    assert [call.embedding_space for call in calls] == [None, None, "old"]
    longest = side or 3840
    size = (longest, longest * 9 // 16)
    for call, expected in zip(calls, (size, size, size[::-1]), strict=True):
        [data] = call.embedding_inputs
        assert isinstance(data, bytes)
        if side is None:
            assert data == (query if expected[1] > expected[0] else original)
        with Image.open(BytesIO(data)) as picture:
            picture.load()
            assert picture.size == expected
    assert archive.read(row, attachment) == (original, "image/png")


@pytest.mark.asyncio
async def test_repeated_index_and_ambiguous_search_skip_image_decoding(
    rig: ImageRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = rig.add("photo")
    await rig.index(row)
    rig.configure("old", "another")

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("No image decoding is needed without a pending model request")

    monkeypatch.setattr(inbox_images, "prepare_vision_image", unexpected)
    await rig.index(row)
    assert (
        await rig.images.recall_similar_caption(
            row.conversation, row.perception.visibility, PNG, "image/png"
        )
        is None
    )
    assert len(rig.calls) == 1


@pytest.mark.asyncio
async def test_damaged_static_picture_never_reaches_embedding(rig: ImageRig) -> None:
    row = rig.add("damaged")
    source = row.perception
    damaged = PNG[:16]
    await rig.images.index(source, source.attachments[0], damaged)
    assert (
        await rig.images.recall_similar_caption(
            row.conversation, source.visibility, damaged, "image/png"
        )
        is None
    )
    assert not rig.calls


@pytest.mark.asyncio
async def test_backfill_skips_mpo_and_indexes_next_picture(rig: ImageRig) -> None:
    unsupported = rig.add("mpo")
    rig.add("png")
    with (
        Image.new("RGB", (8, 8), "red") as first,
        Image.new("RGB", (8, 8), "blue") as second,
        BytesIO() as buffer,
    ):
        first.save(buffer, format="MPO", save_all=True, append_images=[second])
        mpo = buffer.getvalue()

    async def read(source: Perception, item: MediaReference) -> tuple[bytes, str]:
        if item.file_id == "file-mpo":
            return mpo, "image/jpeg"
        return await rig.read(source, item)

    assert await rig.images.backfill_batch(rig.store, read, rig.allows, 1) == (True, True)
    [retry] = retry_rows(rig.path)
    assert retry[:3] == (unsupported.id, "file-mpo", 1)
    assert len(rig.calls) == 1
    assert rig.vectors() == [(1, "file-png", "old")]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["index", "query"])
@pytest.mark.parametrize("change", ["revoke", "withdraw"])
async def test_ordinary_embedding_rechecks_source_after_resizing(
    rig: ImageRig, monkeypatch: pytest.MonkeyPatch, mode: str, change: str
) -> None:
    row = rig.add("source")
    main = get_ident()
    prepare = inbox_images.prepare_vision_image

    def resize(data: bytes, mime: str, side: int, *, threshold_mb: float) -> tuple[bytes, str]:
        assert get_ident() != main
        image = prepare(data, mime, side, threshold_mb=threshold_mb)
        if change == "revoke":
            rig.allowed = False
        else:
            rig.store.mark_recalled(row.conversation, "source")
        return image

    monkeypatch.setattr(inbox_images, "prepare_vision_image", resize)
    if mode == "index":
        await rig.index(row)
    else:
        await rig.images.recall_similar_caption(
            row.conversation,
            row.perception.visibility,
            PNG,
            "image/png",
            exclude_message_id=row.id,
        )
    assert not rig.calls


@pytest.mark.asyncio
async def test_applied_route_changes_rebuild_each_attachment_once(rig: ImageRig) -> None:
    def apply(names: list[str]) -> None:
        # Only prepare and apply route metadata. The image index uses rig.embed exclusively.
        config = ModelsConfig.model_validate(
            {
                "providers": [{"name": "fixture", "protocol": "openai", "max_retry": 0}],
                "models": [
                    {
                        "name": name,
                        "identifier": name,
                        "provider": "fixture",
                        "kind": "image_embedding",
                    }
                    for name in names
                ],
                "organs": {"image_embedding": {"models": names}},
            }
        )
        rig.runtime.apply(rig.runtime.prepare(config))

    apply(["first", "backup"])
    assert rig.store.add(image_message("room", "duplicate", "photo", "photo"))
    assert await rig.backfill() == (True, True)
    [original] = rig.vectors()
    assert original[2] == rig.runtime.embedding_spaces.image[0][1]
    apply(["new", "first"])
    assert await rig.backfill() == (False, False)
    assert rig.images.similar(original[0], 1) == []
    apply(["new"])
    assert await rig.backfill() == (True, True)
    assert rig.vectors() == [(original[0], "photo", rig.runtime.embedding_spaces.image[0][1])]
    assert len(rig.calls) == len(rig.reads) == 2
    assert not retry_rows(rig.path)


@pytest.mark.asyncio
async def test_on_demand_and_backfill_replace_stale_vectors_with_stable_ids(rig: ImageRig) -> None:
    first, second = rig.add("1"), rig.add("2")
    denied = rig.add("denied", "other")
    await rig.index(first)
    await rig.index(second)
    await rig.index(denied)
    assert rig.vectors() == [(1, "file-1", "old"), (2, "file-2", "old")]
    assert await rig.progress.read("image_embedding") == [
        IndexProgress("images", "complete", 1, 2, 2)
    ]
    rig.configure("new")
    assert await rig.progress.read("image_embedding") == [
        IndexProgress("images", "missing", 1, 0, 2)
    ]
    assert rig.images.similar(1, 2) is None and rig.images.browse(None, 2) == []
    await rig.index(first)
    assert rig.images.similar(1, 2) == []
    assert await rig.progress.read("image_embedding") == [
        IndexProgress("images", "partial", 1, 1, 2)
    ]
    assert await rig.backfill(1) == (True, True)
    assert rig.vectors() == [(1, "file-1", "new"), (2, "file-2", "new")]
    assert rig.reads == ["file-2"]
    assert await rig.progress.read("image_embedding") == [
        IndexProgress("images", "complete", 1, 2, 2)
    ]
    matches = rig.images.similar(1, 2)
    assert matches and matches[0]["id"] == 2 and matches[0]["score"] == pytest.approx(1.0)
    assert await rig.backfill() == (False, False)
    await rig.index(second)
    assert len(rig.calls) == 4


@pytest.mark.asyncio
async def test_secondary_route_and_opt_out_prevent_reindexing(rig: ImageRig) -> None:
    row = rig.add("first")
    await rig.index(row)
    rig.configure("primary", "old")
    assert rig.images.similar(1, 2) == []
    await rig.index(row)
    assert await rig.backfill() == (False, False)
    assert await rig.progress.read("image_embedding") == [
        IndexProgress("images", "missing", 1, 0, 1),
        IndexProgress("images", "complete", 2, 1, 1),
    ]
    rig.configure()
    assert not rig.images.enabled
    await rig.index(row)
    assert await rig.backfill() == (False, False)
    assert rig.images.similar(1, 2) is None
    rig.configure("new")
    rig.ready = False
    await rig.index(row)
    assert await rig.backfill() == (False, False)
    assert len(rig.calls) == 1 and not rig.reads


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["space", "cancel", "disable", "revoke", "withdraw", "replace"])
async def test_late_backfill_cannot_publish_or_defer_a_changed_source(
    rig: ImageRig, change: str
) -> None:
    row = rig.add("source")
    await rig.index(row)
    rig.configure("next")
    rig.started.clear()
    rig.pause.clear()
    work = asyncio.create_task(rig.backfill())
    await asyncio.wait_for(rig.started.wait(), timeout=5)
    if change == "space":
        rig.configure("final")
    elif change == "disable":
        rig.ready = False
    elif change == "revoke":
        rig.allowed = False
    elif change == "withdraw":
        rig.store.mark_recalled(row.conversation, "source")
    elif change == "replace":
        with write_transaction(rig.path, operation="test.replace") as db:
            db.execute("UPDATE inbox_messages SET attachments='[]' WHERE id=?", (row.id,))
    elif change == "cancel":
        work.cancel()
    rig.pause.set()
    if change == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await work
    else:
        assert await work == (False, False)
    assert rig.vectors() == [(1, "file-source", "old")]
    assert not retry_rows(rig.path)
    if change in ("space", "cancel"):
        assert await rig.backfill() == (True, True)
        assert rig.vectors()[0][2] == ("final" if change == "space" else "next")


@pytest.mark.asyncio
async def test_older_on_demand_completion_cannot_overwrite_fresh_result(rig: ImageRig) -> None:
    row = rig.add("photo")
    rig.pause.clear()
    original = rig.pause
    pending = asyncio.create_task(rig.index(row))
    await asyncio.wait_for(rig.started.wait(), timeout=5)
    rig.configure("new")
    rig.pause = asyncio.Event()
    rig.pause.set()
    await rig.index(row)
    original.set()
    await pending
    assert rig.vectors() == [(1, "file-photo", "new")]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [(), (0.0,), (float("inf"),), (float("nan"),)])
async def test_invalid_replacement_preserves_vector_and_respects_backoff(
    rig: ImageRig, invalid: tuple[float, ...]
) -> None:
    await rig.index(rig.add("old"))
    rig.configure("new")
    rig.response = invalid
    assert await rig.backfill() == (False, False)
    assert rig.vectors() == [(1, "file-old", "old")]
    assert len(retry_rows(rig.path)) == 1
    rig.response = (1.0, 0.0)
    assert await rig.backfill() == (False, False)
    assert len(rig.calls) == 2
    rig.clock.advance(timedelta(minutes=30))
    assert await rig.backfill() == (True, True)
    assert rig.vectors() == [(1, "file-old", "new")]
    assert not retry_rows(rig.path)
