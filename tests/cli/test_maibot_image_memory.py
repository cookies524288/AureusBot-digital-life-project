"""T10. Publish real staged synthetic tables, then reopen and export their closed subset."""

import json
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from sqlite3 import connect

import pytest

from aureus.cli.main import main
from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.memory import MemoryIndex, MemorySource
from aureus.memory.bundle_format import MemoryBundleConflictError, load_bundle
from aureus.memory.image_imports import imported_bytes, imported_current
from aureus.memory.image_links import targets_for_occurrences
from aureus.memory.image_maintenance import ChangeConfirmation, ImageMaintenance, ImageSelection
from aureus.memory.image_occurrences import get_occurrence
from aureus.memory.image_search import (
    ImageQuery,
    ImageSearchContext,
    ImageSearchLimits,
    search_images,
)
from aureus.memory.image_targets import LinkAccess
from aureus.timeline import TimelineDatabase
from tests.cli.test_maibot_memory import MEMORY_STORAGE_KEY, NOW, _make_main, _make_memory
from tests.memory.test_bundle_interop import _png


def test_staged_image_memory_import(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    chat, memory, staged, media, home = (
        tmp_path / key for key in ("main", "memory", "staged", "images", "home")
    )
    _make_main(chat)
    _make_memory(memory)
    media.mkdir()
    payload = _png()
    (media / MEMORY_STORAGE_KEY).write_bytes(payload)
    with closing(connect(memory)) as db, db:
        db.execute(
            "UPDATE image_assets SET content_hash=? WHERE asset_id='asset-active'",
            (sha256(payload).hexdigest(),),
        )
        db.execute(
            "UPDATE image_observations SET evidence_json=? WHERE observation_id='i1'",
            ('{"reporter":"private-witness","message_id":"do-not-export"}',),
        )
        db.execute("UPDATE image_observations SET created_at='malformed' WHERE observation_id='i4'")
        db.execute("""INSERT INTO image_observations VALUES('bad','o1','未核实的循环替代',
            'model_description','unconfirmed','{}','','bad',1792627825.5)""")
        db.execute("""INSERT INTO image_memory_links VALUES('l4','o1','episode','e1',
                              'evidence','{}','active')""")
        db.execute("""INSERT INTO image_memory_links VALUES('l5','o1','episode','e3',
                              'evidence','{}','active')""")
    for role, path in (("main", chat), ("memory", memory)):
        args = ["--instance", "toy", "--role", role]
        package = tmp_path / (role + ".zip")
        assert main(["migrate-maibot", "export", *args, str(path), str(package)]) == 0
        assert main(["migrate-maibot", "import", *args, str(package), str(staged)]) == 0
    capsys.readouterr()
    publish = [
        "migrate-maibot",
        "publish-memory",
        str(staged),
        "--instance",
        "toy",
        "--source-timezone",
        "Asia/Shanghai",
        "--memory-media-root",
        str(media),
        "--target-home",
        str(home),
    ]
    assert main(publish) == 0
    report = json.loads(capsys.readouterr().out)
    assert main(publish) == 0
    assert json.loads(capsys.readouterr().out) == report
    counts = {row["table"]: row for row in report["tables"] if row["role"] == "memory"}
    assert counts["image_observations"]["invalid_image_time"] == 1
    assert counts["image_observations"]["invalid_image_replacement"] == 1
    assert counts["image_memory_links"]["unresolved_image_target"] == 1
    assert counts["image_occurrences"]["unresolved_image_position"] == 2
    assert "private-witness" not in str(report)
    database = home / "data" / "aureus.db"
    root = home / "data" / "memory"
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    index = MemoryIndex(database, timeline, clock, bundle_attachment_root=root)
    index.open()
    try:
        with closing(open_connection(database)) as conn:
            (occurrence,) = conn.execute("SELECT id FROM memory_image_occurrences").fetchall()
            ref = get_occurrence(conn, occurrence[0])
            assert ref
            w = ref.witness
            assert w.location.owner_key == "maibot:toy" and w.location.row_id == "o1"
            assert (
                w.location.path == "1"
                and w.observed_at
                and w.observed_at.timestamp() == 1792627820.5
            )
            assert w.visibility == "user_only" and not w.speaker_id
            assert imported_bytes(conn, w, root) == payload
            assert conn.execute("""SELECT 1 FROM memory_image_observations a
                 JOIN memory_image_observations b ON a.superseded_by=b.id
                 WHERE a.state='superseded' AND a.observed_at IS NULL AND b.state='active'
                  AND b.confirmation='unconfirmed' AND b.observed_at=1792627825.5""").fetchone()
            access = LinkAccess(lambda _: True, lambda *_: True, imported_current, NOW)
            links = targets_for_occurrences(conn, [ref.id], access)
            assert {str(MemorySource.decode(link.target.identifier).key[0]) for link in links} == {
                "p1",
                "e3",
            }
            ctx = ImageSearchContext(
                conn, access, lambda *_: True, lambda *_: False, lambda _: False
            )
            (hit,) = search_images(
                ImageQuery("by_text", text="可用图片观察"), ctx, ImageSearchLimits()
            ).hits
            assert hit.encounters[0].observations[0].reporter == "private-witness"
            assert not search_images(
                ImageQuery("by_text", text="已替代"), ctx, ImageSearchLimits()
            ).hits
        (scope,) = index.list_bundle_sources()
        selected = [scope.source_id]
        preview = index.generate_bundle(selected, "knowledge", None, include_images=True)
        assert preview["counts"]["image_assets"] == 1 and preview["counts"]["image_links"] == 1
        assert preview["counts"]["image_observations"] == 1
        assert any("私人署名" in reason for reason in preview["excluded"])
        output = BytesIO()
        index.generate_bundle(
            selected,
            "knowledge",
            None,
            include_images=True,
            expected_digest=preview["preview_digest"],
            output=output,
        )
        exported = load_bundle(output)
        assert (
            exported.images
            and exported.images["observations"][0]["confirm_status"] == "unconfirmed"
        )
        assert exported.images["observations"][0]["created_at"] == 1792627825.5
        assert exported.images["occurrences"][0]["occurred_at"] == 1792627820.5
        assert "private-witness" not in str(exported.images) and "do-not-export" not in str(
            exported.images
        )
        assert index.install_bundle(output, "merge")["image_unresolved"] == 0
        archived = root / "attachments" / sha256(payload).hexdigest()
        archived.write_bytes(b"changed archive")
        missing = index.generate_bundle(selected, "knowledge", None, include_images=True)
        assert "images.json" not in missing["components"]
        assert any("原件" in reason for reason in missing["excluded"])
        with pytest.raises(MemoryBundleConflictError):
            index.generate_bundle(
                selected,
                "knowledge",
                None,
                include_images=True,
                expected_digest=preview["preview_digest"],
                output=BytesIO(),
            )
        archived.write_bytes(payload)
        with closing(open_connection(database)) as conn, conn:
            conn.execute("BEGIN")
            edit = ImageMaintenance(conn, access, "owner", caption_current=lambda *_: False)
            selection = ImageSelection("occurrence", (ref.id,))
            impact = edit.preview_change(selection, "remove")
            edit.apply_change(
                selection,
                "remove",
                impact.revision,
                ChangeConfirmation(impact.reference, impact.counts, True),
            )
        assert main(publish) == 0
        with closing(open_connection(database)) as conn:
            assert not imported_current(conn, w)
            assert not conn.execute(
                "SELECT 1 FROM memory_image_occurrences WHERE family='maibot'"
            ).fetchone()
            assert conn.execute(
                "SELECT 1 FROM memory_image_occurrences WHERE family='package'"
            ).fetchone()
        excluded = index.generate_bundle(selected, "knowledge", None, include_images=True)
        assert "images.json" not in excluded["components"]
    finally:
        index.close()
        timeline.close()
