"""Exercise P13 through the real archive, install, search and maintenance boundaries.

Adapted from A_Memorix 2.0.0, core/image/runtime.py import_records and
release_installation (AGPL-3.0). All images and embeddings are synthetic.
See THIRD_PARTY.md.
"""

import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from sqlite3 import Connection
from typing import Any

import pytest
from PIL import Image

from aureus.common import AureusPaths, ManualClock, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.core import migrations
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_recall import ImageRecall
from aureus.heartbeat.image_vector_space import InboxVectorSpace
from aureus.heartbeat.inbox_queries import ConversationKey
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.memory import MemoryIndex, MemorySource
from aureus.memory.bundle_format import MemoryBundleError, bundle_digest, load_bundle, write_bundle
from aureus.memory.bundle_images import canonical_image_semantics
from aureus.memory.image_imports import imported_current
from aureus.memory.image_maintenance import ChangeConfirmation, ImageMaintenance, ImageSelection
from aureus.memory.image_occurrences import OccurrenceRef, get_occurrence
from aureus.memory.image_search import (
    ImageQuery,
    ImageSearchContext,
    ImageSearchLimits,
    current_hit,
    search_images,
)
from aureus.memory.image_targets import LinkAccess
from aureus.memory.image_work import claim, current, enqueue
from aureus.organs.embedding_organ import ImageEmbeddingRoute
from aureus.timeline import TimelineDatabase
from tests.memory.test_bundle_interop import NOW, _make_bundle, _npz, _png

ROUTE = ImageEmbeddingRoute("a" * 64, "b" * 64, "c" * 64)
LIMITS = ImageSearchLimits()
type Library = tuple[MemoryIndex, Connection, InboxVectorSpace, ImageMemorySource]


def _bundle(
    name: str,
    *,
    mutation: str = "",
    png: bytes | None = None,
    only: bool = False,
    values: tuple[float, float] = (1.0, 0.0),
) -> BytesIO:
    bundle = load_bundle(_make_bundle(name, png or _png()))
    images = bundle.images
    assert images
    images["occurrences"][0].update(
        occurred_at=1735799999.0, component_path="forward/opaque", sender_id="unknown"
    )
    images["observations"][0].update(
        created_at=1735800000.0,
        confirm_status="unconfirmed",
        evidence_json='{"reporter":"other"}',
        supersedes_id="old",
        source_kind="model_description",
    )
    images["observations"].append(
        {
            "occurrence_id": "occ",
            "observation_id": "old",
            "text": "旧版山谷",
            "superseded_by": "obs",
            "created_at": 1735799999.9,
        }
    )
    images["links"][0].update(
        observation_id="obs",
        link_kind="evidence",
        created_at=1735800010.0,
        evidence_json='{"reporter":"second"}',
    )
    if only:
        bundle.knowledge["docs"] = []
        images["links"] = []
    binaries = {k: v for k, v in bundle.binary_members.items() if k.startswith("images/")}
    metadata = json.loads(
        InboxVectorSpace(lambda: (ROUTE,), 16, 0.1)._signature(ROUTE, 2, False)[1]
    )
    if mutation == "cycle":
        images["observations"][0]["superseded_by"] = "old"
    elif mutation == "missing":
        images["links"][0]["target_id"] = "outside"
    elif mutation == "badtime":
        images["occurrences"][0]["occurred_at"] = "not a timestamp"
    elif mutation == "id":
        images["observations"][0]["observation_id"] = "broken\0id"
    elif mutation == "unknown":
        del metadata["request_protocol_hash"]
    elif mutation in ("dimension", "modality", "normalization", "model"):
        metadata[mutation] = 3 if mutation == "dimension" else "wrong"
    images["fingerprint"] = metadata
    binaries["vectors/images.npz"] = _npz("foreign" if mutation == "unbound" else "asset", values)
    digest = bundle_digest(
        {"knowledge": bundle.knowledge, "state": None, "images": canonical_image_semantics(images)}
    )
    manifest = bundle.manifest | {
        "components": ["knowledge.json", "images.json", *binaries],
        "content_digest": digest,
    }
    result = BytesIO()
    write_bundle(replace(bundle, digest=digest, manifest=manifest, binary_members=binaries), result)
    return result


@pytest.fixture
def library(tmp_path: Path) -> Iterator[Library]:
    paths, clock = AureusPaths(tmp_path), ManualClock(NOW)
    migrations.prepare_database(paths, clock)
    file = paths.database_file
    timeline = TimelineDatabase(file, clock)
    timeline.open()
    store = InboxStore(file, clock)
    source = ImageMemorySource(store, lambda _: True, lambda _: True)
    space = InboxVectorSpace(lambda: (ROUTE,), 16, 0.1)
    space.source = source
    index = MemoryIndex(file, timeline, clock)
    index.image_vector_compatible = space.compatible
    index.open()
    try:
        with closing(open_connection(file)) as db:
            yield index, db, space, source
    finally:
        index.close()
        timeline.close()


def _context(db: Connection, source: ImageMemorySource) -> ImageSearchContext:
    return ImageSearchContext(
        db,
        LinkAccess(
            lambda _: True,
            lambda *_: True,
            lambda conn, w: source.current(w, "recall", connection=conn),
            NOW,
        ),
        lambda *_: True,
        lambda *_: False,
        lambda _: False,
    )


def _ref(db: Connection, installation: str) -> OccurrenceRef:
    key = db.execute(
        "SELECT id FROM memory_image_occurrences WHERE owner_key=?", ("package:" + installation,)
    ).fetchone()
    assert key
    ref = get_occurrence(db, key[0])
    assert ref
    return ref


def test_closed_package_round_trip(library: Library) -> None:
    index, db, _, source = library
    left, right = _bundle("first"), _bundle("second", only=True)
    assert index.preview_bundle(left)["components"][-1]["ready"] == 1
    installed = index.install_bundle(left, "merge")
    assert installed["image_unresolved"] == 0 and installed["image_vectors_installed"] == 1
    owner = installed["installation_id"]
    assert index.install_bundle(left, "merge")["already_installed"]
    sibling = index.install_bundle(right, "merge")["installation_id"]
    assert db.execute("SELECT count(*) FROM memory_bundle_images").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM memory_bundle_image_owners").fetchone()[0] == 2
    assert db.execute("SELECT count(*) FROM memory_image_occurrences").fetchone()[0] == 2
    assert db.execute("SELECT count(*) FROM memory_image_links").fetchone()[0] == 1
    ref, shared = _ref(db, owner), _ref(db, sibling)
    assert ref.witness.digest == shared.witness.digest == sha256(_png()).hexdigest()
    assert ref.witness.location.path == "forward/opaque"
    assert "never-publish" not in ref.witness.encode()
    assert source.original(ref.witness) == _png()
    assert not source.current(ref.witness, "delivery")
    assert source.current(ref.witness, "learning")
    assert db.execute("""SELECT 1 FROM memory_image_observations a JOIN memory_image_observations b
           ON a.superseded_by=b.id WHERE a.state='superseded' AND b.state='active'
             AND a.text='旧版山谷' AND b.text='合成冰川图片'""").fetchone()
    ctx = _context(db, source)
    query = ImageQuery(mode="by_text", text="冰川图片")
    (hit,) = search_images(query, ctx, LIMITS).hits
    assert not search_images(query, replace(ctx, allows=lambda *_: False), LIMITS).hits
    assert not search_images(replace(query, text="旧版山谷"), ctx, LIMITS).hits
    assert current_hit(hit, ctx)
    entry = next(item for item in hit.encounters if item.ref == ref)
    (note,) = entry.observations
    assert note.reporter == "other" and note.confirmation == "unconfirmed"
    assert note.observed_at and note.observed_at.timestamp() == 1735800000
    target = entry.targets[0].target
    assert entry.targets[0].reporter == "second"
    assert entry.targets[0].observed_at and entry.targets[0].observed_at.timestamp() == 1735800010
    assert target.kind == "summary" and MemorySource.decode(target.identifier).table == "paragraphs"
    by_target = ImageQuery(mode="by_memory", target=target)
    assert search_images(by_target, ctx, LIMITS).hits[0].encounters[0].ref == ref
    index.summary_scope_allowed = lambda _: True
    index.summary_evidence = lambda *_: True
    recall = ImageRecall(source, MemoryConfig(), index, ManualClock(NOW))
    room = ConversationKey("qq", "local", "group", "room").language_scope_key()
    private = recall._context(db, WEB_PRIVATE_SCOPE, lambda: False)
    group = recall._context(db, (room, "group"), lambda: False)
    assert private and search_images(by_target, private, LIMITS).hits
    assert group and not search_images(by_target, group, LIMITS).hits
    assert not search_images(query, group, LIMITS).hits
    with db:
        db.execute("BEGIN")
        enqueue(db, "stale-test", ref.witness, "acquire", NOW, ref=ref)
        leased = claim(db, NOW)
        assert leased and current(db, leased[0], NOW)
    assert index.set_bundle_installed(owner, False)
    assert not imported_current(db, ref.witness) and not current_hit(hit, ctx)
    assert not current(db, leased[0], NOW)
    assert not search_images(by_target, ctx, LIMITS).hits
    assert imported_current(db, shared.witness)
    assert (
        db.execute(
            "SELECT count(*) FROM memory_knowledge_vectors WHERE item_kind='image'"
        ).fetchone()[0]
        == 1
    )
    assert source.original(ref.witness) is None and source.original(shared.witness) == _png()
    assert index.set_bundle_installed(owner, True)
    assert not current(db, leased[0], NOW) and not current_hit(hit, ctx)
    assert _ref(db, owner).revision > ref.revision
    assert search_images(by_target, ctx, LIMITS).hits
    output = BytesIO()
    assert index.export_bundle(owner, output)
    assert load_bundle(output).images == load_bundle(left).images
    index.close()
    index.open()
    assert index.install_bundle(output, "merge")["already_installed"]
    assert (
        db.execute(
            "SELECT count(*) FROM memory_knowledge_vectors WHERE item_kind='image'"
        ).fetchone()[0]
        == 2
    )


@pytest.mark.parametrize("mutation", ["badtime", "id", "cycle", "missing", "unbound"])
def test_broken_closure_cannot_publish(library: Library, mutation: str) -> None:
    index, db, _, _ = library
    with pytest.raises(MemoryBundleError):
        index.preview_bundle(_bundle("invalid", mutation=mutation))
    with pytest.raises(MemoryBundleError):
        index.install_bundle(_bundle("invalid", mutation=mutation), "merge")
    for table in (
        "memory_bundles",
        "memory_history",
        "memory_image_occurrences",
        "memory_image_links",
        "memory_bundle_images",
        "memory_knowledge_vectors",
    ):
        assert not db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_transaction_rolls_back_publication(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aureus.memory.bundle_image_vectors import PreparedVectors

    index, db, _, _ = library
    original = PreparedVectors.publish

    def stop(self: PreparedVectors, *args: Any) -> None:
        assert original(self, *args) == 1
        raise RuntimeError("abort after projection")

    monkeypatch.setattr(PreparedVectors, "publish", stop)
    with pytest.raises(RuntimeError, match="abort after projection"):
        index.install_bundle(_bundle("rollback"), "merge")
    for table in (
        "memory_bundles",
        "memory_bundle_image_owners",
        "memory_image_fts",
        "memory_image_links",
        "memory_image_observations",
        "memory_image_occurrences",
        "memory_knowledge_vectors",
        "memory_history",
    ):
        assert not db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_uninstall_retains_user_decisions(library: Library) -> None:
    index, db, _, source = library
    owner = index.install_bundle(_bundle("edits"), "merge")["installation_id"]
    ref = _ref(db, owner)
    ctx = _context(db, source)
    edit = ImageMaintenance(
        db,
        replace(ctx.access, current=lambda c, w: imported_current(c, w, management=True)),
        "local",
        caption_current=lambda *_: False,
    )
    selection = ImageSelection("occurrence", (ref.id,))
    with db:
        db.execute("BEGIN")
        note = db.execute(
            "SELECT id FROM memory_image_observations WHERE text='合成冰川图片'"
        ).fetchone()[0]
        edit.edit_observation(ref.id, "校订说明", edit.revision(ref.id), correction=note)
        preview = edit.preview_change(selection, "disable")
        edit.apply_change(
            selection,
            "disable",
            preview.revision,
            ChangeConfirmation(preview.reference, preview.counts),
        )
    assert index.set_bundle_installed(owner, False) and index.set_bundle_installed(owner, True)
    assert _ref(db, owner).state == "disabled"
    with db:
        db.execute("BEGIN")
        preview = edit.preview_change(selection, "restore")
        edit.apply_change(
            selection,
            "restore",
            preview.revision,
            ChangeConfirmation(preview.reference, preview.counts),
        )
    assert search_images(ImageQuery("by_text", text="校订说明"), ctx, LIMITS).hits
    assert not search_images(ImageQuery("by_text", text="冰川图片"), ctx, LIMITS).hits
    with db:
        db.execute("BEGIN")
        preview = edit.preview_change(selection, "remove")
        edit.apply_change(
            selection,
            "remove",
            preview.revision,
            ChangeConfirmation(preview.reference, preview.counts, True),
        )
    assert index.set_bundle_installed(owner, False) and index.set_bundle_installed(owner, True)
    assert not get_occurrence(db, ref.id) and not source.current(ref.witness, "recall")
    assert index.read_bundle_image(ref.witness.digest or "") == (_png(), "image/png")


def test_complete_fingerprint_and_vector_witness(library: Library) -> None:
    index, db, space, _ = library
    left = index.install_bundle(_bundle("query"), "merge")["installation_id"]
    png = BytesIO()
    Image.new("RGB", (3, 2), "blue").save(png, "PNG")
    right = index.install_bundle(_bundle("match", png=png.getvalue()), "merge")["installation_id"]
    query = _ref(db, left).witness
    digest = sha256(png.getvalue()).hexdigest()
    for mutation in ("model", "normalization", "dimension", "unknown", "modality", "unit"):
        values = (0.0, 2.0) if mutation == "unit" else (1.0, 0.0)
        report = index.install_bundle(_bundle(mutation, mutation=mutation, values=values), "merge")
        assert report["image_vectors_installed"] == 0 and report["components"][-1]["stale"] == 1
    with pytest.raises(MemoryBundleError):
        index.install_bundle(_bundle("infinite", values=(float("inf"), 0.0)), "merge")
    assert (
        db.execute(
            "SELECT count(*) FROM memory_knowledge_vectors WHERE item_kind='image'"
        ).fetchone()[0]
        == 2
    )
    assert not db.execute("SELECT 1 FROM memory_image_work").fetchone()
    result = space.visual_candidates(
        db, query, 2, 0.9, lambda *_: True, lambda: False, lambda *_: True
    )
    assert result.scores == ((digest, 1.0),)
    (revision,) = result.revisions
    assert space.visual_current(db, query, digest, revision, lambda *_: True)
    assert not space.visual_current(
        db, query, digest, revision, lambda owner, _: owner != "package:" + right
    )
    assert index.set_bundle_installed(right, False)
    assert not space.visual_current(db, query, digest, revision, lambda *_: True)
    assert index.set_bundle_installed(right, True)
    assert not space.visual_current(db, query, digest, revision, lambda *_: True)
