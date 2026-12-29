"""Stage a confirmed console transfer for one offline restore at startup (D578)."""

import tempfile
from pathlib import Path

from loguru import logger

from aureus.common import AureusPaths, Clock, ConfigError
from aureus.core.database_operation import DatabaseOperationBusyError
from aureus.core.portability import (
    Group,
    ImportResult,
    IncompleteRollbackError,
    PortabilityError,
    inspect_package,
    restore_selected_groups,
)

__all__ = [
    "Group",
    "PendingImportError",
    "apply_pending_import",
    "has_pending_import",
    "inspect_package",
    "queue_import",
    "report_import",
]

_ARCHIVE = "package.zip"
_SELECTION = "groups.txt"


class PendingImportError(PortabilityError):
    """A confirmed transfer already owns the next startup."""


def has_pending_import(paths: AureusPaths) -> bool:
    """Check the published and the claimed state without inspecting user files."""
    return paths.pending_import_dir.exists() or paths.applying_import_dir.exists()


def queue_import(paths: AureusPaths, archive: Path, groups: list[Group]) -> None:
    """Publish the verified upload and its selection together on the same volume."""
    if has_pending_import(paths):
        raise PendingImportError("已有待导入的数据包，请重启后再试。")
    available = inspect_package(archive)
    if not groups or len(groups) != len(set(groups)) or not set(groups).issubset(available):
        raise PortabilityError("请选择数据包中实际包含的内容。")
    try:
        with tempfile.TemporaryDirectory(prefix=".queue-import-", dir=paths.data_dir) as folder:
            staged = Path(folder) / "pending"
            staged.mkdir()
            (staged / _SELECTION).write_text("\n".join(groups), encoding="utf-8")
            archive.rename(staged / _ARCHIVE)
            staged.rename(paths.pending_import_dir)
    except OSError as error:
        if has_pending_import(paths):
            raise PendingImportError("已有待导入的数据包，请重启后再试。") from error
        raise PortabilityError("无法暂存数据包，请检查数据目录的写入权限。") from error


def apply_pending_import(paths: AureusPaths, clock: Clock) -> ImportResult | None:
    """Claim once under the instance lock. A killed restore must never replay itself."""
    applying = paths.applying_import_dir
    pending = paths.pending_import_dir
    if applying.exists():
        raise ConfigError("上次数据导入中断，请检查数据目录中的 .applying-import 和备份后再启动。")
    if not pending.exists():
        return None

    from aureus.web.session import revoke_imported_sessions

    if pending.is_symlink() or pending.is_junction() or not pending.is_dir():
        raise ConfigError("待导入目录无效，请检查数据目录。")
    pending.rename(applying)
    archive = applying / _ARCHIVE
    selection = applying / _SELECTION
    needs_recovery = False
    try:
        groups = selection.read_text(encoding="utf-8").splitlines()
        return restore_selected_groups(paths, archive, clock, groups, revoke_imported_sessions)
    except IncompleteRollbackError as error:
        needs_recovery = True
        raise ConfigError(
            "数据导入回滚未完成，请从 data/.import-*/old 和导入前的备份核对并恢复原文件。"
        ) from error
    except (PortabilityError, DatabaseOperationBusyError, OSError, UnicodeError) as error:
        raise ConfigError(
            f"数据导入失败（{type(error).__name__}），请核对备份和数据包，重新启动后再试。"
        ) from error
    finally:
        if not needs_recovery:
            archive.unlink(missing_ok=True)
            selection.unlink(missing_ok=True)
            applying.rmdir()


def report_import(result: ImportResult | None) -> None:
    """Report the offline result once the normal startup log is available."""
    if result is None:
        return
    logger.info("数据导入完成，已恢复 {} 个文件", result.file_count)
    if result.plugin_conflicts or result.plugin_ui_issues:
        logger.warning(
            "导入时跳过 {} 个冲突插件，{} 个插件界面不可用，请检查插件页",
            len(result.plugin_conflicts),
            len(result.plugin_ui_issues),
        )
