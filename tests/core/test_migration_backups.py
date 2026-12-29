"""迁移备份预算规则只管理迁移器命名的合成数据库。"""

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from loguru import logger

from aureus.common import AureusPaths, ManualClock
from aureus.core.migrations import prepare_database
from aureus.core.snapshots import prune_migration_backups

CLOCK = ManualClock(datetime(2026, 12, 2, tzinfo=UTC))


def make_backup(folder: Path, name: str, size: int, age_rank: int) -> Path:
    path = folder / name
    path.write_bytes(b"x" * size)
    os.utime(path, (1_000_000 + age_rank, 1_000_000 + age_rank))
    return path


def migration_backup_name(index: int, *, suffix: str = "") -> str:
    return f"aureus-before-migration-20261201-0000{index:02d}-000000{suffix}.db"


def test_migration_backups_keep_latest_five_even_when_over_budget(tmp_path: Path) -> None:
    backups = [
        make_backup(tmp_path, migration_backup_name(index), 100, index) for index in range(1, 7)
    ]
    other_db = make_backup(tmp_path, "other.db", 1000, 0)
    archive = make_backup(tmp_path, "before-import.zip", 1000, 0)

    removed, total = prune_migration_backups(tmp_path, 250)

    assert removed == [backups[0]]
    assert total == 500
    assert not backups[0].exists()
    assert all(path.exists() for path in backups[1:])
    assert other_db.exists() and archive.exists()


def test_migration_backups_below_budget_are_untouched(tmp_path: Path) -> None:
    backups = [
        make_backup(tmp_path, migration_backup_name(index), 100, index) for index in range(1, 8)
    ]

    removed, total = prune_migration_backups(tmp_path, 1000)

    assert removed == []
    assert total == 700
    assert all(path.exists() for path in backups)


def test_migration_backups_report_excess_without_deleting_minimum(tmp_path: Path) -> None:
    backups = [
        make_backup(tmp_path, migration_backup_name(index), 100, index) for index in range(1, 6)
    ]

    warnings: list[str] = []
    handler = logger.add(warnings.append, level="WARNING")
    try:
        removed, total = prune_migration_backups(tmp_path, 250)
    finally:
        logger.remove(handler)

    assert removed == []
    assert total == 500
    assert all(path.exists() for path in backups)
    assert any(
        "迁移备份仍超出空间预算（500 > 250 字节）；最新 5 份备份保留" in line for line in warnings
    )


def test_non_matching_database_names_are_not_managed(tmp_path: Path) -> None:
    other_files = [
        make_backup(tmp_path, "aureus-before-migration-other.db", 1000, 0),
        make_backup(tmp_path, "aureus-before-migration-not-a-db.txt", 1000, 0),
        make_backup(tmp_path, "aureus-before-migration-12.zip", 1000, 0),
        make_backup(tmp_path, "user-database.db", 1000, 0),
    ]

    removed, total = prune_migration_backups(tmp_path, 0)

    assert removed == []
    assert total == 0
    assert all(path.exists() for path in other_files)


@pytest.mark.skipif(sys.platform != "win32", reason="验证 Windows 打开文件阻止删除")
def test_migration_backup_open_in_windows_is_skipped(tmp_path: Path) -> None:
    backups = [
        make_backup(tmp_path, migration_backup_name(index), 100, index) for index in range(1, 8)
    ]
    with backups[0].open("rb"):
        removed, total = prune_migration_backups(tmp_path, 250)
    assert removed == [backups[1]]
    assert total == 600
    assert backups[0].exists() and all(path.exists() for path in backups[2:])


def test_same_time_migration_backups_sort_numeric_suffixes(tmp_path: Path) -> None:
    backups = [
        make_backup(tmp_path, migration_backup_name(1, suffix=f"-{suffix}"), 100, 0)
        for suffix in range(6, 12)
    ]
    removed, total = prune_migration_backups(tmp_path, 500)
    assert removed == [backups[0]]
    assert total == 500
    assert all(path.exists() for path in backups[1:])


def test_migration_backups_use_generated_time_when_file_mtimes_are_reversed(
    tmp_path: Path,
) -> None:
    older = make_backup(tmp_path, "aureus-before-migration-20261201-000001-000000.db", 100, 7)
    newer = make_backup(tmp_path, "aureus-before-migration-20261201-000002-000000.db", 100, 1)
    newer_collision = make_backup(
        tmp_path, "aureus-before-migration-20261201-000002-000000-1.db", 100, 0
    )
    later = make_backup(tmp_path, "aureus-before-migration-20261201-000003-000000.db", 100, 6)
    latest = make_backup(tmp_path, "aureus-before-migration-20261201-000004-000000.db", 100, 2)
    newest = make_backup(tmp_path, "aureus-before-migration-20261201-000005-000000.db", 100, 3)

    removed, total = prune_migration_backups(tmp_path, 500)

    assert removed == [older]
    assert total == 500
    assert all(path.exists() for path in (newer, newer_collision, later, latest, newest))


def test_successful_migration_prunes_only_old_backups_with_injected_budget(
    tmp_path: Path,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.snapshots_dir.mkdir(parents=True)
    old_backups = [
        make_backup(paths.snapshots_dir, migration_backup_name(index), 100, index)
        for index in range(1, 6)
    ]
    other_db = make_backup(paths.snapshots_dir, "user-database.db", 1000, 0)
    before_import = make_backup(paths.snapshots_dir, "before-import-old.zip", 1000, 0)

    result = prepare_database(paths, CLOCK, max_snapshot_bytes=250)

    assert result.backup_path is not None and result.backup_path.exists()
    migration_backups = sorted(paths.snapshots_dir.glob("aureus-before-migration-*.db"))
    assert len(migration_backups) == 5
    assert not old_backups[0].exists()
    assert all(path.exists() for path in old_backups[1:])
    assert other_db.exists() and before_import.exists()
