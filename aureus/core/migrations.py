"""数据库迁移基础：检查已记录版本并创建迁移前 SQLite 备份。"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from aureus.common import AureusPaths, Clock
from aureus.core.database_operation import DatabaseOperationBusyError, database_operation_lock
from aureus.core.migration_schema import validate_schema
from aureus.core.snapshots import (
    MIGRATION_BACKUP_PREFIX,
    MIGRATION_BACKUP_SUFFIX,
    prune_migration_backups,
)

_BASELINE_REVISION = "0001_baseline"


class DatabaseVersionError(RuntimeError):
    """数据库版本比当前软件新，或数据库记录了未知版本。"""


class MigrationError(RuntimeError):
    """迁移准备或数据库备份失败。"""


@dataclass(frozen=True)
class MigrationResult:
    """一次数据库版本准备结果。"""

    from_version: str | None
    to_version: str
    backup_path: Path | None
    fresh: bool


def prepare_database(
    paths: AureusPaths, clock: Clock, *, max_snapshot_bytes: int | None = None
) -> MigrationResult:
    """备份数据库，按需标记现有基线，再升级到目标版本。"""
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        with database_operation_lock(paths.database_file):
            return _prepare_database(paths, clock, max_snapshot_bytes=max_snapshot_bytes)
    except DatabaseOperationBusyError as error:
        raise MigrationError(str(error)) from error


def _prepare_database(
    paths: AureusPaths, clock: Clock, *, max_snapshot_bytes: int | None
) -> MigrationResult:
    database = paths.database_file
    version = _read_version(database, mode="rwc")
    head = target_version()
    if version == head:
        return MigrationResult(version, head, None, False)

    existing_baseline = version is None and bool(_schema_objects(database))
    fresh = version is None and not existing_baseline
    if existing_baseline:
        validate_baseline(paths)

    backup_path = backup_database(paths, clock)
    try:
        if existing_baseline:
            stamp_baseline(paths)
        if not existing_baseline or head != _BASELINE_REVISION:
            _upgrade_database(database, head)
    except (Exception, KeyboardInterrupt) as error:
        try:
            _restore_database(backup_path, database)
        except (OSError, sqlite3.Error) as restore_error:
            raise MigrationError(
                f"数据库迁移失败（{version or '未初始化'} → {head}，{type(error).__name__}）；"
                f"恢复迁移前备份失败（{type(restore_error).__name__}）。\n"
                f"迁移前备份路径：{backup_path}\n"
                "请先核对当前数据库和迁移前备份，再启动 Aureus。"
            ) from restore_error
        if isinstance(error, KeyboardInterrupt):
            raise
        raise MigrationError(
            f"数据库迁移失败（{version or '未初始化'} → {head}，{type(error).__name__}），"
            f"已从迁移前备份恢复：{backup_path}"
        ) from error
    if max_snapshot_bytes is not None:
        prune_migration_backups(paths.snapshots_dir, max_snapshot_bytes)
    return MigrationResult(version, head, backup_path, fresh)


def current_version(paths: AureusPaths) -> str | None:
    """读取数据库版本；数据库不存在或尚无版本表时返回 None。"""
    database = paths.database_file
    if not database.is_file():
        return None
    return _read_version(database, mode="ro")


def _read_version(database: Path, *, mode: Literal["ro", "rwc"]) -> str | None:
    """仅在持锁准备时允许 SQLite 建库或回滚强退遗留的热日志（D392）。"""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode={mode}", uri=True)) as connection:
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()
            if table is None:
                return None
            rows = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    except sqlite3.Error as error:
        raise MigrationError(f"无法读取数据库迁移版本：{error}") from error

    if len(rows) != 1 or not isinstance(rows[0][0], str):
        raise DatabaseVersionError("数据库迁移版本表无效或包含多个版本，拒绝启动。")
    version = rows[0][0]
    script = ScriptDirectory.from_config(_alembic_config())
    try:
        revision = script.get_revision(version)
    except CommandError:
        revision = None
    if revision is None or revision.revision != version:
        raise DatabaseVersionError(f"数据库版本 {version!r} 比软件新或无法识别，拒绝降级启动。")
    return version


def target_version() -> str:
    """返回当前软件配置的唯一目标迁移版本。"""
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    if head is None:
        raise MigrationError("Alembic 未配置唯一目标版本。")
    return head


def backup_database(paths: AureusPaths, clock: Clock) -> Path:
    """使用 SQLite 在线备份接口创建不覆盖既有文件的快照。"""
    source_path = paths.database_file
    if not source_path.is_file():
        raise MigrationError(f"迁移前数据库不存在，无法备份：{source_path}")
    stamp = clock.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_name = f"{MIGRATION_BACKUP_PREFIX}{stamp}"
    backup_path = paths.snapshots_dir / f"{backup_name}{MIGRATION_BACKUP_SUFFIX}"
    created = False
    try:
        paths.snapshots_dir.mkdir(parents=True, exist_ok=True)
        suffix = 1
        while True:
            try:
                with backup_path.open("xb"):
                    created = True
                break
            except FileExistsError:
                backup_path = (
                    paths.snapshots_dir / f"{backup_name}-{suffix}{MIGRATION_BACKUP_SUFFIX}"
                )
                suffix += 1
        with (
            closing(sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(backup_path)) as target,
        ):
            source.backup(target)
    except (OSError, sqlite3.Error) as error:
        if created:
            backup_path.unlink(missing_ok=True)
        raise MigrationError(f"创建迁移前数据库备份失败：{error}") from error
    return backup_path


def validate_baseline(paths: AureusPaths) -> None:
    """Check a current unversioned database before it is stamped."""
    database = paths.database_file
    if not database.is_file():
        raise MigrationError(f"现有数据库不存在，无法核对基线：{database}")
    engine = create_engine(URL.create("sqlite", database=str(database)), poolclass=NullPool)
    try:
        with engine.connect() as connection:
            validate_schema(connection)
    except ValueError as error:
        raise MigrationError(f"现有数据库不符合 canonical baseline：{error}") from error
    finally:
        engine.dispose()


def stamp_baseline(paths: AureusPaths) -> None:
    """Stamp a verified current schema without executing baseline DDL."""
    validate_baseline(paths)
    config = _alembic_config()
    config.attributes["connection"] = _migration_connection(paths.database_file)
    try:
        command.stamp(config, _BASELINE_REVISION)
    except Exception as error:
        raise MigrationError(f"标记现有数据库基线失败：{error}") from error
    finally:
        connection = config.attributes.pop("connection")
        engine = connection.info.pop("migration_engine")
        connection.close()
        engine.dispose()


def _migration_connection(database: Path):
    engine = create_engine(URL.create("sqlite", database=str(database)), poolclass=NullPool)
    connection = engine.connect()
    connection.info["migration_engine"] = engine
    return connection


def _schema_objects(database: Path) -> set[tuple[str, str]]:
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as connection:
            return {
                (row[0], row[1])
                for row in connection.execute(
                    "SELECT type, name FROM sqlite_master "
                    "WHERE name NOT GLOB 'sqlite_*' AND name <> 'alembic_version'"
                )
            }
    except sqlite3.Error as error:
        raise MigrationError(f"无法检查数据库 schema：{error}") from error


def _upgrade_database(database: Path, revision: str) -> None:
    config = _alembic_config()
    connection = _migration_connection(database)
    config.attributes["connection"] = connection
    try:
        command.upgrade(config, revision)
    finally:
        config.attributes.pop("connection", None)
        engine = connection.info.pop("migration_engine")
        connection.close()
        engine.dispose()


def _restore_database(backup_path: Path, database: Path) -> None:
    with (
        closing(sqlite3.connect(f"{backup_path.as_uri()}?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(database)) as target,
    ):
        source.backup(target)


def _alembic_config() -> Config:
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[2] / "migrations")
    )
    return config
