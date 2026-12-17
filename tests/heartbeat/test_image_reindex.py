"""D401. Rebuild saved image vectors only when their space has left the active routes."""

import asyncio
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.core.embedding_progress import EmbeddingProgress, IndexProgress
from aureus.core.model_runtime import EmbeddingSpaces
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.organs import ModelsConfig, OrganRequest, OrganResponse
from tests.heartbeat.test_index_building import PNG, START, _runtime, image_message, retry_rows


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
