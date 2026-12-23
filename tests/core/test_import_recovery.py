"""Exercise replacement with uncheckpointed SQLite files and importable backups."""

import shutil
import sqlite3
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.core import migrations, portability
from aureus.core.database_operation import database_operation_lock
from aureus.core.portability import PortabilityError, export_data, import_data

CLOCK = ManualClock(datetime(2026, 12, 18, tzinfo=UTC))
OLD = "0024_visible_incoming"
NEW = "0025_qq_sender_nickname"


def _insert(db: sqlite3.Connection, message: str) -> None:
    db.execute("""
        INSERT INTO inbox_conversations (id, platform, account_id, kind, recipient_id,
            temporary_group_id, name, first_read_id, last_read_id)
        VALUES (1, 'qq', '123', 'group', '999', '', 'Room', 1, 1)
    """)
    db.execute(
        """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id, sender_name,
               content, visibility, trust, mentioned, timestamp, direction)
           VALUES (1, 1, ?, 'sender', 'Card', ?, 'group', 'unverified', 0, ?, 'incoming')""",
        (message, message, CLOCK.now().isoformat()),
    )
    db.commit()


@pytest.fixture
def databases(tmp_path: Path) -> tuple[AureusPaths, Path]:
    before = tmp_path / "before.db"
    migrations._upgrade_database(before, OLD)
    dest = AureusPaths(tmp_path / "dest")
    source = AureusPaths(tmp_path / "source")
    dest.data_dir.mkdir(parents=True)
    source.data_dir.mkdir(parents=True)
    shutil.copyfile(before, source.database_file)
    migrations._upgrade_database(source.database_file, NEW)
    with closing(sqlite3.connect(source.database_file)) as db, db:
        _insert(db, "new")
        db.execute("UPDATE inbox_messages SET sender_nickname='Nick'")
    archive = tmp_path / "new.zip"
    export_data(source, archive, CLOCK)
    with closing(sqlite3.connect(before)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        _insert(db, "old")
        # Capture the on-disk state before the last connection checkpoints at close.
        for suffix in ("", "-wal", "-shm"):
            shutil.copyfile(str(before) + suffix, str(dest.database_file) + suffix)
    return dest, archive


def _check_old(paths: AureusPaths) -> None:
    assert migrations.current_version(paths) == OLD
    with closing(sqlite3.connect(paths.database_file)) as db:
        assert db.execute("SELECT content FROM inbox_messages").fetchall() == [("old",)]


@pytest.mark.parametrize("backup_first", [True, False])
def test_unknown_target_revision_in_wal_prevents_replacement(
    databases: tuple[AureusPaths, Path], tmp_path: Path, backup_first: bool
) -> None:
    dest, archive = databases
    target = AureusPaths(tmp_path / "future")
    target.ensure_directories()
    target.identity_file.write_bytes(b"old identity")
    with closing(sqlite3.connect(dest.database_file)) as db:
        db.execute("UPDATE alembic_version SET version_num='future_revision'")
        db.commit()
        for suffix in ("", "-wal", "-shm"):
            shutil.copyfile(str(dest.database_file) + suffix, str(target.database_file) + suffix)
    journal = Path(str(target.database_file) + "-wal")
    before = target.database_file.read_bytes(), journal.read_bytes()
    with pytest.raises(PortabilityError, match=r"目标.*future_revision") as error:
        import_data(target, archive, CLOCK, force=True, backup_first=backup_first)
    assert isinstance(error.value.__cause__, migrations.DatabaseVersionError)
    assert (target.database_file.read_bytes(), journal.read_bytes()) == before
    assert Path(str(target.database_file) + "-shm").exists()
    assert target.identity_file.read_bytes() == b"old identity"
    assert not list(target.snapshots_dir.glob("before-import-*.zip"))
    assert not list(target.data_dir.glob(".import-*"))


def test_incompatible_backup_snapshot_prevents_publication_and_replacement(
    databases: tuple[AureusPaths, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest, archive = databases
    future = tmp_path / "future.db"
    with closing(sqlite3.connect(future)) as db, db:
        db.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
        db.execute("INSERT INTO alembic_version VALUES ('future_snapshot')")
    # The target passes preflight. Verify the actual backup before publishing it.
    monkeypatch.setattr(portability, "_database_copy", lambda paths: (future.read_bytes(), {}))
    with pytest.raises(PortabilityError, match=r"备份.*future_snapshot") as error:
        import_data(dest, archive, CLOCK, force=True)
    assert isinstance(error.value.__cause__, migrations.DatabaseVersionError)
    assert not list(dest.snapshots_dir.iterdir())
    assert not list(dest.data_dir.glob(".import-*"))
    _check_old(dest)


def test_explicit_recovery_of_a_physically_damaged_database(tmp_path: Path) -> None:
    dest = AureusPaths(tmp_path / "source")
    dest.ensure_directories()
    migrations.prepare_database(dest, CLOCK)
    archive = export_data(dest, tmp_path / "known-good.zip", CLOCK)
    dest.database_file.write_bytes(b"broken SQLite header")
    with pytest.raises(PortabilityError):
        import_data(dest, archive.archive, CLOCK, force=True)
    assert dest.database_file.read_bytes() == b"broken SQLite header"
    assert not list(dest.snapshots_dir.glob("before-import-*.zip"))
    result = import_data(dest, archive.archive, CLOCK, force=True, backup_first=False)
    assert result.backup is None
    assert migrations.current_version(dest) == migrations.target_version()


def test_no_backup_rejects_an_unreadable_version_column(
    databases: tuple[AureusPaths, Path],
) -> None:
    dest, archive = databases
    with closing(sqlite3.connect(dest.database_file)) as db, db:
        db.execute("ALTER TABLE alembic_version RENAME COLUMN version_num TO unknown")
    before = dest.database_file.read_bytes()
    with pytest.raises(PortabilityError, match="目标") as error:
        import_data(dest, archive, CLOCK, force=True, backup_first=False)
    assert isinstance(error.value.__cause__, migrations.MigrationError)
    assert isinstance(error.value.__cause__.__cause__, sqlite3.OperationalError)
    assert dest.database_file.read_bytes() == before
    assert not list(dest.data_dir.glob(".import-*"))


def test_backup_write_failure_prevents_replacement_and_allows_retry(
    databases: tuple[AureusPaths, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    dest, archive = databases

    def fail_write(bundle: zipfile.ZipFile, name: str, data: str | bytes) -> None:
        raise OSError("synthetic backup write failure")

    with monkeypatch.context() as failed:
        failed.setattr(zipfile.ZipFile, "writestr", fail_write)
        with pytest.raises(PortabilityError, match="synthetic backup write failure") as error:
            import_data(dest, archive, CLOCK, force=True)
    assert isinstance(error.value.__cause__, OSError)
    assert not list(dest.snapshots_dir.iterdir())
    assert not list(dest.data_dir.glob(".import-*"))
    assert Path(str(dest.database_file) + "-wal").is_file()
    _check_old(dest)
    import_data(dest, archive, CLOCK, force=True)
    assert migrations.current_version(dest) == NEW


def test_import_displaces_journals_and_preserves_old_backup(
    databases: tuple[AureusPaths, Path], tmp_path: Path
) -> None:
    dest, archive = databases
    result = import_data(dest, archive, CLOCK, force=True)
    assert result.backup is not None
    assert not Path(str(dest.database_file) + "-wal").exists()
    assert not Path(str(dest.database_file) + "-shm").exists()
    assert migrations.current_version(dest) == NEW
    with closing(sqlite3.connect(dest.database_file)) as db:
        assert db.execute("SELECT content, sender_nickname FROM inbox_messages").fetchall() == [
            ("new", "Nick")
        ]
    upgraded = migrations.prepare_database(dest, CLOCK)
    assert upgraded.from_version == NEW and upgraded.to_version == migrations.target_version()
    with closing(sqlite3.connect(dest.database_file)) as db:
        assert db.execute("SELECT * FROM inbox_heard").fetchall() == []
        assert db.execute("SELECT content, sender_nickname FROM inbox_messages").fetchall() == [
            ("new", "Nick")
        ]
    restored = AureusPaths(tmp_path / "restored")
    import_data(restored, result.backup, CLOCK)
    _check_old(restored)


def test_import_placement_failure_restores_journals(
    databases: tuple[AureusPaths, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    dest, archive = databases
    replace = Path.replace

    def fail_install(self: Path, target: Path) -> Path:
        if target == dest.database_file and self.parent.parent.name == "new":
            assert not Path(str(target) + "-wal").exists()
            assert not Path(str(target) + "-shm").exists()
            raise PermissionError("synthetic placement failure")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_install)
    with pytest.raises(PortabilityError, match="synthetic placement failure"):
        import_data(dest, archive, CLOCK, force=True)
    assert Path(str(dest.database_file) + "-wal").exists()
    assert Path(str(dest.database_file) + "-shm").exists()
    _check_old(dest)


@pytest.mark.parametrize("stage", ["displace", "place", "empty"])
def test_interruption_after_rename_restores_database_and_journals_for_retry(
    databases: tuple[AureusPaths, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    dest, archive = databases
    if stage == "empty":
        dest = AureusPaths(tmp_path / "empty")
        dest.ensure_directories()
    unrelated = dest.data_dir / "unrelated.txt"
    unrelated.write_bytes(b"keep")
    replace = Path.replace

    def interrupt_after_move(path: Path, target: Path) -> Path:
        moved = replace(path, target)
        if stage == "displace" and path == dest.database_file:
            raise KeyboardInterrupt
        if (
            stage != "displace"
            and target == dest.database_file
            and path.parent.parent.name == "new"
        ):
            raise KeyboardInterrupt
        return moved

    with monkeypatch.context() as interrupted:
        interrupted.setattr(Path, "replace", interrupt_after_move)
        with pytest.raises(KeyboardInterrupt):
            import_data(dest, archive, CLOCK, force=True, backup_first=False)
    assert unrelated.read_bytes() == b"keep"
    assert not list(dest.data_dir.glob(".import-*"))
    if stage == "empty":
        assert not dest.database_file.exists()
    else:
        assert Path(str(dest.database_file) + "-wal").is_file()
        assert Path(str(dest.database_file) + "-shm").is_file()
        _check_old(dest)
    import_data(dest, archive, CLOCK, force=stage != "empty")
    assert migrations.current_version(dest) == NEW
    assert unrelated.read_bytes() == b"keep"


@pytest.mark.parametrize("failure", [PermissionError, KeyboardInterrupt])
def test_failed_rollback_keeps_displaced_database_with_its_journals(
    databases: tuple[AureusPaths, Path],
    monkeypatch: pytest.MonkeyPatch,
    failure: type[BaseException],
) -> None:
    dest, archive = databases
    replace = Path.replace

    def fail_twice(path: Path, target: Path) -> Path:
        if target == dest.database_file:
            if path.parent.parent.name == "new":
                replace(path, target)
                raise KeyboardInterrupt
            raise failure
        return replace(path, target)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(Path, "replace", fail_twice)
        with pytest.raises(PortabilityError, match="回滚也没做完") as error:
            import_data(dest, archive, CLOCK, force=True, backup_first=False)
    (old,) = dest.data_dir.glob(".import-*/old")
    assert str(old) in str(error.value)
    assert isinstance(error.value.__cause__, failure)
    assert isinstance(error.value.__cause__.__context__, KeyboardInterrupt)
    assert not Path(str(dest.database_file) + "-wal").exists()
    assert (old / "data/aureus.db-wal").exists()
    assert (old / "data/aureus.db-shm").exists()
    _check_old(AureusPaths(old))
    assert not list(dest.snapshots_dir.glob("before-import-*.zip"))


def test_locked_database_stays_in_place_and_journals_are_restored(
    databases: tuple[AureusPaths, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    dest, archive = databases
    journal = Path(str(dest.database_file) + "-journal")
    journal.touch()
    replace = Path.replace

    def refuse_displacement(path: Path, target: Path) -> Path:
        if path == dest.database_file:
            assert not journal.exists()
            raise PermissionError("synthetic lock")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", refuse_displacement)
    with pytest.raises(PortabilityError, match="synthetic lock") as error:
        import_data(dest, archive, CLOCK, force=True, backup_first=False)
    assert isinstance(error.value.__cause__, PermissionError)
    assert journal.is_file()
    assert Path(str(dest.database_file) + "-wal").is_file()
    assert Path(str(dest.database_file) + "-shm").is_file()
    assert not list(dest.data_dir.glob(".import-*"))
    _check_old(dest)


def test_import_without_database_preserves_journals(
    databases: tuple[AureusPaths, Path], tmp_path: Path
) -> None:
    dest, _ = databases
    source = AureusPaths(tmp_path / "diary")
    source.diary_dir.mkdir(parents=True)
    (source.diary_dir / "note.md").write_bytes(b"text")
    archive = tmp_path / "note.zip"
    export_data(source, archive, CLOCK)
    import_data(dest, archive, CLOCK, force=True)
    assert Path(str(dest.database_file) + "-wal").exists()
    _check_old(dest)


@pytest.mark.parametrize("backup_first", [True, False])
def test_import_requires_database_lock(
    databases: tuple[AureusPaths, Path],
    backup_first: bool,
) -> None:
    dest, archive = databases
    with (
        database_operation_lock(dest.database_file),
        pytest.raises(PortabilityError, match="数据库正忙"),
    ):
        import_data(dest, archive, CLOCK, force=True, backup_first=backup_first)
    assert not list(dest.snapshots_dir.glob("before-import-*.zip"))
    _check_old(dest)


@pytest.mark.parametrize(
    "limit", ["MAX_ENTRY_COUNT", "MAX_TOTAL_BYTES", "MAX_FILE_BYTES", "MAX_MANIFEST_BYTES"]
)
def test_export_checks_import_limit_before_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    paths = AureusPaths(tmp_path / "source")
    paths.diary_dir.mkdir(parents=True)
    for name in ("first", "second"):
        (paths.diary_dir / name).write_bytes(b"abc")
    reference = export_data(paths, tmp_path / "reference.zip", CLOCK)
    with zipfile.ZipFile(reference.archive) as bundle:
        bound = {
            "MAX_ENTRY_COUNT": 2,
            "MAX_FILE_BYTES": 3,
            "MAX_TOTAL_BYTES": 6,
            "MAX_MANIFEST_BYTES": bundle.getinfo(portability.MANIFEST_NAME).file_size,
        }[limit]
    monkeypatch.setattr(portability, limit, bound)
    exact = export_data(paths, tmp_path / "exact.zip", CLOCK)
    import_data(AureusPaths(tmp_path / "restored"), exact.archive, CLOCK)
    monkeypatch.setattr(portability, limit, bound - 1)
    invalid = tmp_path / "invalid.zip"
    with pytest.raises(PortabilityError):
        export_data(paths, invalid, CLOCK)
    assert not invalid.exists()


def test_oversized_automatic_backup_prevents_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = AureusPaths(tmp_path / "source")
    dest = AureusPaths(tmp_path / "dest")
    for paths, text in ((source, b"new"), (dest, b"old")):
        paths.diary_dir.mkdir(parents=True)
        (paths.diary_dir / "note").write_bytes(text)
    (dest.diary_dir / "other").write_bytes(b"other")
    archive = export_data(source, tmp_path / "new.zip", CLOCK)
    monkeypatch.setattr(portability, "MAX_ENTRY_COUNT", 1)
    with pytest.raises(PortabilityError):
        import_data(dest, archive.archive, CLOCK, force=True)
    assert (dest.diary_dir / "note").read_bytes() == b"old"
    assert not list(dest.snapshots_dir.glob("before-import-*.zip"))
