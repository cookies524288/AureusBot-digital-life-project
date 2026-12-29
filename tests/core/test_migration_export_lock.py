"""用合成数据核对导出和迁移的跨进程互斥。"""

import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest
from alembic.config import Config

from aureus.common import AureusPaths, ManualClock
from aureus.core import migrations, portability
from aureus.core.migrations import MigrationError, prepare_database
from aureus.core.portability import export_data
from aureus.identity import IdentityService

CLOCK = ManualClock(datetime(2026, 12, 2, tzinfo=UTC))
CHILD_OPERATION = """
import sys
from pathlib import Path
from aureus.common import AureusPaths, SystemClock
from aureus.core.migrations import MigrationError, prepare_database
from aureus.core.portability import PortabilityError, export_data

operation, home, archive = sys.argv[1:]
paths = AureusPaths(Path(home))
try:
    if operation == 'export':
        export_data(paths, Path(archive), SystemClock())
    else:
        prepare_database(paths, SystemClock())
except (MigrationError, PortabilityError) as error:
    print(error, file=sys.stderr)
    sys.exit(1)
"""


def _run_operation(
    operation: str, paths: AureusPaths, archive: Path
) -> subprocess.CompletedProcess[str]:
    project = Path(__file__).resolve().parents[2]
    return subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            CHILD_OPERATION,
            operation,
            str(paths.home),
            str(archive),
        ],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )


def test_running_export_rejects_other_export_and_migration_then_releases_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "合成数据 #100%")
    paths.data_dir.mkdir(parents=True)
    with closing(sqlite3.connect(paths.database_file)):
        pass
    copying = Event()
    resume = Event()
    mkstemp = portability.tempfile.mkstemp

    def pause_copy(**kwargs):
        copying.set()
        assert resume.wait(timeout=45)
        return mkstemp(**kwargs)

    monkeypatch.setattr(portability.tempfile, "mkstemp", pause_copy)
    competing_archive = tmp_path / "competing.zip"
    first_archive = tmp_path / "first.zip"
    with IdentityService(paths).acquire_lock(), ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(export_data, paths, first_archive, CLOCK)
        try:
            assert copying.wait(timeout=5)
            for operation in ("export", "migrate"):
                contender = _run_operation(operation, paths, competing_archive)
                assert contender.returncode == 1, contender.stderr
                assert "数据库正忙" in contender.stderr
            assert not competing_archive.exists()
            assert not paths.snapshots_dir.exists()
        finally:
            resume.set()
        assert first.result(timeout=5).archive == first_archive
        contender = _run_operation("export", paths, competing_archive)
        assert contender.returncode == 0, contender.stderr
    migrated = _run_operation("migrate", paths, competing_archive)
    assert migrated.returncode == 0, migrated.stderr
    assert migrations.current_version(paths) == migrations.target_version()


def test_failed_migration_keeps_exports_out_until_backup_is_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "合成数据 #100%")
    archive = tmp_path / "export.zip"
    restoring = Event()
    resume = Event()
    restore_database = migrations._restore_database

    def fail_with_partial_ddl(config: Config, _revision: str) -> None:
        config.attributes["connection"].exec_driver_sql("CREATE TABLE partial_upgrade(id INTEGER)")
        raise RuntimeError("synthetic migration failure")

    def pause_restore(backup: Path, database: Path) -> None:
        restoring.set()
        assert resume.wait(timeout=30)
        restore_database(backup, database)

    monkeypatch.setattr(migrations.command, "upgrade", fail_with_partial_ddl)
    monkeypatch.setattr(migrations, "_restore_database", pause_restore)
    with IdentityService(paths).acquire_lock(), ThreadPoolExecutor(max_workers=1) as executor:
        migration = executor.submit(prepare_database, paths, CLOCK)
        try:
            assert restoring.wait(timeout=10)
            contender = _run_operation("export", paths, archive)
            assert contender.returncode == 1, contender.stderr
            assert "数据库正忙" in contender.stderr
            assert not archive.exists()
        finally:
            resume.set()
        with pytest.raises(MigrationError, match="已从迁移前备份恢复"):
            migration.result(timeout=5)
        exported = _run_operation("export", paths, archive)
        assert exported.returncode == 0, exported.stderr
    with closing(sqlite3.connect(paths.database_file)) as database:
        assert database.execute("SELECT name FROM sqlite_master").fetchall() == []
