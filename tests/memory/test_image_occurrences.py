"""T2. Synthetic owners sharing pixels but not grants, versions or testimony."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.image_memory_schema import open_image_memory
from aureus.common.sqlite import open_connection
from aureus.core import migrations
from aureus.core.portability import export_data, import_data
from aureus.memory import MemoryIndex
from aureus.memory.image_occurrences import (
    ImageExcludedError,
    ImageLocation,
    ImageWitness,
    OccurrenceRef,
    StaleOccurrenceError,
    activate_policy,
    get_occurrence,
    grant_revision,
    image_cutover,
    image_excluded,
    invalidate_occurrence,
    occurrence_at,
    record_occurrence,
    resolve_asset,
    revoke_grant,
)
from aureus.memory.token_index import bigrams
from aureus.timeline import TimelineDatabase

NOW = datetime(2026, 12, 26, tzinfo=UTC)
DIGEST = "ea14" * 16
ORIGINAL = ImageWitness(
    ImageLocation("inbox", '["qq","1","group","2",""]', "82", "attachment", "0"),
    "authored-v1",
    "received",
    "image",
    "shared.png",
    "group",
    message_id="170",
    speaker_id="8",
    observed_at=NOW - timedelta(days=2),
    grant_revision="allowed",
    binding_revision="source-v1",
)


def _check_reopen(paths: AureusPaths, entries: list[OccurrenceRef]) -> None:
    clock = ManualClock(NOW)
    assert migrations.prepare_database(paths, clock).backup_path is None
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    index = MemoryIndex(paths.database_file, timeline, clock)
    index.open()
    try:
        with index.read_connection() as db:
            assert image_cutover(db) == 81
            assert [get_occurrence(db, ref.id) for ref in entries] == entries
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert not db.execute("SELECT 1 FROM memory_image_work").fetchall()
            assert not db.execute("SELECT 1 FROM memory_image_history_jobs").fetchall()
            assert not db.execute("SELECT 1 FROM memory_reinforcement").fetchall()
            assert not db.execute("SELECT 1 FROM memory_token_documents").fetchall()
        assert not index.search(("键帽",), (), 5)
    finally:
        index.close()
        timeline.close()


def test_grant_revisions_and_policy_survive_restart(tmp_path: Path) -> None:
    path = tmp_path / "grants.db"
    with closing(sqlite3.connect(path)) as db, db:
        open_image_memory(db)
        assert grant_revision(db, "session1") == 0
        revoke_grant(db, "session1")
        assert grant_revision(db, "session1") == 1
        assert grant_revision(db, "session2") == 0
        assert activate_policy(db, "allow") == 0
    with closing(sqlite3.connect(path)) as db, db:
        open_image_memory(db)
        assert activate_policy(db, "allow") == 0
        assert activate_policy(db, "stop") == 1
        assert activate_policy(db, "allow") == 2
        assert grant_revision(db, "global") == 2
        assert grant_revision(db, "session1") == 1
        revoke_grant(db, "session1")
        assert grant_revision(db, "session1") == 2
        db.rollback()
        assert grant_revision(db, "global") == 0
        assert grant_revision(db, "session1") == 1


def test_upgrade_and_occurrence_identity(tmp_path: Path) -> None:
    home = AureusPaths(tmp_path / "upgrade")
    home.data_dir.mkdir(parents=True)
    migrations._upgrade_database(home.database_file, "0040_sent_media")
    with closing(open_connection(home.database_file)) as db, db:
        db.execute("INSERT INTO inbox_message_sequence VALUES(1,81)")
    clock = ManualClock(NOW)
    result = migrations.prepare_database(home, clock)
    assert result.from_version == "0040_sent_media" and result.backup_path
    with closing(open_connection(home.database_file)) as db, db:
        assert image_cutover(db) == 81
        assert not db.execute("SELECT 1 FROM memory_image_occurrences").fetchall()
        db.execute("UPDATE inbox_message_sequence SET high_water=82")
        first = record_occurrence(db, ORIGINAL, NOW)
        second = record_occurrence(
            db, replace(ORIGINAL, location=replace(ORIGINAL.location, path="1")), NOW
        )
        assert first.id != second.id and first.state == second.state == "pending"
        assert not db.execute(
            "SELECT 1 FROM memory_image_occurrences WHERE digest IS NOT NULL"
        ).fetchall()
        resolved = resolve_asset(db, first, first.revision, DIGEST)
        assert resolved.id == first.id and resolved.revision == first.revision + 1
        assert record_occurrence(db, ORIGINAL, NOW + timedelta(hours=1)) == resolved
        updated = replace(ORIGINAL, digest=DIGEST, grant_revision="renewed")
        assert record_occurrence(db, updated, NOW) == resolved
        assert ImageWitness.decode(updated.encode()) == updated
        with pytest.raises(StaleOccurrenceError):
            resolve_asset(db, first, first.revision, DIGEST)
        with pytest.raises(StaleOccurrenceError):
            resolve_asset(db, resolved, first.revision, DIGEST)

        entries = [resolved, second]
        for location in (
            ImageLocation("maibot", "instance:images", "82", "component", "0.3.1"),
            ImageLocation("package", "install", "82", "import", "0"),
            ImageLocation("package", "install:82", "82", "import", "0"),
        ):
            imported = ImageWitness(
                location, "import-v1", "imported", "sticker", "archived", "import", digest=DIGEST
            )
            entry = record_occurrence(db, imported, NOW)
            assert entry.witness.speaker_id is None and entry.witness.observed_at is None
            assert record_occurrence(db, imported, NOW) == entry
            entries.append(entry)
        assert len({ref.id for ref in entries}) == 5
        assert [
            row[0]
            for row in db.execute(
                "SELECT id FROM memory_image_occurrences WHERE digest=? AND state='active' "
                "ORDER BY observed_at DESC,id DESC",
                (DIGEST,),
            )
        ] == [resolved.id, *(ref.id for ref in reversed(entries[2:]))]
        assert tuple(
            db.execute(
                "SELECT observed_at,recorded_at FROM memory_image_occurrences WHERE id=?",
                (first.id,),
            ).fetchone()
        ) == ((NOW - timedelta(days=2)).timestamp(), NOW.timestamp())
        _description(db, entries[-1])

    _check_reopen(home, entries)
    copied = AureusPaths(tmp_path / "copy")
    archive = export_data(home, tmp_path / "images.zip", clock)
    import_data(copied, archive.archive, clock)
    _check_reopen(copied, entries)
    _check_reopen(copied, entries)
    restored = AureusPaths(tmp_path / "restored")
    restored.data_dir.mkdir(parents=True)
    migrations._restore_database(result.backup_path, restored.database_file)
    assert migrations.current_version(restored) == "0040_sent_media"
    with closing(open_connection(restored.database_file, read_only=True)) as db:
        assert db.execute("SELECT high_water FROM inbox_message_sequence").fetchone()[0] == 81
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='memory_image_occurrences'"
        ).fetchall()


def _description(db: sqlite3.Connection, ref: OccurrenceRef) -> int:
    identifier = db.execute(
        """INSERT INTO memory_image_observations(
            occurrence_id,kind,confirmation,owner_ref,owner_revision,content_digest,
            text,recorded_at) VALUES(?,'model_description','unconfirmed','note','1',?,
            '蓝色键帽',?) RETURNING id""",
        (ref.id, "a" * 64, NOW.timestamp()),
    ).fetchone()[0]
    db.execute(
        "INSERT INTO memory_image_fts(rowid,terms) VALUES(?,?)", (identifier, bigrams("蓝色键帽"))
    )
    return identifier


def _dependent_rows(db: sqlite3.Connection, ref: OccurrenceRef) -> None:
    observation = _description(db, ref)
    witness = ref.witness
    db.execute(
        """INSERT INTO memory_image_links(
            occurrence_id,observation_id,target_type,target_id,support_key,relation,
            evidence_revision) VALUES(?,?,'fact','1','support-1','related','v1')""",
        (ref.id, observation),
    )
    db.execute(
        """INSERT INTO memory_image_pending_links
           VALUES(?,?,'fact','1','support-1','related','v1')""",
        (witness.location.key, witness.source_revision),
    )
    db.execute(
        """INSERT INTO memory_image_work(
            work_key,purpose,location_key,source_revision,binding_revision,witness,generation,
            stage,state,due_at,lease_token,lease_until,created_at,updated_at)
            VALUES('k','live',?,?,?,?,'x','acquire','leased',0,'active',120,0,0)""",
        (witness.location.key, witness.source_revision, witness.binding_revision, witness.encode()),
    )


@pytest.mark.parametrize("change", ["withdraw", "digest", "attachment", "edit"])
def test_replacement_expires_work_and_sources_in_the_same_transaction(change: str) -> None:
    with closing(sqlite3.connect(":memory:")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        open_image_memory(db)
        original = replace(ORIGINAL, digest=DIGEST)
        old = record_occurrence(db, original, NOW)
        _dependent_rows(db, old)
        assert db.execute("SELECT 1 FROM memory_image_fts").fetchone()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        expected = "invalid"
        replacement = None
        if change == "withdraw":
            invalidate_occurrence(db, old)
        elif change == "digest":
            assert resolve_asset(db, old, old.revision, "b" * 64).state == "invalid"
        else:
            expected = "superseded"
            changed = (
                replace(original, attachment_id="other", binding_revision="source-v2")
                if change == "attachment"
                else replace(original, source_revision="authored-v2")
            )
            replacement = record_occurrence(db, changed, NOW)
            assert replacement.id != old.id and replacement.state == "active"
        with pytest.raises(StaleOccurrenceError):
            invalidate_occurrence(db, old)
        retired = get_occurrence(db, old.id)
        assert retired == replace(old, revision=old.revision + 1, state=expected)
        assert record_occurrence(db, original, NOW) == retired
        assert occurrence_at(db, original.location) == replacement
        assert db.execute("SELECT state FROM memory_image_links").fetchone() == ("invalid",)
        assert db.execute("SELECT state FROM memory_image_observations").fetchone() == ("invalid",)
        assert not db.execute("SELECT 1 FROM memory_image_fts").fetchall()
        assert not db.execute("SELECT 1 FROM memory_image_pending_links").fetchall()
        assert db.execute(
            "SELECT state,lease_token,lease_until FROM memory_image_work"
        ).fetchone() == ("stale", None, None)


def test_failed_write_rolls_back_the_complete_publication() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        with db:
            open_image_memory(db)
            first = record_occurrence(db, replace(ORIGINAL, digest=DIGEST), NOW)
            _dependent_rows(db, first)
        with pytest.raises(RuntimeError, match="写入事务"):
            record_occurrence(db, ORIGINAL, NOW)
        with pytest.raises(sqlite3.IntegrityError), db:
            db.execute("BEGIN IMMEDIATE")
            record_occurrence(db, replace(ORIGINAL, source_revision="v2", visibility=""), NOW)
        assert occurrence_at(db, ORIGINAL.location) == first
        assert db.execute("SELECT state FROM memory_image_links").fetchone() == ("active",)
        assert db.execute("SELECT state FROM memory_image_work").fetchone() == ("leased",)
        assert db.execute("SELECT rowid FROM memory_image_fts").fetchall() == [(1,)]
        assert db.execute("SELECT 1 FROM memory_image_pending_links").fetchone()


def test_removed_or_disabled_source_cannot_resume_on_replay() -> None:
    with closing(sqlite3.connect(":memory:")) as db, db:
        open_image_memory(db)
        first = record_occurrence(db, ORIGINAL, NOW)
        db.execute("UPDATE memory_image_occurrences SET state='disabled',revision=2")
        assert record_occurrence(db, replace(ORIGINAL, digest=DIGEST), NOW) == replace(
            first, state="disabled", revision=2
        )
        db.execute("DELETE FROM memory_image_occurrences")
        db.execute("INSERT INTO memory_image_exclusions VALUES(?)", (ORIGINAL.generation_key,))
        changed = replace(ORIGINAL, digest=DIGEST, grant_revision="renewed")
        assert image_excluded(db, changed)
        with pytest.raises(ImageExcludedError):
            record_occurrence(db, changed, NOW)
        sibling = replace(changed, location=replace(changed.location, row_id="83"))
        assert record_occurrence(db, sibling, NOW).id > first.id


def test_reference_types_and_structural_constraints() -> None:
    with pytest.raises(ValueError, match="位置"):
        replace(ORIGINAL.location, path="01")
    with pytest.raises(ValueError, match="位置"):
        replace(ORIGINAL.location, position_kind="import")
    with pytest.raises(ValueError, match="原图摘要"):
        replace(ORIGINAL, digest="z" * 64)
    with pytest.raises(ValueError, match="已确认"):
        replace(
            ORIGINAL, location=replace(ORIGINAL.location, position_kind="segment"), origin="sent"
        )
    with pytest.raises(ValueError, match="现场"):
        replace(ORIGINAL, location=ImageLocation("package", "i", "1", "component", "0"))
    with closing(sqlite3.connect(":memory:")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        open_image_memory(db)
        first = record_occurrence(db, replace(ORIGINAL, digest=DIGEST), NOW)
        other = replace(ORIGINAL, location=replace(ORIGINAL.location, row_id="90"))
        second = record_occurrence(db, other, NOW)
        observation = _description(db, first)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE memory_image_occurrences SET digest='bad' WHERE id=?", (first.id,))
        for kind in ("user_statement", "catalogue"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE memory_image_observations SET kind=?,text='copy'", (kind,))
            db.execute("UPDATE memory_image_observations SET kind=?,text=NULL", (kind,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO memory_image_links(occurrence_id,observation_id,target_type,
                    target_id,support_key,relation,evidence_revision)
                    VALUES(?,?,'fact','1','support-1','related','v1')""",
                (second.id, observation),
            )
