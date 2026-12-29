"""P8. Only byte-verified positions with matching embedding provenance may compare."""

import json
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from math import sqrt
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.heartbeat.image_vector_space import build_image_embedding_fingerprint
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage
from aureus.memory.image_occurrences import ImageWitness, invalidate_occurrence, occurrence_at
from aureus.memory.image_search import VisualCandidates
from aureus.organs import OrganRequest, OrganResponse
from aureus.organs.api_keys import KeyResolver
from aureus.organs.embedding_organ import EmbeddingOrgan, ImageEmbeddingRoute
from aureus.organs.model_config import IMAGE_EMBEDDING_DATA_URI, IMAGE_EMBEDDING_INPUT_KEY
from tests.heartbeat.image_memory_cases import ASKED, pixels
from tests.heartbeat.test_image_memory_source import (
    _DATA,
    _DIGEST,
    _GROUP,
    _PHOTO,
    _PRIVATE,
    _STICKER,
    message,
    save,
)
from tests.heartbeat.test_image_memory_work import archive_for, worker_for
from tests.organs.test_llm_adapter import image_embedding_route

pytestmark = pytest.mark.asyncio


def organ(home: Path, *, model: str = "vision", uri: bool = False) -> EmbeddingOrgan:
    return EmbeddingOrgan(
        "image_embedding",
        [
            image_embedding_route(
                identifier=model,
                extra_params={IMAGE_EMBEDDING_INPUT_KEY: IMAGE_EMBEDDING_DATA_URI} if uri else {},
            )
        ],
        KeyResolver(home / "empty-fixture"),
    )


class Rig:
    def __init__(self, home: Path) -> None:
        self.clock = ManualClock(ASKED)
        self.worker = worker_for(home, self.clock)
        self.archive = archive_for(self.worker)
        self.store = self.worker.source.store
        self.organ = organ(home)
        self.enabled = True
        self.vector = (1.0, 0.0)
        self.inputs: list[bytes | str] = []
        self.index = self.open()

    def open(self, *, side: int = 8, threshold: float = 0.0001) -> InboxImageIndex:
        index = InboxImageIndex(
            self.store.db_path,
            self.embed,
            lambda: self.enabled,
            spaces=lambda: self.organ.spaces(),
            routes=lambda: self.organ.image_routes(),
            clock=self.clock,
            image_max_side=side,
            image_compression_threshold_mb=threshold,
        )
        index.vector_space.source = self.worker.source
        return index

    async def embed(self, request: OrganRequest) -> OrganResponse:
        self.inputs.extend(request.embedding_inputs)
        [route] = self.organ.image_routes()
        return OrganResponse(
            "image_embedding",
            "",
            metadata={
                "embedding_space": route.space,
                "image_model": route.model,
                "image_protocol": route.protocol,
            },
            embeddings=(self.vector,),
        )

    async def add(
        self,
        key: str,
        score: float = 1.0,
        *,
        private: bool = False,
        indexed: bool = True,
        archive: bool = True,
        sticker: bool = False,
        dimensions: int = 2,
    ) -> tuple[InboxMessage, ImageWitness]:
        attachment = _STICKER if sticker else _PHOTO
        route = replace(_PRIVATE if private else _GROUP, message_id=key)
        row = save(self.store, message(attachment, route=route))
        data = pixels(key.split("#")[0])
        if sticker:
            note = InboxImageNote("emoji_catalog", sha256(data).hexdigest(), exact_emoji=True)
            assert self.store.save_image_note(row.id, row.perception, 0, note)
        elif archive:
            self.archive.save(row, attachment, data, "image/png")
        await self.worker.run_slice()
        if indexed:
            self.vector = (score, sqrt(1 - score**2), *((0.0,) * (dimensions - 2)))
            await self.index.index(row.perception, attachment, data)
        return row, self.witness(row)

    def witness(self, row: InboxMessage, position: int = 0) -> ImageWitness:
        value = self.worker.source.capture(row, position, "attachment", purpose="recall")
        assert value
        return value

    def search(
        self,
        witness: ImageWitness,
        *,
        limit: int = 3,
        threshold: float = 0.8,
        eligible: Callable[[str, float], bool] = lambda *_: True,
        cancelled: Callable[[], bool] = lambda: False,
        allows: Callable[[str, str], bool] = lambda *_: True,
    ) -> VisualCandidates:
        before = len(self.inputs)
        with self.store.read_connection() as conn:
            result = self.index.visual_candidates(
                conn, witness, limit, threshold, eligible, cancelled, allows
            )
        assert len(self.inputs) == before
        return result


async def test_original_bound_before_resize_and_legacy_reopen(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    row, query = await rig.add("original", archive=False)
    assert query.digest is None and len(rig.inputs) == 1 and rig.inputs[0] != _DATA
    with rig.store.read_connection() as conn:
        assert rig.index.ready_digest(conn, query) == _DIGEST
        saved = conn.execute("SELECT * FROM inbox_image_vector_meta").fetchone()
        assert saved["digest"] == _DIGEST
        assert saved["fingerprint"] == "sha256:" + sha256(saved["metadata"].encode()).hexdigest()
    assert rig.search(query).status == "ready"
    rig.enabled = False
    assert rig.search(query).status == "unavailable"
    with rig.store.read_connection() as conn:
        assert rig.index.ready_digest(conn, query) == _DIGEST
    rig.enabled = True
    rig.index = rig.open(side=7)
    assert rig.search(query).status == "stale"
    rig.index = rig.open(threshold=0.05)
    assert rig.search(query).status == "stale"
    rig.index = rig.open()
    assert rig.search(query).status == "ready"
    rig.organ = organ(tmp_path, uri=True)
    assert rig.search(query).status == "stale"
    await rig.index.index(row.perception, _PHOTO, _DATA)
    assert len(rig.inputs) == 1
    rig.organ = organ(tmp_path, model="other")
    assert rig.search(query).status == "stale"
    await rig.index.index(row.perception, _PHOTO, _DATA)
    assert rig.search(query).status == "ready" and len(rig.inputs) == 2
    with rig.store.write_tx("test.legacy") as conn:
        new = conn.execute("SELECT * FROM inbox_image_vector_meta").fetchone()
        assert new["vector_id"] == saved["vector_id"]
        assert new["fingerprint"] != saved["fingerprint"]
        conn.execute("DELETE FROM inbox_image_vector_meta")
    rig.index = rig.open()
    await rig.index.index(row.perception, _PHOTO, _DATA)
    assert rig.search(query).status == "stale" and len(rig.inputs) == 2
    with rig.store.read_connection() as conn:
        assert not rig.index.ready_digest(conn, query)


async def test_eligible_heap_and_current_source_revocation(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _, query = await rig.add("query", archive=False)
    _, private = await rig.add("private", private=True)
    _, rejected = await rig.add("rejected")
    _, boundary = await rig.add("boundary", 0.8)
    _, alias = await rig.add("boundary#2", 0.8)
    top, equal = await rig.add("different")
    await rig.add("wrong-size", dimensions=3)
    await rig.add("below", 0.799)
    await rig.add("sticker", sticker=True)
    assert boundary.digest == alias.digest
    checked = []

    def eligible(key: str, score: float) -> bool:
        checked.append((key, score))
        return key != rejected.digest

    def allows(owner: str, _: str) -> bool:
        return owner != private.location.owner_key

    result = rig.search(query, limit=2, eligible=eligible, allows=allows)
    assert result.status == "ready" and result.peak == 2
    assert result.scores == ((equal.digest, 1.0), (boundary.digest, 0.8))
    assert checked == [(rejected.digest, 1.0), (boundary.digest, 0.8), (equal.digest, 1.0)]
    assert rig.search(query, allows=lambda *_: False).status == "stale"
    rig.store.mark_recalled(top.conversation, equal.message_id)
    with rig.store.write_tx("test.disable") as conn:
        for w in (boundary, alias):
            ref = occurrence_at(conn, w.location)
            assert ref
            invalidate_occurrence(conn, ref)
    assert not rig.search(query, eligible=eligible, allows=allows).scores
    assert rig.search(equal).status == "stale"
    assert rig.search(query, cancelled=lambda: True).status == "cancelled"


async def test_same_bytes_requires_eligible_compatible_original(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _, query = await rig.add("missing", indexed=False)
    assert rig.search(query).status == "unavailable"
    _, other = await rig.add("missing#other", private=True)
    _, neighbor = await rig.add("neighbor", 0.72)
    result = rig.search(query, threshold=0.72)
    assert result.scores == ((neighbor.digest, 0.72),)
    assert neighbor.digest
    with rig.store.read_connection() as conn:
        args = conn, query, neighbor.digest, result.revisions[0]
        assert rig.index.visual_current(*args, lambda *_: True)
        assert not rig.index.visual_current(
            *args, lambda owner, _: owner != other.location.owner_key
        )
    assert (
        rig.search(query, allows=lambda owner, _: owner != other.location.owner_key).status
        == "unavailable"
    )
    _, sticker = await rig.add("missing#sticker", sticker=True)
    assert not rig.search(sticker).scores
    with rig.store.write_tx("test.retention") as conn:
        identifiers = json.dumps([int(other.location.row_id)])
        assert rig.index.retention_vectors(conn, identifiers, remove=True) == 1
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    assert rig.search(query).status == "stale"


async def test_dispatch_rechecks_the_selected_pair_only(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _, query = await rig.add("original", archive=False)
    row, hit = await rig.add("candidate")
    assert hit.digest
    result = rig.search(query)
    assert result.scores == ((hit.digest, 1.0),)
    digest = hit.digest

    def current() -> bool:
        with rig.store.read_connection() as conn:
            return rig.index.visual_current(
                conn, query, digest, result.revisions[0], lambda *_: True
            )

    assert current()
    rig.organ = organ(tmp_path, uri=True)
    assert not current()
    rig.organ = organ(tmp_path)
    assert current()
    with rig.store.write_tx("test.replaced") as conn:
        conn.execute("UPDATE inbox_image_vectors SET vector='[0,1]' WHERE message_id=?", (row.id,))
    assert not current()
    assert not rig.search(query).scores


async def test_pending_digest_cannot_override_a_newer_receipt(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    row, query = await rig.add("original", archive=False)
    assert rig.search(query).status == "ready"
    rig.archive.save(row, _PHOTO, pixels("changed"), "image/png")
    with rig.store.read_connection() as conn:
        assert rig.index.ready_digest(conn, query) is None
    assert rig.search(query).status == "stale"


async def test_pages_are_bounded_and_interruptible(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _, query = await rig.add("query", archive=False)
    for i in range(36):
        await rig.add(str(i), 0.8 + 0.005 * i)
    result = rig.search(query, limit=2)
    assert result.peak == 2 and result.scanned == 36
    assert result.scores[0][0] == sha256(pixels("35")).hexdigest()
    assert result.scores[1][0] == sha256(pixels("34")).hexdigest()
    visits = 0

    def cancel() -> bool:
        nonlocal visits
        visits += 1
        return visits >= 15

    result = rig.search(query, cancelled=cancel)
    assert result.status == "cancelled" and 1 <= result.scanned < 15
    assert not result.scores


async def test_reference_serialization_and_space_lookup_indexes(tmp_path: Path) -> None:
    route = ImageEmbeddingRoute("fixture", " 测试模型 ", "p1")
    assert build_image_embedding_fingerprint(route, 3, "identity_v1", sticker=False)[0] == (
        "sha256:f15708e2cd2fc903295ba4d7494c30cecc2114e93488b1416acc6e4ce0c2e933"
    )
    rig = Rig(tmp_path)
    with rig.store.read_connection() as conn:
        for field, index in (
            ("digest", "ix_inbox_vector_digest"),
            ("fingerprint", "ix_inbox_vector_space"),
        ):
            plan = conn.execute(
                f"EXPLAIN QUERY PLAN SELECT * FROM inbox_image_vector_meta WHERE {field}=?",
                ("fixture",),
            )
            assert any(index in row[3] and "SEARCH" in row[3] for row in plan)


@pytest.mark.parametrize("value", ["[]", "[0,0]", "[1]", "[1e309,0]", "[false, 1]", "[0,1]"])
async def test_invalid_or_substituted_vector_is_stale(tmp_path: Path, value: str) -> None:
    rig = Rig(tmp_path)
    _, query = await rig.add("query")
    with rig.store.write_tx("test.corrupt") as conn:
        conn.execute("UPDATE inbox_image_vectors SET vector=?", (value,))
    assert rig.search(query).status == "stale"
    with rig.store.read_connection() as conn:
        assert not rig.index.ready_digest(conn, query)


async def test_call_provenance_uses_actual_route_and_protocol(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["model"])
        if len(calls) == 1:
            return httpx.Response(400, json={"error": {"message": "fixture"}})
        assert body["input"][0].startswith("data:image/")
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [3.0, 4.0]}]})

    provider = EmbeddingOrgan(
        "image_embedding",
        [
            image_embedding_route(identifier="failed", base_url="https://failed.invalid"),
            image_embedding_route(
                identifier="fallback",
                base_url="https://fallback.invalid",
                extra_params={IMAGE_EMBEDDING_INPUT_KEY: IMAGE_EMBEDDING_DATA_URI},
            ),
        ],
        KeyResolver(tmp_path / "empty-fixture"),
        transport=httpx.MockTransport(respond),
        clock=rig.clock,
    )
    index = InboxImageIndex(
        rig.store.db_path,
        provider.process,
        lambda: True,
        spaces=provider.spaces,
        routes=provider.image_routes,
        clock=rig.clock,
    )
    assert not calls
    row = save(rig.store, message(_PHOTO, _PHOTO))
    await index.index(row.perception, _PHOTO, _DATA)
    assert calls == ["failed", "fallback"]
    index.vector_space.source = rig.worker.source
    with rig.store.read_connection() as conn:
        value = conn.execute("SELECT * FROM inbox_image_vector_meta").fetchone()
        assert value and "fallback" not in value["metadata"] and "https" not in value["metadata"]
        fingerprint, metadata = build_image_embedding_fingerprint(
            provider.image_routes()[1],
            2,
            json.loads(value["metadata"])["preprocess_version"],
            sticker=False,
        )
        assert (value["fingerprint"], value["metadata"]) == (fingerprint, metadata)
        assert all(index.ready_digest(conn, rig.witness(row, i)) == _DIGEST for i in (0, 1))
    assert calls == ["failed", "fallback"]
