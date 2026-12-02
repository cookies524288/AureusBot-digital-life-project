"""数据库版本查看和升级命令。"""

import argparse
from collections.abc import Callable

from aureus.common import AureusPaths, SystemClock
from aureus.core.migrations import (
    DatabaseVersionError,
    MigrationError,
    current_version,
    prepare_database,
    target_version,
)
from aureus.identity import IdentityService, SingleInstanceLockError

EXIT_OK = 0
EXIT_FAILURE = 1


def run_db_command(
    args: argparse.Namespace,
    paths: AureusPaths,
    write: Callable[[str], None] = print,
    write_error: Callable[[str], None] | None = None,
) -> int:
    """执行数据库版本查询或升级。"""
    report_error = write_error or write
    try:
        desired = target_version()
        if args.action == "current":
            version = current_version(paths)
            write(f"当前版本：{version or '未初始化'}")
            write(f"目标版本：{desired}")
            return EXIT_OK

        with IdentityService(paths).acquire_lock():
            result = prepare_database(paths, SystemClock())
    except DatabaseVersionError as error:
        report_error(f"数据库版本不兼容：{error}")
        return EXIT_FAILURE
    except MigrationError as error:
        report_error(f"数据库迁移失败：{error}")
        return EXIT_FAILURE
    except SingleInstanceLockError as error:
        report_error(f"错误：{error}")
        return EXIT_FAILURE

    write(f"原版本：{result.from_version or '未初始化'}")
    write(f"当前版本：{result.to_version}")
    write(f"目标版本：{desired}")
    write(f"备份路径：{result.backup_path or '无需备份'}")
    return EXIT_OK
