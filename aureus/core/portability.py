"""导出与导入（D45，14 号文档第 4 节）：把数据根目录里值得带走的东西打成一个 zip。

不含密钥（secrets.vault、secrets.key、.env，D36）、单实例锁和它的 PID 标记、快照；
日志默认不含。数据库用 SQLite 自带的在线备份接口取一致的副本，不直接复制可能正在写的文件。
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from aureus import __version__
from aureus.common import AureusPaths, Clock
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.plugin_manifest import (
    BUILTIN_PLUGIN_IDS,
    PLUGIN_ID_PATTERN,
    inspect_plugin_package,
)
from aureus.common.plugin_state import (
    PLUGIN_STATE_FILENAME,
    package_digest,
)
from aureus.core.database_operation import DatabaseOperationBusyError, database_operation_lock
from aureus.core.migrations import DatabaseVersionError, MigrationError, current_version
from aureus.identity import IdentityService, SingleInstanceLockError

# 导出包的格式版本。以后改了包的结构就加一；导入时遇到比它新的包要拒绝（D45 第 3 条）。
EXPORT_FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
# 单实例锁和它的 PID 标记只代表一次运行，导出包不带（D45、D144）。
LOCK_MARKER_NAMES = ("aureus.lock", "aureus.lock.pid")

# 导入包的资源上限（审查 H1）。manifest 在包里，校验值只能发现损坏，拦不住
# 「声明一个巨大文件」的包，所以导入前先按声明的大小和条目数拒绝，不去解压。
MAX_ENTRY_COUNT = 10_000
MAX_FILE_BYTES = 2 * 1024**3
MAX_TOTAL_BYTES = 4 * 1024**3
MAX_MANIFEST_BYTES = 16 * 1024**2
# 读包和写暂存文件时每次处理的字节数，内存里同时只放这么多。
COPY_CHUNK_BYTES = 1024**2


class PortabilityError(Exception):
    """导出或导入失败。消息是中文，说明原因。"""


class IncompleteRollbackError(PortabilityError):
    """Original files are still displaced. Do not open the partially restored home."""


@dataclass(frozen=True)
class ExportResult:
    """一次导出的结果。"""

    archive: Path
    file_count: int
    total_bytes: int


def _database_copy(paths: AureusPaths) -> tuple[bytes, dict[Path, bytes | None]]:
    """Use the portable DELETE-mode copy (D121) as the authority for linked media."""
    database_file = paths.database_file
    handle, name = tempfile.mkstemp(prefix=".export-", suffix=".db", dir=database_file.parent)
    os.close(handle)
    copy_path = Path(name)
    try:
        uri = f"{database_file.as_uri()}?mode=ro"
        with closing(sqlite3.connect(copy_path)) as copy:
            with closing(sqlite3.connect(uri, uri=True)) as source:
                source.backup(copy)
            row = copy.execute("PRAGMA journal_mode = DELETE").fetchone()
            if row is None or str(row[0]).lower() != "delete":
                raise sqlite3.OperationalError("导出副本没有切换到 DELETE 日志模式")
            try:
                originals = InboxMediaFiles(paths.inbox_media_dir, MAX_FILE_BYTES).snapshot(copy)
            except ValueError as error:
                raise PortabilityError(f"导出收件箱图片原件失败：{error}") from error
        return copy_path.read_bytes(), originals
    finally:
        copy_path.unlink(missing_ok=True)


def _files_under(folder: Path, *, include_hidden: bool = True) -> list[Path]:
    """文件夹里所有普通文件，按名字排序；文件夹不存在时返回空。"""
    if not folder.is_dir():
        return []
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file()
        and (
            include_hidden
            or not any(part.startswith(".") for part in path.relative_to(folder).parts)
        )
    )


def exportable_paths(
    paths: AureusPaths, *, include_logs: bool, include_plugins: bool = True
) -> list[Path]:
    """数据根目录里所有可以导出的文件（只列出，不读内容），按位置排序。

    符号链接和指到数据根目录之外的文件一律跳过：不能因为数据根目录里有个链接，
    就把别处的东西悄悄带进包里。导入时也用它判断目标里有没有已有的数据。
    """
    home = paths.home.resolve()
    lock_markers = {paths.home / name for name in LOCK_MARKER_NAMES}
    candidates = [paths.runtime_config_file, paths.identity_file, paths.models_config_file]
    folders = [
        paths.diary_dir,
        paths.memory_dir,
        paths.skills_dir,
    ]
    if include_logs:
        folders.append(paths.log_dir)
    for folder in folders:
        candidates.extend(_files_under(folder))
    for folder in (paths.inbox_media_dir, paths.avatar_dir):
        candidates.extend(_files_under(folder, include_hidden=False))
    if include_plugins:
        candidates.extend(_plugin_export_paths(paths.plugins_dir))
    candidates.extend(_theme_export_paths(paths.themes_dir))
    candidates.append(paths.database_file)
    return [
        path
        for path in candidates
        if path.is_file()
        and not path.is_symlink()
        and path.resolve().is_relative_to(home)
        and path not in lock_markers
    ]


def _theme_export_paths(themes_dir: Path) -> list[Path]:
    """只携带可移植的材质目录，排除隐藏的安装暂存路径和链接。"""
    if not themes_dir.is_dir() or themes_dir.is_symlink() or themes_dir.is_junction():
        return []
    files: list[Path] = []
    for parent, directories, filenames in themes_dir.walk():
        directories[:] = sorted(
            name
            for name in directories
            if not name.startswith(".") and not (parent / name).is_junction()
        )
        for name in sorted(filenames):
            file = parent / name
            if file.is_file() and _theme_member(file.relative_to(themes_dir.parent).as_posix()):
                files.append(file)
    return files


def _plugin_directories(plugins_dir: Path) -> Iterator[Path]:
    """List local package IDs without opening their files or reading grants."""
    if not plugins_dir.is_dir() or plugins_dir.is_symlink() or plugins_dir.is_junction():
        return
    for package in sorted(plugins_dir.iterdir()):
        if not _valid_plugin_id(package.name) or not package.is_dir():
            continue
        if package.is_symlink() or package.is_junction():
            continue
        yield package


def _plugin_export_paths(plugins_dir: Path) -> list[Path]:
    """D280：只导出形式化插件目录，不导出授权/启用状态文件。"""
    files: list[Path] = []
    for package in _plugin_directories(plugins_dir):
        contents = list(package.rglob("*"))
        if not any(path.is_symlink() or path.is_junction() for path in contents):
            files.extend(path for path in contents if path.is_file())
    return files


def collect_export_files(
    paths: AureusPaths, *, include_logs: bool, include_plugins: bool = True
) -> dict[str, bytes]:
    """收集要导出的文件：包内的相对路径（用 /）到内容。

    Args:
        paths: 数据根目录的路径集合。
        include_logs: 是否带上日志。
        include_plugins: Include installed plugin files, never local grants.

    Returns:
        包内路径到内容。数据库是一致的副本。

    Raises:
        OSError: 读文件失败。
        sqlite3.Error: 备份数据库失败（比如文件不是数据库）。
        DatabaseOperationBusyError: 另一个数据库导出或迁移正在进行。
        PortabilityError: A linked original cannot be verified against the database copy.
    """
    lock = (
        database_operation_lock(paths.database_file) if paths.data_dir.is_dir() else nullcontext()
    )
    with lock:
        return _collect_export_files(
            paths, include_logs=include_logs, include_plugins=include_plugins
        )


def _collect_export_files(
    paths: AureusPaths, *, include_logs: bool, include_plugins: bool = True
) -> dict[str, bytes]:
    """Caller holds the operation lock when the data directory exists."""
    selected = exportable_paths(paths, include_logs=include_logs, include_plugins=include_plugins)
    files: dict[Path, bytes | None] = {}
    if paths.database_file in selected:
        database, files = _database_copy(paths)
        files[paths.database_file] = database
    for path in selected:
        # A previously selected file may already be evicted in the snapshot.
        if path not in files:
            files[path] = path.read_bytes()
    return {
        path.relative_to(paths.home).as_posix(): data
        for path, data in files.items()
        if data is not None
    }


def build_manifest(
    files: dict[str, bytes], clock: Clock, *, include_logs: bool
) -> dict[str, object]:
    """生成 manifest：格式版本、软件版本、导出时间，以及每个文件的大小和 sha256。"""
    return {
        "export_format_version": EXPORT_FORMAT_VERSION,
        "software_version": __version__,
        "exported_at": clock.now().isoformat(),
        "includes_logs": include_logs,
        "files": [
            {"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in sorted(files.items())
        ],
    }


def export_data(
    paths: AureusPaths,
    archive: Path,
    clock: Clock,
    *,
    include_logs: bool = False,
    include_plugins: bool | Literal["list"] = True,
) -> ExportResult:
    """把数据导出成 zip。

    先写到同目录的独立暂存区，写完再独占目标路径，避免留下半成品。

    Args:
        paths: 数据根目录的路径集合。
        archive: 要写的 zip 文件。已经存在时拒绝，不覆盖。
        clock: 时钟，导出时间从它取。
        include_logs: 是否带上日志。
        include_plugins: True includes files, "list" records only IDs and False omits both.

    Returns:
        导出结果。

    Raises:
        PortabilityError: 目标文件已存在，或读写数据失败。
    """
    if archive.exists() or archive.is_symlink():
        raise PortabilityError(f"{archive} 已经存在，不覆盖；请换一个文件名。")
    try:
        files = collect_export_files(
            paths, include_logs=include_logs, include_plugins=include_plugins is True
        )
        installed_plugins = None
        if include_plugins == "list":
            installed_plugins = [
                package.name
                for package in _plugin_directories(paths.plugins_dir)
                if package.name not in BUILTIN_PLUGIN_IDS
            ]
    except DatabaseOperationBusyError as error:
        raise PortabilityError(str(error)) from error
    except (OSError, sqlite3.Error) as error:
        raise PortabilityError(f"读取数据时出错（{type(error).__name__}）：{error}") from error
    return _publish_export(
        archive, files, clock, include_logs=include_logs, installed_plugins=installed_plugins
    )


def _publish_export(
    archive: Path,
    files: dict[str, bytes],
    clock: Clock,
    *,
    include_logs: bool,
    installed_plugins: list[str] | None = None,
    automatic_backup: bool = False,
) -> ExportResult:
    """Publish only bundles accepted by the same reader that will restore them."""
    manifest = build_manifest(files, clock, include_logs=include_logs)
    if installed_plugins is not None:
        manifest["installed_plugins"] = installed_plugins
    try:
        with tempfile.TemporaryDirectory(prefix=".export-", dir=archive.parent) as work:
            partial = Path(work) / "archive.part"
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
                for name, data in files.items():
                    bundle.writestr(name, data)
            _verify_package(
                partial, backup_paths=AureusPaths(Path(work)) if automatic_backup else None
            )
            # Windows 的 rename 会拒绝覆盖，且能在不支持硬链接的移动盘上使用。
            # POSIX 的 rename 会覆盖已有目标，用同卷硬链接独占最终路径。
            if os.name == "nt":
                partial.rename(archive)
            else:
                os.link(partial, archive)
    except FileExistsError as error:
        raise PortabilityError(f"{archive} 已经存在，不覆盖；请换一个文件名。") from error
    except OSError as error:
        raise PortabilityError(f"写导出包时出错（{type(error).__name__}）：{error}") from error
    return ExportResult(archive, len(files), sum(len(data) for data in files.values()))


@dataclass(frozen=True)
class ImportResult:
    """一次导入的结果。"""

    file_count: int
    backup: Path | None  # 覆盖前备份的位置；没覆盖任何东西时是 None
    plugin_conflicts: tuple[str, ...] = ()
    plugin_restore_skipped: tuple[str, ...] = ()
    plugin_ui_issues: tuple[tuple[str, str], ...] = ()


# 导入时只允许写到这几个文件和文件夹（D45 第 4 条）。密钥文件不在其中，包里带了也不认。
_DATABASE_MEMBER = "data/aureus.db"
_DATABASE_JOURNALS = tuple(_DATABASE_MEMBER + suffix for suffix in ("-wal", "-shm", "-journal"))
_ALLOWED_FILES = frozenset(
    {
        "config/aureus.toml",
        "config/identity.toml",
        "config/models.toml",
        _DATABASE_MEMBER,
        f"plugins/{PLUGIN_STATE_FILENAME}",
    }
)
_ALLOWED_FOLDERS = (
    "data/diary/",
    "data/memory/",
    "data/skills/",
    "data/logs/",
    "data/media/inbox/",
    "data/avatar/",
)


def _check_member_name(name: str) -> None:
    """包里的路径必须是允许的位置，而且不能绕出数据根目录（zip slip）。"""
    unsafe = (
        not name
        or "\\" in name
        or ":" in name
        or name.startswith("/")
        or any(part in ("", ".", "..") for part in name.split("/"))
    )
    parts = name.split("/")
    plugin_member = (
        len(parts) >= 3
        and parts[0] == "plugins"
        and _valid_plugin_id(parts[1])
        and all(not part.endswith((".", " ")) for part in parts)
    )
    if unsafe or not (
        name in _ALLOWED_FILES
        or name.startswith(_ALLOWED_FOLDERS)
        or plugin_member
        or _theme_member(name)
    ):
        raise PortabilityError(f"导出包里有不允许的路径 {name!r}，拒绝导入。")


def _theme_member(name: str) -> bool:
    parts = name.split("/")
    return (
        len(parts) >= 3
        and parts[0] == "themes"
        and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", parts[1]) is not None
        and parts[1] != "builtin-warm-paper"
        and all(
            part and not part.startswith(".") and not part.endswith((".", " ")) for part in parts
        )
        and (
            Path(parts[-1]).suffix.lower()
            in {
                ".json",
                ".css",
                ".png",
                ".webp",
                ".jpg",
                ".jpeg",
                ".gif",
                ".svg",
                ".woff2",
                ".woff",
                ".ttf",
                ".otf",
            }
            or (len(parts) == 3 and parts[-1] == "README.md")
        )
    )


def _valid_plugin_id(value: str) -> bool:
    return re.fullmatch(PLUGIN_ID_PATTERN, value) is not None


def _manifest_entries(bundle: zipfile.ZipFile) -> list[tuple[str, int, str]]:
    """读 manifest，先查格式版本，再返回 (路径, 大小, sha256) 列表。"""
    try:
        if bundle.getinfo(MANIFEST_NAME).file_size > MAX_MANIFEST_BYTES:
            raise PortabilityError(f"{MANIFEST_NAME} 超过 {MAX_MANIFEST_BYTES} 字节，拒绝导入。")
        manifest = json.loads(bundle.read(MANIFEST_NAME))
        version = manifest["export_format_version"]
    except (TypeError, ValueError, RecursionError, *_MEMBER_READ_ERRORS) as error:
        raise PortabilityError(
            f"导出包里的 {MANIFEST_NAME} 缺失或格式不对（{type(error).__name__}）。"
        ) from error
    if not isinstance(version, int) or isinstance(version, bool):
        raise PortabilityError("manifest 里的 export_format_version 不是整数。")
    if version > EXPORT_FORMAT_VERSION:
        raise PortabilityError(
            f"导出包的格式版本是 {version}，比当前软件认识的 {EXPORT_FORMAT_VERSION} 新。"
            "请先升级软件。"
        )
    try:
        entries = [(item["path"], item["size"], item["sha256"]) for item in manifest["files"]]
    except (KeyError, TypeError) as error:
        raise PortabilityError("manifest 里的文件列表格式不对。") from error
    if len(entries) > MAX_ENTRY_COUNT:
        raise PortabilityError(f"导出包里有 {len(entries)} 个文件，超过上限 {MAX_ENTRY_COUNT}。")
    for name, size, digest in entries:
        is_integer = isinstance(size, int) and not isinstance(size, bool)
        if not (isinstance(name, str) and is_integer and size >= 0 and isinstance(digest, str)):
            raise PortabilityError("manifest 里有格式不对的文件条目。")
        _check_member_name(name)
        if size > MAX_FILE_BYTES:
            raise PortabilityError(
                f"{name} 声明的大小 {size} 字节超过单个文件上限 {MAX_FILE_BYTES}，拒绝导入。"
            )
    if len({name for name, _, _ in entries}) != len(entries):
        raise PortabilityError("manifest 里有重复的路径。")
    total = sum(size for _, size, _ in entries)
    if total > MAX_TOTAL_BYTES:
        raise PortabilityError(f"导出包声明的总大小 {total} 字节超过上限 {MAX_TOTAL_BYTES}。")
    return entries


# 读 zip 成员时可能抛出的错误：成员缺失、压缩数据损坏、不支持的压缩方式或加密、读写失败。
_MEMBER_READ_ERRORS = (
    KeyError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    NotImplementedError,
    RuntimeError,
    OSError,
)


def _open_package(archive: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(archive)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        raise PortabilityError(f"打不开导出包 {archive}（{type(error).__name__}）。") from error


def _check_member(
    bundle: zipfile.ZipFile, name: str, size: int, digest: str, destination: Path | None
) -> None:
    """分块读出一个文件，核对大小和 sha256；destination 不为 None 时同时写到那里。

    分块读是为了内存里同时只放一小块：包里声明的大小再大，也不会把内存吃光。
    """
    hasher = hashlib.sha256()
    try:
        if bundle.getinfo(name).file_size != size:
            raise PortabilityError(f"{name} 的大小和 manifest 不符，包可能损坏。")
        with bundle.open(name) as source:
            sink = destination.open("wb") if destination is not None else None
            try:
                while chunk := source.read(COPY_CHUNK_BYTES):
                    hasher.update(chunk)
                    if sink is not None:
                        sink.write(chunk)
            finally:
                if sink is not None:
                    sink.close()
    except _MEMBER_READ_ERRORS as error:
        raise PortabilityError(
            f"处理导出包里的 {name} 时出错（{type(error).__name__}）：读不出，或暂存目录写不进。"
        ) from error
    if hasher.hexdigest() != digest:
        # 校验值和 manifest 都在同一个包里，改包的人可以一起改：它只能发现损坏，
        # 不能证明来源可信，所以不说“被改过”（审查 H1）。
        raise PortabilityError(
            f"{name} 的校验值和 manifest 不符，包可能损坏。校验值只用于发现损坏，"
            "不能证明来源可信，请只导入自己导出的包。"
        )


def _check_database_version(
    paths: AureusPaths, source: str, *, allow_damaged: bool = False
) -> None:
    """Preserve explicit in-place recovery only for SQLite-confirmed physical damage."""
    try:
        current_version(paths)
    except (DatabaseVersionError, MigrationError) as error:
        cause = error.__cause__
        if (
            allow_damaged
            and isinstance(cause, sqlite3.Error)
            and getattr(cause, "sqlite_errorcode", None)
            in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT)
        ):
            return
        raise PortabilityError(f"{source}的数据库无法导入：{error}") from error


def _verify_package(
    archive: Path, *, backup_paths: AureusPaths | None = None, exact_members: bool = False
) -> list[tuple[str, int, str]]:
    """Verify all members and stage the automatic backup's actual database for preflight."""
    with _open_package(archive) as bundle:
        entries = _manifest_entries(bundle)
        if exact_members and (
            len(bundle.filelist) != len(entries) + 1
            or set(bundle.namelist()) != {MANIFEST_NAME, *(name for name, _, _ in entries)}
        ):
            raise PortabilityError("数据包内容与清单不一致。")
        for name, size, digest in entries:
            destination = None
            if backup_paths is not None and name == _DATABASE_MEMBER:
                backup_paths.data_dir.mkdir()
                destination = backup_paths.database_file
            _check_member(bundle, name, size, digest, destination)
    if backup_paths is not None:
        _check_database_version(backup_paths, "自动备份")
    return entries


Group = Literal["config", "data", "plugins", "logs"]
_GROUPS: tuple[Group, ...] = ("config", "data", "plugins", "logs")


def _member_group(name: str) -> Group | None:
    """Map allowlisted portable members, excluding obsolete plugin grants (D280)."""
    if name.startswith("config/"):
        return "config"
    if name.startswith("data/logs/"):
        return "logs"
    if name.startswith("plugins/"):
        return None if name == f"plugins/{PLUGIN_STATE_FILENAME}" else "plugins"
    return "data"


def inspect_package(archive: Path) -> list[Group]:
    """Expose only the groups available in a fully verified console package."""
    entries = _verify_package(archive, exact_members=True)
    available = {_member_group(name) for name, _, _ in entries}
    groups: list[Group] = [group for group in _GROUPS if group in available]
    if not groups:
        raise PortabilityError("数据包中没有可导入的内容。")
    return groups


def restore_selected_groups(
    paths: AureusPaths,
    archive: Path,
    clock: Clock,
    groups: list[str],
    prepare_staged_database: Callable[[Path], None],
) -> ImportResult:
    """Restore under the caller's startup instance lock, before opening any stores."""
    entries = _verify_package(archive, exact_members=True)
    selected = [entry for entry in entries if _member_group(entry[0]) in groups]
    if not groups or {_member_group(name) for name, _, _ in selected} != set(groups):
        raise PortabilityError("待导入的内容与数据包不一致。")
    with database_operation_lock(paths.database_file):
        return _install(
            paths,
            archive,
            selected,
            clock,
            force=True,
            backup_first=True,
            confirm_plugin_source=False,
            prepare_staged_database=prepare_staged_database,
        )


def _stage_package(archive: Path, entries: list[tuple[str, int, str]], staging: Path) -> None:
    """把包里的文件解到暂存目录，同时再核对一次（包在两次读取之间可能被换掉）。"""
    with _open_package(archive) as bundle:
        for name, size, digest in entries:
            staged = staging / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            _check_member(bundle, name, size, digest, staged)


def _unused_backup_path(folder: Path, clock: Clock) -> Path:
    """覆盖前备份的文件名：精确到微秒，重名时再加序号，绝不覆盖已有的备份（审查 H2）。"""
    stamp = clock.now().strftime("%Y%m%d-%H%M%S-%f")
    candidate = folder / f"before-import-{stamp}.zip"
    serial = 1
    while candidate.exists():
        serial += 1
        candidate = folder / f"before-import-{stamp}-{serial}.zip"
    return candidate


def _place_all(
    home: Path,
    staged_root: Path,
    displaced_root: Path,
    names: list[str],
    attempts: list[tuple[str, bool]],
) -> None:
    """Register each change before either atomic rename can be interrupted."""
    # Sidecars belong to the old database. Never accept them from a bundle.
    journals = _DATABASE_JOURNALS if _DATABASE_MEMBER in names else ()
    for name in [*journals, *names]:
        destination = home / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_dir():
            raise IsADirectoryError(f"导入文件 {name} 与目标目录同名。")
        existed = destination.exists() or destination.is_symlink()
        if not existed and name in journals:
            continue
        attempts.append((name, existed))
        if existed:
            (displaced_root / name).parent.mkdir(parents=True, exist_ok=True)
            destination.replace(displaced_root / name)
        if name not in journals:
            (staged_root / name).replace(destination)


def _restore_all(
    home: Path, staged_root: Path, displaced_root: Path, attempts: list[tuple[str, bool]]
) -> None:
    """Undo completed renames, keeping old journals with a database we cannot restore."""
    failures: dict[str, BaseException] = {}
    for name, existed in reversed(attempts):
        if name in _DATABASE_JOURNALS and _DATABASE_MEMBER in failures:
            continue
        destination = home / name
        original = displaced_root / name
        try:
            if existed:
                if original.exists() or original.is_symlink():
                    original.replace(destination)
            elif not (staged_root / name).exists():
                destination.unlink(missing_ok=True)
        except (OSError, KeyboardInterrupt) as error:
            failures[name] = error
    if failures:
        cause = next(iter(failures.values()))
        raise IncompleteRollbackError(
            f"放置文件失败，回滚也没做完。请检查 {', '.join(failures)}"
            f"（{type(cause).__name__}：{cause}）。请从 {displaced_root} 手动恢复剩余的旧文件。"
        ) from cause


def _plugin_install_plan(
    destination: Path, staged: Path, entries: list[tuple[str, int, str]]
) -> tuple[list[str], tuple[str, ...], tuple[tuple[str, str], ...]]:
    packages: dict[str, list[str]] = {}
    names: list[str] = []
    for name, _, _ in entries:
        if name == f"plugins/{PLUGIN_STATE_FILENAME}":
            continue
        if name.startswith("plugins/"):
            packages.setdefault(name.split("/", 2)[1], []).append(name)
        else:
            names.append(name)

    conflicts: list[str] = []
    issues: list[tuple[str, str]] = []
    for plugin_id, package_files in sorted(packages.items()):
        target = destination / plugin_id
        if plugin_id in BUILTIN_PLUGIN_IDS or destination.is_symlink() or destination.is_junction():
            conflicts.append(plugin_id)
        elif not target.exists() and not target.is_symlink() and not target.is_junction():
            try:
                package = inspect_plugin_package(staged / plugin_id)
            except (OSError, ValueError):
                issues.append((plugin_id, "插件清单或文件无法核验。"))
            else:
                if package.ui_error:
                    issues.append((plugin_id, package.ui_error))
            names.extend(package_files)
        else:
            try:
                if package_digest(target) != package_digest(staged / plugin_id):
                    conflicts.append(plugin_id)
            except (OSError, ValueError):
                conflicts.append(plugin_id)
    return names, tuple(conflicts), tuple(issues)


def _install(
    paths: AureusPaths,
    archive: Path,
    entries: list[tuple[str, int, str]],
    clock: Clock,
    *,
    force: bool,
    backup_first: bool,
    confirm_plugin_source: bool,
    prepare_staged_database: Callable[[Path], None] | None = None,
) -> ImportResult:
    """把核对过的文件放到位。要在拿到单实例锁之后调用。"""
    has_existing_data = bool(exportable_paths(paths, include_logs=True))
    if has_existing_data and not force:
        raise PortabilityError(
            "目标数据根目录里已经有数据，不覆盖。确定要覆盖时加 --force，"
            "覆盖前会先把现有数据备份到 data/snapshots/。"
        )
    # 先全部解进数据根目录下的暂存目录（和目标在同一个盘，改名才是原子的），
    # 都核对成功了再放到位，中途出错不留下半个导入。
    work = Path(tempfile.mkdtemp(prefix=".import-", dir=paths.data_dir))
    keep_work = False
    try:
        staged_root, displaced_root = work / "new", work / "old"
        _stage_package(archive, entries, staged_root)
        staged = AureusPaths(staged_root)
        _check_database_version(staged, "导出包里")
        _check_database_version(paths, "目标目录", allow_damaged=force and not backup_first)
        if prepare_staged_database is not None and staged.database_file.is_file():
            prepare_staged_database(staged.database_file)
        backup: Path | None = None
        if has_existing_data and backup_first:
            paths.snapshots_dir.mkdir(parents=True, exist_ok=True)
            backup = _unused_backup_path(paths.snapshots_dir, clock)
            # 备份失败就停下：备份不成，宁可不覆盖。
            files = _collect_export_files(paths, include_logs=True)
            _publish_export(backup, files, clock, include_logs=True, automatic_backup=True)
        names, plugin_conflicts, plugin_ui_issues = _plugin_install_plan(
            paths.plugins_dir, staged.plugins_dir, entries
        )
        attempts: list[tuple[str, bool]] = []
        # Disable cleanup before the first rename. Even an interrupted rollback
        # must leave the sole copy of a displaced file available for recovery.
        keep_work = True
        try:
            _place_all(paths.home, staged_root, displaced_root, names, attempts)
        except BaseException:
            _restore_all(paths.home, staged_root, displaced_root, attempts)
            keep_work = False
            raise
        keep_work = False
    except (OSError, sqlite3.Error) as error:
        raise PortabilityError(f"放置文件时出错（{type(error).__name__}）：{error}") from error
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)
    # D280：导入只恢复形式化插件目录，不恢复授权/启用；旧包里的状态文件会被忽略。
    return ImportResult(len(names), backup, plugin_conflicts, plugin_ui_issues=plugin_ui_issues)


def import_data(
    paths: AureusPaths,
    archive: Path,
    clock: Clock,
    *,
    force: bool = False,
    backup_first: bool = True,
    confirm_plugin_source: bool = False,
) -> ImportResult:
    """把导出包导入数据根目录。永远不碰密钥文件，也不删除包里没有的文件。

    Args:
        paths: 目标数据根目录的路径集合。
        archive: 导出包。
        clock: 时钟，备份文件名里的时间从它取。
        force: 目标已有数据时是否覆盖。
        backup_first: 覆盖前是否先备份旧数据；默认是。只在 force 时有意义，
            关掉后被覆盖的旧数据无法找回。
        confirm_plugin_source: 保留旧命令参数；D280 起不再据此恢复插件授权。

    Returns:
        导入结果。

    Raises:
        PortabilityError: 包打不开、被改过、格式太新、路径不安全，有实例在运行，
            或目标已有数据又没有 force。
    """
    entries = _verify_package(archive)
    try:
        with IdentityService(paths).acquire_lock():
            paths.data_dir.mkdir(parents=True, exist_ok=True)
            with database_operation_lock(paths.database_file):
                return _install(
                    paths,
                    archive,
                    entries,
                    clock,
                    force=force,
                    backup_first=backup_first,
                    confirm_plugin_source=confirm_plugin_source,
                )
    except (SingleInstanceLockError, DatabaseOperationBusyError) as error:
        raise PortabilityError(str(error)) from error
