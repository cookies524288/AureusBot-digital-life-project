"""T8. Operator decisions apply only to reviewed, currently authorized original generations."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
from sqlite3 import Connection

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core import migrations
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.image_tool_handles import ImageHandles
from aureus.heartbeat.inbox_captions import OriginalDigest
from aureus.memory import image_work
from aureus.memory.history import MemorySource
from aureus.memory.image_acquisition import revoke_acquisition
from aureus.memory.image_links import publish_action, reconcile_links, targets_for_occurrences
from aureus.memory.image_maintenance import (
    ChangeAction,
    ChangeConfirmation,
    ChangeReceipt,
    ImageMaintenance,
    ImageSelection,
    purge_occurrence,
)
from aureus.memory.image_observations import add_observation, observe_action
from aureus.memory.image_occurrences import (
    ImageExcludedError,
    ImageLocation,
    OccurrenceRef,
    StaleOccurrenceError,
    get_occurrence,
    image_excluded,
    occurrence_at,
    record_occurrence,
    resolve_asset,
)
from aureus.memory.image_search import ImageQuery, current_hit, search_images
from aureus.memory.image_targets import ImageTarget, LinkAccess
from tests.heartbeat.image_memory_cases import ASKED
from tests.heartbeat.test_image_memory_source import _DATA, _DIGEST, _PHOTO, message, save
from tests.heartbeat.test_image_memory_work import _A, _B, archive_for, visible_text, worker_for
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_image_links import _access, _publish
from tests.memory.test_image_links import worker as worker
from tests.memory.test_image_search import LIMITS, _context, _picture, _scores
from tests.memory.test_image_work import NOW, ORIGINAL, _acquire, _caption, _hits
from tests.memory.test_image_work import db as db


def _maintenance(conn: Connection, role: str = "operator") -> ImageMaintenance:
    access = LinkAccess(lambda scope: scope[1] != "private", lambda *_: True, lambda *_: True, NOW)
    return ImageMaintenance(conn, access, role, caption_current=lambda *_: True)


def _change(
    service: ImageMaintenance, selection: ImageSelection, action: ChangeAction
) -> ChangeReceipt:
    preview = service.preview_change(selection, action)
    confirmation = ChangeConfirmation(preview.reference, preview.counts, action == "remove")
    receipt = service.apply_change(selection, action, preview.revision, confirmation)
    assert preview.counts == receipt.counts and preview.details == receipt.details
    assert preview.revision != receipt.revision
    return receipt


def _copies(conn: Connection, ref: OccurrenceRef) -> str:
    key = MemorySource("aureus", "memory", "image_occurrences", (ref.id,)).encode()
    conn.execute("INSERT INTO memory_reinforcement VALUES ('history',?,1,0,0,0)", (key,))
    conn.execute(
        "INSERT INTO memory_knowledge_vectors VALUES ('space','image',?,'version',?,0)",
        (key, b"vector"),
    )
    return key


def test_owner_isolation_and_removal(tmp_path: Path) -> None:
    home = AureusPaths(tmp_path / "image-home")
    home.data_dir.mkdir(parents=True)
    migrations.prepare_database(home, ManualClock(NOW))
    with closing(open_connection(home.database_file)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        w = _picture(1, "shared")
        first = _acquire(conn, w)
        second = record_occurrence(conn, _picture(2, "shared"), NOW)
        private = replace(_picture(3, "shared"), visibility="private")
        hidden = record_occurrence(
            conn, replace(private, location=replace(private.location, owner_key="private")), NOW
        )
        assert _caption(conn, first, w, "绿色漫画书")
        (late,) = image_work.claim(conn, NOW, stage="compensate")
        assert image_work.current(conn, late, NOW)
        assert add_observation(
            conn, second, "manual", "confirmed", "user", "1", NOW, text="透明水杯"
        )
        assert add_observation(
            conn, hidden, "manual", "confirmed", "user", "1", NOW, text="私人图片"
        )
        key = _copies(conn, first)
        other = _copies(conn, second)
        conn.execute("INSERT INTO memory_reinforcement VALUES ('fact',?,1,0,0,0)", (key,))
        conn.execute("""INSERT INTO memory_image_history_jobs
            (job_key,reference,tier,selection,limits,state,created_at,updated_at)
            VALUES ('job','reference',1,'{}','{}','paused',0,0)""")
        for position, ref in enumerate((first, second)):
            conn.execute(
                """INSERT INTO memory_image_history_positions
                (job_key,position,location_key,witness,stage) VALUES ('job',?,?,?,'acquire')""",
                (position, ref.witness.location.key, ref.witness.encode()),
            )
        conn.execute(
            """INSERT INTO memory_image_pending_links
            VALUES (?,?,'fact','5','support','assertion','revision')""",
            (w.location.key, w.source_revision),
        )
        service = _maintenance(conn)
        selection = ImageSelection("occurrence", (first.id,))
        ctx = _context(conn)
        query = ImageQuery(mode="by_text", text="漫画书")
        [hit] = search_images(query, ctx, LIMITS).hits
        assert current_hit(hit, ctx)
        handles = ImageHandles()
        handle = handles.new_target(ImageTarget("fact", "1"), hit)
        before = conn.total_changes
        preview = service.preview_change(selection, "remove")
        assert conn.total_changes == before
        counts = preview.counts
        assert counts.surviving_occurrences == counts.surviving_owners == 1
        assert counts.work == 3 and counts.exclusions == counts.pending_links == counts.history == 1
        assert counts.observations == counts.reinforcement == counts.vectors == 1
        assert preview.details.owner_kinds == ("inbox",)
        with pytest.raises(LookupError):
            service.preview_change(
                ImageSelection("asset_selection", (second.id, hidden.id)), "remove"
            )
        approved = ChangeConfirmation(preview.reference, counts, True)
        for changed in (
            replace(approved, destructive=False),
            replace(approved, reference="other"),
            replace(approved, counts=replace(counts, work=0)),
        ):
            with pytest.raises(StaleOccurrenceError):
                service.apply_change(selection, "remove", preview.revision, changed)
        with pytest.raises(StaleOccurrenceError):
            _maintenance(conn, "different").apply_change(
                selection, "remove", preview.revision, approved
            )
        with pytest.raises(StaleOccurrenceError):
            service.apply_change(
                ImageSelection("occurrence", (second.id,)), "remove", preview.revision, approved
            )
        assert conn.total_changes == before
        revoke_acquisition(conn, w.location.owner_key)
        with pytest.raises(StaleOccurrenceError):
            service.apply_change(selection, "remove", preview.revision, approved)
        assert get_occurrence(conn, first.id) == first
        receipt = _change(service, selection, "remove")
        assert receipt.counts == counts
        assert get_occurrence(conn, first.id) is None
        assert (
            get_occurrence(conn, second.id) == second and get_occurrence(conn, hidden.id) == hidden
        )
        cached = handles.targets[handle][1]
        assert (
            cached == hit
            and not current_hit(hit, ctx)
            and not search_images(query, ctx, LIMITS).hits
        )
        assert not image_work.current(conn, late, NOW)
        assert (
            image_work.settle(conn, late, image_work.Outcome("done"), NOW).reason == "lease_changed"
        )
        assert not _caption(conn, first, w, "新版本")
        assert not _hits(conn, "漫画") and _hits(conn, "水杯") and _hits(conn, "私人")
        assert not conn.execute("SELECT 1 FROM memory_image_work").fetchone()
        assert not conn.execute("SELECT 1 FROM memory_image_pending_links").fetchone()
        assert [
            r[0] for r in conn.execute("SELECT position FROM memory_image_history_positions")
        ] == [1]
        assert [r[0] for r in conn.execute("SELECT item_key FROM memory_knowledge_vectors")] == [
            other
        ]
        assert {
            tuple(r) for r in conn.execute("SELECT item_kind,item_key FROM memory_reinforcement")
        } == {("history", other), ("fact", key)}
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    with closing(open_connection(home.database_file)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        replay = replace(w, grant_revision="restarted", digest=None)
        assert image_excluded(conn, replay)
        with pytest.raises(ImageExcludedError):
            record_occurrence(conn, replay, NOW)
        with pytest.raises(ImageExcludedError):
            image_work.enqueue(conn, "new", replay, "acquire", NOW)
        assert record_occurrence(conn, _picture(4, "shared"), NOW).state == "active"


def test_edit_disable_and_restore(db: Connection) -> None:
    service = _maintenance(db)
    ref = _acquire(db, ORIGINAL)
    note = _caption(db, ref, ORIGINAL, "绿色漫画书")
    assert note
    (late,) = image_work.claim(db, NOW, stage="compensate")
    ctx = _context(db)
    [cached] = search_images(ImageQuery(mode="by_text", text="漫画书"), ctx, LIMITS).hits
    revision = service.revision(ref.id)
    correction = service.edit_observation(ref.id, "  蓝色笔记本 ", revision, correction=note)
    assert not image_work.current(db, late, NOW)
    assert not current_hit(cached, ctx)
    assert not _hits(db, "漫画") and _hits(db, "笔记") == [correction]
    assert db.execute(
        "SELECT text,state,superseded_by FROM memory_image_observations ORDER BY id"
    ).fetchall() == [("绿色漫画书", "superseded", correction), ("蓝色笔记本", "active", None)]
    with pytest.raises(StaleOccurrenceError):
        service.edit_observation(ref.id, "错误修正", revision, correction=note)
    annotation = service.edit_observation(ref.id, "封面透明", service.revision(ref.id))
    child = ImageSelection("observation", (correction,))
    _change(service, child, "disable")
    assert not _hits(db, "笔记") and _hits(db, "封面") == [annotation]
    assert _caption(db, ref, ORIGINAL, "迟到的说明") is None
    whole = ImageSelection("occurrence", (ref.id,))
    _change(service, whole, "disable")
    assert not _hits(db, "封面")
    assert not image_work.load_acquisition(db, ORIGINAL)
    with pytest.raises(StaleOccurrenceError):
        _change(service, child, "restore")
    _change(service, whole, "restore")
    assert not _hits(db, "笔记") and _hits(db, "封面") == [annotation]
    _change(service, child, "restore")
    assert _hits(db, "笔记") == [correction]
    assert not _hits(db, "漫画")
    assert _change(service, whole, "remove").counts.observations == 3
    assert not _hits(db, "笔记") and not _hits(db, "封面")


@pytest.mark.parametrize("rig", [True], indirect=True)
def test_unlink_keeps_independent_graph_and_inbox(rig: Rig, worker: ImageMemoryWork) -> None:
    _publish(rig, worker, "initial")
    _publish(rig, worker, "again")
    access = _access(rig, worker)
    with closing(open_connection(rig.path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        service = ImageMaintenance(db, access, "operator", caption_current=lambda *_: False)
        links = targets_for_occurrences(db, [1], access)
        survivor = targets_for_occurrences(db, [2], access)
        assert survivor and links
        entity = next(item for item in links if item.target.kind == "entity")
        edge = ImageSelection("link", (entity.id,))
        _change(service, edge, "disable")
        assert entity.id not in {item.id for item in targets_for_occurrences(db, [1], access)}
        _change(service, edge, "restore")
        assert entity.id in {item.id for item in targets_for_occurrences(db, [1], access)}
        _change(service, edge, "unlink")
        ref = get_occurrence(db, 1)
        assert ref
        assert not reconcile_links(
            db, ref, replace(access, current=worker.learning), rig.source.messages_for_image
        ).linked
        assert entity.id not in {item.id for item in targets_for_occurrences(db, [1], access)}
        with pytest.raises(StaleOccurrenceError):
            _change(service, edge, "restore")
        originals = db.execute("SELECT count(*) FROM inbox_messages").fetchone()[0]
        keys = [
            MemorySource("aureus", "memory", "image_occurrences", (i,)).encode() for i in (1, 2)
        ]
        delayed = rig.index.recall_reinforcement_change(keys, feedback=True, rating="useful")
        assert delayed
        receipt = _change(service, ImageSelection("occurrence", (1,)), "remove")
        delayed(db)
        assert [
            row[0]
            for row in db.execute("SELECT item_key FROM memory_reinforcement WHERE useful_votes>0")
        ] == [keys[1]]
        assert receipt.counts.links == len(links)
        assert "fact" in receipt.details.target_kinds
        assert not targets_for_occurrences(db, [1], access)
        assert targets_for_occurrences(db, [2], access) == survivor
        assert db.execute("SELECT count(*) FROM inbox_messages").fetchone()[0] == originals
        assert db.execute("SELECT 1 FROM memory_summary_facts WHERE id=1").fetchone()


def test_visible_same_digest_and_confirmation_conflict(db: Connection) -> None:
    service = _maintenance(db)
    first, second, third = (
        record_occurrence(db, _picture(i, asset), NOW)
        for i, asset in enumerate(("same", "same", "other"), 1)
    )
    with pytest.raises(ValueError):
        service.preview_change(ImageSelection("asset_selection", (first.id, third.id)), "remove")
    with pytest.raises(ValueError):
        service.preview_change(ImageSelection("occurrence", (first.id,)), "unlink")
    selection = ImageSelection("asset_selection", (first.id, second.id))
    preview = service.preview_change(selection, "remove")
    assert preview.counts.occurrences == 2 and preview.counts.surviving_occurrences == 0
    assert service.edit_observation(second.id, "新观察", service.revision(second.id))
    with pytest.raises(StaleOccurrenceError):
        service.apply_change(
            selection,
            "remove",
            preview.revision,
            ChangeConfirmation(preview.reference, preview.counts, True),
        )
    assert get_occurrence(db, first.id) == first and get_occurrence(db, second.id) == second
    assert _change(service, selection, "remove").counts.exclusions == 2
    assert get_occurrence(db, third.id) == third


@pytest.mark.parametrize("reverse", [False, True])
def test_similar_from_grounded_encounter_rechecks_seed(db: Connection, reverse: bool) -> None:
    item = _picture(2, "seed")
    if reverse:
        item = replace(
            item, origin="sent", location=replace(item.location, position_kind="segment")
        )
    ref = record_occurrence(db, item, NOW)
    if reverse:
        note = observe_action(db, ref, NOW)
        assert note
        publish_action(db, ref, note)
        query = ImageQuery(
            mode="by_memory",
            target=ImageTarget("action", item.generation_key),
            include_similar=True,
        )
    else:
        assert add_observation(db, ref, "manual", "confirmed", "user", "1", NOW, text="绿色漫画书")
        query = ImageQuery(mode="by_text", text="漫画书", include_similar=True)
    other = record_occurrence(db, _picture(1, "related"), NOW)
    ctx = replace(_context(db, _scores(("related", 0.99))), visual_current=lambda *_: True)
    hits = search_images(query, ctx, LIMITS).hits
    [similar] = [hit for hit in hits if hit.match_kind == "visual_similar"]
    assert similar.query == item and similar.encounters[0].ref == other
    assert current_hit(similar, ctx)
    selection = ImageSelection("occurrence", (ref.id,))
    service = _maintenance(db)
    _change(service, selection, "disable")
    _change(service, selection, "restore")
    assert not current_hit(similar, ctx)


def test_background_acquisition_does_not_expire_the_input(db: Connection) -> None:
    item = _picture(2, "same")
    assert item.digest
    record_occurrence(db, _picture(1, "same"), NOW)
    ctx = _context(db)
    query = ImageQuery(pictures=(item,), incoming=(item,))
    [before] = search_images(query, ctx, LIMITS).hits
    pending = record_occurrence(db, replace(item, digest=None), NOW)
    assert current_hit(before, ctx)
    [during] = search_images(query, ctx, LIMITS).hits
    active = resolve_asset(db, pending, pending.revision, item.digest)
    assert current_hit(before, ctx) and current_hit(during, ctx)
    service = _maintenance(db)
    selection = ImageSelection("occurrence", (active.id,))
    _change(service, selection, "disable")
    _change(service, selection, "restore")
    assert not current_hit(before, ctx) and not current_hit(during, ctx)


@pytest.mark.parametrize("mode", ["auto", "by_message"])
def test_disabled_input_cannot_query_an_independent_repeat(db: Connection, mode: str) -> None:
    source = record_occurrence(db, _picture(2, "repeat"), NOW)
    earlier = record_occurrence(db, _picture(1, "repeat"), NOW)
    ctx = _context(db)
    query = ImageQuery(
        mode="auto" if mode == "auto" else "by_message",
        pictures=(source.witness,),
        incoming=(source.witness,),
    )
    [cached] = search_images(query, ctx, LIMITS).hits
    assert cached.encounters[0].ref == earlier and current_hit(cached, ctx)
    selection = ImageSelection("occurrence", (source.id,))
    service = _maintenance(db)
    _change(service, selection, "disable")
    assert not current_hit(cached, ctx) and not search_images(query, ctx, LIMITS).hits
    assert get_occurrence(db, earlier.id) == earlier
    _change(service, selection, "restore")
    assert not current_hit(cached, ctx)
    [refreshed] = search_images(query, replace(ctx, reuse=(cached,)), LIMITS).hits
    assert current_hit(refreshed, ctx) and refreshed.encounters[0].ref == earlier
    _change(service, selection, "remove")
    assert not current_hit(refreshed, ctx) and not search_images(query, ctx, LIMITS).hits


def test_package_uninstall_and_permanent_exclusion_are_distinct(db: Connection) -> None:
    source = replace(
        ORIGINAL,
        location=ImageLocation("package", "package:v1", "upstream", "import", "photo"),
        origin="imported",
        visibility="user_only",
    )
    first = record_occurrence(db, source, NOW)
    service = _maintenance(db)
    assert service.edit_observation(first.id, "手工修正", service.revision(first.id))
    purge_occurrence(db, first)
    assert not image_excluded(db, source) and not _hits(db, "手工")
    restored = record_occurrence(db, source, NOW)
    assert restored.id != first.id
    _change(service, ImageSelection("occurrence", (restored.id,)), "remove")
    with pytest.raises(ImageExcludedError):
        record_occurrence(db, replace(source, grant_revision="new"), NOW)
    assert record_occurrence(db, replace(source, source_revision="v2"), NOW).state == "active"
    other = replace(source, location=replace(source.location, owner_key="package:independent"))
    assert record_occurrence(db, other, NOW).state == "active"


@pytest.mark.asyncio
async def test_archive_owner_survives_removal_but_withdrawal_retires_memory(tmp_path: Path) -> None:
    worker = worker_for(tmp_path, ManualClock(ASKED))
    source = worker.source
    store = source.store
    archive = archive_for(worker)
    source.files = archive._files
    row = save(store, message(_PHOTO, _PHOTO))
    archive.save(row, _PHOTO, _DATA, "image/png")
    assert store.save_image_note(row.id, row.perception, 0, _A)
    assert store.save_image_note(row.id, row.perception, 1, _B)
    await worker.run_slice()
    first, second = source.capture_many([row])
    assert source.current(first, "original") and source.current(second, "original")
    access = LinkAccess(
        lambda _: True,
        lambda *_: True,
        lambda db, w: source.current(w, "management", connection=db),
        ASKED,
    )
    with store.write_tx("test.remove") as conn:
        service = ImageMaintenance(
            conn, access, "operator", caption_current=lambda *_: True, file_owner=source.file_owner
        )
        one, two = occurrence_at(conn, first.location), occurrence_at(conn, second.location)
        assert one and two
        both = ImageSelection("asset_selection", (one.id, two.id))
        assert service.preview_change(both, "remove").counts.shared_files == 1
        _change(service, ImageSelection("occurrence", (one.id,)), "remove")
    assert source.current(first, "original") and archive.read(row, _PHOTO)
    assert visible_text(store) == [_B.value]
    source.learns = lambda _: False
    assert source.current(second, "recall") and not source.current(second, "learning")
    source.allows = lambda _: False
    assert not source.current(second, "recall") and not source.current(second, "original")
    source.allows = lambda _: True
    archive._files.path(_DIGEST).write_bytes(b"bad")
    assert not source.current(second, "original")
    archive._files.path(_DIGEST).unlink()
    assert source.current(second, "recall") and not source.current(second, "original")
    store.mark_recalled(row.conversation, "original")
    assert not source.current(second, "recall") and not visible_text(store)
    with store.read_connection() as conn:
        retired = get_occurrence(conn, two.id)
        assert retired and retired.state == "invalid"


@pytest.mark.asyncio
async def test_unarchived_management_does_not_grant_a_file(tmp_path: Path) -> None:
    worker = worker_for(tmp_path, ManualClock(ASKED))
    source = worker.source
    store = source.store
    row = save(store, message(_PHOTO))
    assert store.save_image_note(row.id, row.perception, 0, _A, digest=OriginalDigest(_DATA))
    await worker.run_slice()
    [original] = source.capture_many([row])
    access = LinkAccess(
        lambda _: True,
        lambda *_: True,
        lambda db, w: source.current(w, "management", connection=db),
        ASKED,
    )
    with store.write_tx("test.management") as conn:
        ref = occurrence_at(conn, original.location)
        assert ref and ref.witness.digest == _DIGEST
        service = ImageMaintenance(
            conn, access, "operator", caption_current=lambda *_: True, file_owner=source.file_owner
        )
        selection = ImageSelection("occurrence", (ref.id,))
        _change(service, selection, "disable")
        assert not source.current(ref.witness, "recall", connection=conn)
        assert source.current(ref.witness, "management", connection=conn)
        assert source.file_owner(conn, ref.witness) is None
        _change(service, selection, "restore")
        assert source.current(ref.witness, "recall", connection=conn)
    assert not source.current(ref.witness, "original")
