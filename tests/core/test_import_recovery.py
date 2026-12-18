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


def test_import_without_backup_still_requires_database_lock(
    databases: tuple[AureusPaths, Path],
) -> None:
    dest, archive = databases
    with (
        database_operation_lock(dest.database_file),
        pytest.raises(PortabilityError, match="数据库正忙"),
    ):
        import_data(dest, archive, CLOCK, force=True, backup_first=False)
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
