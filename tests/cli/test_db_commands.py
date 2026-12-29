"""数据库版本命令测试只使用临时合成数据根目录。"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.cli import db_command
from aureus.cli.main import main
from aureus.common import AureusPaths, Clock, ManualClock
from aureus.core.database_operation import database_operation_lock
from aureus.core.migrations import MigrationResult, prepare_database, target_version
from aureus.identity import IdentityService, SingleInstanceLockError

NOW = datetime(2026, 1, 2, tzinfo=UTC)


@pytest.fixture
def paths(tmp_path: Path) -> AureusPaths:
    return AureusPaths(tmp_path / "home")


def test_db_current_is_read_only_for_missing_database(paths: AureusPaths, capsys) -> None:
    assert main(["--home", str(paths.home), "db", "current"]) == 0
    output = capsys.readouterr().out
    assert "当前版本：未初始化" in output
    assert f"目标版本：{target_version()}" in output
    assert not paths.database_file.exists()
    assert not paths.snapshots_dir.exists()


def test_db_current_reports_existing_version_without_mutation(paths: AureusPaths, capsys) -> None:
    paths.data_dir.mkdir(parents=True)
    with sqlite3.connect(paths.database_file) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (target_version(),))

    before = paths.database_file.read_bytes()
    with IdentityService(paths).acquire_lock():
        assert main(["--home", str(paths.home), "db", "current"]) == 0
    output = capsys.readouterr().out
    assert f"当前版本：{target_version()}" in output
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


def test_db_upgrade_baselines_synthetic_database_and_reports_backup(
    paths: AureusPaths, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    def prepare_under_lock(
        database_paths: AureusPaths, clock: Clock, *, max_snapshot_bytes: int
    ) -> MigrationResult:
        assert clock is not None
        assert max_snapshot_bytes == 1024 * 1024
        with pytest.raises(SingleInstanceLockError), IdentityService(database_paths).acquire_lock():
            pytest.fail("迁移必须持有实例锁")
        return prepare_database(database_paths, clock, max_snapshot_bytes=max_snapshot_bytes)

    monkeypatch.setattr(db_command, "prepare_database", prepare_under_lock)
    monkeypatch.setattr(db_command, "SystemClock", lambda: ManualClock(NOW))
    paths.config_dir.mkdir(parents=True)
    paths.runtime_config_file.write_text("[snapshots]\nmax_total_megabytes = 1\n", encoding="utf-8")
    assert main(["--home", str(paths.home), "db", "upgrade"]) == 0
    output = capsys.readouterr().out
    with IdentityService(paths).acquire_lock() as lock:
        assert lock.is_locked
    assert "原版本：未初始化" in output
    assert f"当前版本：{target_version()}" in output
    backup = paths.snapshots_dir / "aureus-before-migration-20260102-000000-000000.db"
    assert f"备份路径：{backup}" in output
    assert backup.is_file()
    with sqlite3.connect(paths.database_file) as connection:
        version = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert version == target_version()


def test_db_current_rejects_unknown_revision_without_mutation(paths: AureusPaths, capsys) -> None:
    paths.data_dir.mkdir(parents=True)
    with sqlite3.connect(paths.database_file) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('unknown-revision')")

    before = paths.database_file.read_bytes()
    assert main(["--home", str(paths.home), "db", "current"]) == 1
    assert "数据库版本不兼容：" in capsys.readouterr().err
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


def test_db_upgrade_rejects_unknown_schema_without_mutation(paths: AureusPaths, capsys) -> None:
    paths.data_dir.mkdir(parents=True)
    with sqlite3.connect(paths.database_file) as connection:
        connection.execute("CREATE TABLE unrelated_data (value TEXT)")
        connection.execute("INSERT INTO unrelated_data VALUES ('keep this row')")

    before = paths.database_file.read_bytes()
    assert main(["--home", str(paths.home), "db", "upgrade"]) == 1
    with IdentityService(paths).acquire_lock() as lock:
        assert lock.is_locked
    assert "数据库迁移失败：" in capsys.readouterr().err
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


def test_db_upgrade_rejects_lock_conflict_before_migration(
    paths: AureusPaths, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths.data_dir.mkdir(parents=True)
    with sqlite3.connect(paths.database_file) as connection:
        connection.execute("CREATE TABLE synthetic_data (value TEXT)")
        connection.execute("INSERT INTO synthetic_data VALUES ('keep this row')")
    before = paths.database_file.read_bytes()

    def unexpected_prepare(database_paths: AureusPaths, clock: Clock) -> MigrationResult:
        pytest.fail("实例锁冲突时不能调用迁移")

    monkeypatch.setattr(db_command, "prepare_database", unexpected_prepare)
    with IdentityService(paths).acquire_lock():
        assert main(["--home", str(paths.home), "db", "upgrade"]) == 1
    assert "错误：另一个 Aureus 实例正在运行" in capsys.readouterr().err
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


def test_db_upgrade_reports_busy_when_export_holds_database_operation_lock(
    paths: AureusPaths, capsys
) -> None:
    paths.data_dir.mkdir(parents=True)
    with sqlite3.connect(paths.database_file) as connection:
        connection.execute("CREATE TABLE synthetic_data (value TEXT)")
    with database_operation_lock(paths.database_file):
        assert main(["--home", str(paths.home), "db", "upgrade"]) == 1

    error_output = capsys.readouterr().err
    assert "数据库迁移失败" in error_output
    assert "数据库正忙" in error_output
    assert not paths.snapshots_dir.exists()


def test_db_upgrade_rejects_invalid_config_without_backing_up(paths: AureusPaths, capsys) -> None:
    paths.config_dir.mkdir(parents=True)
    paths.runtime_config_file.write_text("[snapshots]\nmax_total_megabytes = 0\n", encoding="utf-8")

    assert main(["--home", str(paths.home), "db", "upgrade"]) == 1
    assert "max_total_megabytes" in capsys.readouterr().err
    assert not paths.snapshots_dir.exists()


def test_db_upgrade_uses_default_snapshot_budget(paths: AureusPaths, capsys, monkeypatch) -> None:
    captured: list[int] = []

    def prepare_with_default_budget(
        database_paths: AureusPaths, clock: Clock, *, max_snapshot_bytes: int
    ) -> MigrationResult:
        captured.append(max_snapshot_bytes)
        return prepare_database(database_paths, clock, max_snapshot_bytes=max_snapshot_bytes)

    monkeypatch.setattr(db_command, "prepare_database", prepare_with_default_budget)
    assert main(["--home", str(paths.home), "db", "upgrade"]) == 0
    assert captured == [1024 * 1024 * 1024]
    assert "备份路径：" in capsys.readouterr().out
