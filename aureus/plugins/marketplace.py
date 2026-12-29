"""D278–D280 官方插件市场：只读索引、整包校验、安装、更新和卸载。

首版只读取仓库内置的官方索引；安装包从索引里固定的 GitHub Releases 地址下载，
测试可以显式允许本地文件地址。下载后先解到数据根目录里的暂存目录，核对整包
SHA-256、清单、兼容范围和权限，再原子换入 ``plugins/<id>/``。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from semantic_version import NpmSpec, Version

from aureus import __version__
from aureus.common import Clock, SystemClock
from aureus.common.plugin_manifest import (
    BUILTIN_PLUGIN_IDS,
    BUILTIN_PLUGINS_DIR,
    PLUGIN_ID_PATTERN,
    PluginManifest,
    inspect_plugin,
    inspect_plugin_package,
)
from aureus.common.plugin_scope import PluginPermissions, PluginScopeError
from aureus.common.plugin_state import (
    PLUGIN_STATE_FILENAME,
    PluginState,
    PluginStateFile,
)
from aureus.plugins.errors import PluginBackendError
from aureus.plugins.host import PluginBackendHost
from aureus.plugins.storage import PluginStorage

logger = logging.getLogger(__name__)

MARKETPLACE_INDEX_PATH = Path(__file__).with_name("marketplace_index.json")
MARKETPLACE_FORMAT_VERSION = 1
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EXTRACTED_BYTES = 256 * 1024 * 1024
MAX_PACKAGE_FILES = 5_000
DEFAULT_HTTP_TIMEOUT_SECONDS = 15.0
_GITHUB_HOSTS = frozenset({"github.com", "objects.githubusercontent.com"})
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{number}" for number in range(1, 10)}
    | {f"LPT{number}" for number in range(1, 10)}
)


class MarketplaceError(Exception):
    """市场操作失败；消息是中文，说明原因。"""


class MarketplaceIndexError(MarketplaceError):
    """官方索引缺失、格式无效或包含不允许的来源。"""


class MarketplaceNotFoundError(MarketplaceError):
    """索引或已安装插件里找不到目标。"""


class MarketplaceCompatibilityError(MarketplaceError):
    """插件与当前 Aureus 版本不兼容。"""


class MarketplaceDigestError(MarketplaceError):
    """下载内容与索引记录的整包摘要不一致。"""


class MarketplacePackageError(MarketplaceError):
    """插件包结构、清单或路径不安全。"""


class MarketplaceDownloadError(MarketplaceError):
    """下载插件包失败。"""


class MarketplaceConflictError(MarketplaceError):
    """目标状态已变化，或当前操作不允许。"""


class MarketplaceRollbackError(MarketplaceError):
    """安装失败后回滚也没有完成。"""


class _MarketplaceCompatibility(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aureus: str = Field(min_length=1)


class MarketplacePermissions(BaseModel):
    """安装前展示的界面权限和 D276 后端能力 scope。"""

    model_config = ConfigDict(extra="forbid")

    ui: list[str] = Field(default_factory=list)
    backend: list[str] = Field(default_factory=list)


class MarketplaceVersion(BaseModel):
    """索引里的一个插件版本。"""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    compatibility: _MarketplaceCompatibility
    permissions: MarketplacePermissions
    download_url: str = Field(min_length=1)
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int | None = Field(default=None, ge=0)


class MarketplacePlugin(BaseModel):
    """索引里的一个插件及其全部版本。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=f"^{PLUGIN_ID_PATTERN}$")
    name: str = Field(min_length=1)
    summary: str = ""
    source: Literal["official"] = "official"
    versions: list[MarketplaceVersion] = Field(min_length=1)


class MarketplaceIndex(BaseModel):
    """仓库内置的只读官方索引。"""

    model_config = ConfigDict(extra="forbid")

    format_version: int
    plugins: list[MarketplacePlugin]

    @model_validator(mode="after")
    def validate_entries(self) -> MarketplaceIndex:
        """拒绝重复 ID、重复版本、未知权限和无效 SemVer。"""
        if self.format_version != MARKETPLACE_FORMAT_VERSION:
            raise ValueError("不支持的官方插件索引格式版本。")
        plugin_ids: set[str] = set()
        for plugin in self.plugins:
            if plugin.id in plugin_ids:
                raise ValueError(f"官方插件索引包含重复的插件 ID：{plugin.id}")
            plugin_ids.add(plugin.id)
            versions: set[str] = set()
            for version in plugin.versions:
                if version.version in versions:
                    raise ValueError(f"插件 {plugin.id} 包含重复版本：{version.version}")
                versions.add(version.version)
                try:
                    Version(version.version)
                    NpmSpec(version.compatibility.aureus)
                except ValueError as error:
                    raise ValueError(f"插件 {plugin.id} 的版本或兼容范围无效。") from error
                if any(permission != "console.read" for permission in version.permissions.ui):
                    raise ValueError(f"插件 {plugin.id} 声明了未知界面权限。")
                try:
                    PluginPermissions.parse(version.permissions.backend)
                except PluginScopeError as error:
                    raise ValueError(f"插件 {plugin.id} 的后端权限无效：{error}") from error
        return self


@dataclass(frozen=True)
class MarketplaceVersionStatus:
    """给网页展示的版本状态。"""

    version: str
    compatibility: dict[str, str]
    permissions: dict[str, list[str]]
    package_sha256: str
    download_url: str
    size: int | None
    compatible: bool


@dataclass(frozen=True)
class InstalledPluginStatus:
    """市场插件 ID 在当前数据根里的安装状态。"""

    source: Literal["builtin", "user"]
    manifest_version: str
    package_sha256: str
    enabled: bool
    trusted: bool
    package_changed: bool
    compatible: bool
    error: str | None


@dataclass(frozen=True)
class MarketplacePluginStatus:
    """一个市场插件及其安装/更新状态。"""

    id: str
    name: str
    summary: str
    source: Literal["official"]
    versions: tuple[MarketplaceVersionStatus, ...]
    latest_version: str | None
    latest_package_sha256: str | None
    installed: InstalledPluginStatus | None
    update_available: bool


@dataclass(frozen=True)
class MarketplaceInstallResult:
    """一次安装或更新的结果。"""

    plugin_id: str
    manifest_version: str
    package_sha256: str
    enabled: bool
    updated: bool


class MarketplaceCatalog:
    """读取并校验仓库内置的官方索引。"""

    def __init__(
        self, index_path: Path | None = None, *, allow_local_downloads: bool = False
    ) -> None:
        self._index_path = index_path or MARKETPLACE_INDEX_PATH
        self._allow_local_downloads = allow_local_downloads

    def load(self) -> MarketplaceIndex:
        """读取索引；任何格式或来源问题都明确报错。"""
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise MarketplaceIndexError(f"官方插件索引无法读取或格式无效：{error}") from error
        try:
            index = MarketplaceIndex.model_validate(raw)
        except ValidationError as error:
            first = error.errors()[0]
            location = ".".join(str(part) for part in first["loc"])
            raise MarketplaceIndexError(f"官方插件索引无效：{location} {first['msg']}") from error
        for plugin in index.plugins:
            for version in plugin.versions:
                _validate_download_url(version.download_url, self._allow_local_downloads)
        return index


class PluginMarketplace:
    """官方插件的安装、更新和卸载。"""

    def __init__(
        self,
        plugins_dir: Path,
        plugin_data_dir: Path,
        *,
        index_path: Path | None = None,
        clock: Clock | None = None,
        plugin_backends: PluginBackendHost | None = None,
        allow_local_downloads: bool = False,
        http_transport: httpx.BaseTransport | None = None,
        http_timeout: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self._plugins_dir = plugins_dir
        self._plugin_data_dir = plugin_data_dir
        self._clock = clock or SystemClock()
        self._plugin_backends = plugin_backends
        self._catalog = MarketplaceCatalog(index_path, allow_local_downloads=allow_local_downloads)
        self._http_transport = http_transport
        self._http_timeout = http_timeout

    def list_plugins(self) -> tuple[MarketplacePluginStatus, ...]:
        """列出索引插件，并合并当前数据根里的安装状态。"""
        index = self._catalog.load()
        states = self._read_states()
        result: list[MarketplacePluginStatus] = []
        for plugin in index.plugins:
            versions = tuple(
                MarketplaceVersionStatus(
                    version=item.version,
                    compatibility={"aureus": item.compatibility.aureus},
                    permissions={
                        "ui": list(item.permissions.ui),
                        "backend": list(item.permissions.backend),
                    },
                    package_sha256=item.package_sha256,
                    download_url=item.download_url,
                    size=item.size,
                    compatible=_is_compatible(item.compatibility.aureus),
                )
                for item in plugin.versions
            )
            latest = _latest_compatible(versions)
            installed = self._installed_status(plugin.id, states)
            update_available = _update_available(latest, installed)
            result.append(
                MarketplacePluginStatus(
                    id=plugin.id,
                    name=plugin.name,
                    summary=plugin.summary,
                    source=plugin.source,
                    versions=versions,
                    latest_version=None if latest is None else latest.version,
                    latest_package_sha256=None if latest is None else latest.package_sha256,
                    installed=installed,
                    update_available=update_available,
                )
            )
        return tuple(result)

    def install(
        self, plugin_id: str, version: str, expected_package_sha256: str
    ) -> MarketplaceInstallResult:
        """下载、校验并安装指定版本；失败时保留原有插件。"""
        index = self._catalog.load()
        plugin = _find_plugin(index, plugin_id)
        selected = _find_version(plugin, version)
        if selected.package_sha256 != expected_package_sha256:
            raise MarketplaceConflictError("包摘要与确认值不符，请重新读取市场列表后再安装。")
        if not _is_compatible(selected.compatibility.aureus):
            raise MarketplaceCompatibilityError("插件与当前 Aureus 版本不兼容，未安装。")
        if plugin_id in BUILTIN_PLUGIN_IDS:
            raise MarketplaceConflictError("内置插件不能通过市场安装或更新。")

        self._plugins_dir.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".marketplace-", dir=self._plugins_dir.parent))
        try:
            archive = work / "package.zip"
            self._download(selected.download_url, archive, selected.size)
            package_dir = work / plugin_id
            _extract_package(archive, package_dir)
            try:
                package = inspect_plugin_package(package_dir)
            except (OSError, ValueError) as error:
                raise MarketplacePackageError(f"插件 {plugin_id} 的清单或文件无效。") from error
            if not package.compatible:
                raise MarketplaceCompatibilityError("插件包与当前 Aureus 版本不兼容，未安装。")
            self._verify_package_matches_index(selected, package.manifest, package.digest)
            if package.manifest.ui.host == "declarative" and package.ui_error:
                raise MarketplacePackageError(f"插件 {plugin_id} {package.ui_error}")
            return self._install_staged(plugin_id, package_dir, package.manifest, package.digest)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def uninstall(self, plugin_id: str, expected_package_sha256: str) -> None:
        """删除插件文件、授权记录和插件数据。"""
        if re.fullmatch(PLUGIN_ID_PATTERN, plugin_id) is None:
            raise MarketplaceNotFoundError("插件不存在。")
        if plugin_id in BUILTIN_PLUGIN_IDS:
            raise MarketplaceConflictError("内置插件不能卸载。")
        target = self._plugins_dir / plugin_id
        if target.is_symlink() or target.is_junction():
            raise MarketplaceConflictError("插件路径不是普通目录，拒绝卸载。")
        if not target.exists():
            raise MarketplaceNotFoundError("插件不存在。")
        if not target.is_dir():
            raise MarketplaceConflictError("插件路径不是普通目录，拒绝卸载。")
        try:
            _, _, digest = inspect_plugin(target, Version(__version__))
        except (OSError, ValueError) as error:
            raise MarketplaceConflictError(f"插件包无法核验，未卸载：{error}") from error
        if digest != expected_package_sha256:
            raise MarketplaceConflictError("插件包已变化，请重新读取后再卸载。")

        state_file = PluginStateFile(self._plugins_dir, self._clock)
        try:
            state_file.read()
        except (OSError, ValueError) as error:
            raise MarketplaceConflictError("插件状态文件无法读取，未卸载。") from error
        if self._plugin_backends is not None:
            self._plugin_backends.disable(plugin_id)
        try:
            state_file.remove(plugin_id)
        except (OSError, ValueError) as error:
            raise MarketplaceConflictError(f"插件授权清理失败，未卸载：{error}") from error
        try:
            PluginStorage(self._plugin_data_dir, plugin_id).remove_namespace()
        except (OSError, ValueError, PluginBackendError) as error:
            raise MarketplaceConflictError(
                f"插件授权已移除，但插件数据清理失败：{error}"
            ) from error

        trash = self._plugins_dir / f".{plugin_id}.uninstall-{uuid4().hex}"
        try:
            target.replace(trash)
            shutil.rmtree(trash)
        except OSError as error:
            raise MarketplaceConflictError(
                f"插件授权和数据已清理，但插件文件删除失败：{error}"
            ) from error

    def _read_states(self) -> dict[str, PluginState]:
        try:
            return PluginStateFile(self._plugins_dir, self._clock).read()
        except (OSError, ValueError) as error:
            raise MarketplaceConflictError(
                "插件状态文件读取失败或格式无效，无法判断安装状态。"
            ) from error

    def _installed_status(
        self, plugin_id: str, states: dict[str, PluginState]
    ) -> InstalledPluginStatus | None:
        if plugin_id in BUILTIN_PLUGIN_IDS:
            path = BUILTIN_PLUGINS_DIR / plugin_id
            if not path.is_dir():
                return None
            try:
                manifest, compatible, digest = inspect_plugin(path, Version(__version__))
            except (OSError, ValueError):
                return InstalledPluginStatus(
                    source="builtin",
                    manifest_version="未知",
                    package_sha256="",
                    enabled=False,
                    trusted=False,
                    package_changed=False,
                    compatible=False,
                    error="内置插件包无法读取。",
                )
            return InstalledPluginStatus(
                source="builtin",
                manifest_version=manifest.version,
                package_sha256=digest,
                enabled=compatible,
                trusted=True,
                package_changed=False,
                compatible=compatible,
                error=None,
            )

        path = self._plugins_dir / plugin_id
        if not path.is_dir():
            return None
        state = states.get(plugin_id)
        try:
            manifest, compatible, digest = inspect_plugin(path, Version(__version__))
        except (OSError, ValueError):
            return InstalledPluginStatus(
                source="user",
                manifest_version="未知" if state is None else state.manifest_version,
                package_sha256="" if state is None else state.package_sha256,
                enabled=False,
                trusted=False,
                package_changed=state is not None,
                compatible=False,
                error="已安装的插件包无法读取。",
            )
        trusted = (
            state is not None
            and state.manifest_version == manifest.version
            and state.package_sha256 == digest
        )
        return InstalledPluginStatus(
            source="user",
            manifest_version=manifest.version,
            package_sha256=digest,
            enabled=compatible and trusted and state is not None and state.enabled,
            trusted=trusted,
            package_changed=state is not None and not trusted,
            compatible=compatible,
            error=None,
        )

    def _download(self, url: str, destination: Path, expected_size: int | None) -> None:
        parsed = urlsplit(url)
        if parsed.scheme == "file":
            source = Path(url2pathname(unquote(parsed.path)))
            try:
                size = source.stat().st_size
            except OSError as error:
                raise MarketplaceDownloadError(f"下载插件包失败：{error}") from error
            if size > MAX_ARCHIVE_BYTES:
                raise MarketplaceDownloadError("插件包超过允许的大小上限。")
            if expected_size is not None and size != expected_size:
                raise MarketplaceDownloadError("插件包大小与市场索引不一致。")
            try:
                shutil.copyfile(source, destination)
            except OSError as error:
                raise MarketplaceDownloadError(f"读取本地插件包失败：{error}") from error
            return

        client = (
            httpx.Client(follow_redirects=True, timeout=self._http_timeout)
            if self._http_transport is None
            else httpx.Client(
                transport=self._http_transport,
                follow_redirects=True,
                timeout=self._http_timeout,
            )
        )
        try:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                total = 0
                with destination.open("wb") as sink:
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if total > MAX_ARCHIVE_BYTES:
                            raise MarketplaceDownloadError("插件包超过允许的大小上限。")
                        sink.write(chunk)
            if expected_size is not None and total != expected_size:
                raise MarketplaceDownloadError("插件包大小与市场索引不一致。")
        except httpx.HTTPError as error:
            raise MarketplaceDownloadError(f"下载插件包失败：{error}") from error
        except OSError as error:
            raise MarketplaceDownloadError(f"写入下载的插件包失败：{error}") from error
        finally:
            client.close()

    def _verify_package_matches_index(
        self, selected: MarketplaceVersion, manifest: PluginManifest, digest: str
    ) -> None:
        if digest != selected.package_sha256:
            raise MarketplaceDigestError("插件整包摘要与市场索引不符，已取消安装。")
        if manifest.version != selected.version:
            raise MarketplacePackageError("插件包版本与市场索引不一致。")
        if manifest.compatibility.aureus != selected.compatibility.aureus:
            raise MarketplacePackageError("插件包兼容范围与市场索引不一致。")
        if set(manifest.ui.permissions) != set(selected.permissions.ui):
            raise MarketplacePackageError("插件包界面权限与市场索引不一致。")
        backend_permissions = [] if manifest.backend is None else manifest.backend.permissions
        if set(backend_permissions) != set(selected.permissions.backend):
            raise MarketplacePackageError("插件包后端权限与市场索引不一致。")

    def _install_staged(
        self,
        plugin_id: str,
        staged: Path,
        manifest: PluginManifest,
        digest: str,
    ) -> MarketplaceInstallResult:
        self._plugins_dir.mkdir(parents=True, exist_ok=True)
        target = self._plugins_dir / plugin_id
        if target.is_symlink() or target.is_junction():
            raise MarketplaceConflictError("目标插件路径不是普通目录，拒绝安装。")
        if target.exists() and not target.is_dir():
            raise MarketplaceConflictError("目标插件路径不是普通目录，拒绝安装。")
        state_file = PluginStateFile(self._plugins_dir, self._clock)
        try:
            old_state = state_file.read().get(plugin_id)
        except (OSError, ValueError) as error:
            raise MarketplaceConflictError("插件状态文件无法读取，未安装。") from error
        state_path = self._plugins_dir / PLUGIN_STATE_FILENAME
        try:
            state_before = state_path.read_bytes() if state_path.exists() else None
        except OSError as error:
            raise MarketplaceConflictError(f"插件状态文件无法读取，未安装：{error}") from error
        backup = self._plugins_dir / f".{plugin_id}.backup-{uuid4().hex}"
        updated = target.exists()
        if self._plugin_backends is not None:
            self._plugin_backends.disable(plugin_id)
        try:
            if target.exists():
                target.replace(backup)
            staged.replace(target)
            new_state = state_file.record_verified_confirmation(plugin_id, manifest.version, digest)
            if old_state is not None and not old_state.enabled:
                new_state = state_file.set_enabled(new_state, False)
        except Exception as error:
            rollback_error = self._rollback_install(
                target, backup, state_path, state_before, old_state, plugin_id
            )
            if rollback_error is not None:
                raise MarketplaceRollbackError(rollback_error) from error
            if isinstance(error, MarketplaceError):
                raise
            raise MarketplaceError(f"安装插件失败，已回滚：{error}") from error

        if backup.exists():
            try:
                shutil.rmtree(backup)
            except OSError as error:
                logger.warning("旧插件备份清理失败 path=%s reason=%s", backup, error)
        if new_state.enabled and self._plugin_backends is not None:
            self._plugin_backends.enable(plugin_id)
        return MarketplaceInstallResult(
            plugin_id=plugin_id,
            manifest_version=manifest.version,
            package_sha256=digest,
            enabled=new_state.enabled,
            updated=updated,
        )

    def _rollback_install(
        self,
        target: Path,
        backup: Path,
        state_path: Path,
        state_before: bytes | None,
        old_state: PluginState | None,
        plugin_id: str,
    ) -> str | None:
        failures: list[str] = []
        if target.exists():
            try:
                shutil.rmtree(target)
            except OSError:
                failures.append("删除新插件目录")
        if backup.exists():
            try:
                backup.replace(target)
            except OSError:
                failures.append("恢复旧插件目录")
        try:
            _restore_state_file(state_path, state_before)
        except OSError:
            failures.append("恢复插件授权状态")
        if old_state is not None and old_state.enabled and self._plugin_backends is not None:
            self._plugin_backends.enable(plugin_id)
        if not failures:
            return None
        return (
            "安装失败后回滚没有完成，未能：" + "、".join(failures) + f"。旧插件备份位置：{backup}"
        )


def _validate_download_url(url: str, allow_local_downloads: bool) -> None:
    parsed = urlsplit(url)
    if parsed.scheme == "file":
        if not allow_local_downloads:
            raise MarketplaceIndexError("官方插件索引包含不允许的本地下载地址。")
        if not parsed.path:
            raise MarketplaceIndexError("官方插件索引的本地下载地址为空。")
        return
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _GITHUB_HOSTS
        or not parsed.path
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise MarketplaceIndexError("官方插件下载地址必须来自 GitHub Releases。")


def _restore_state_file(state_path: Path, content: bytes | None) -> None:
    if content is None:
        state_path.unlink(missing_ok=True)
        return
    temporary = state_path.with_name(f".{state_path.name}.rollback-{uuid4().hex}")
    try:
        temporary.write_bytes(content)
        temporary.replace(state_path)
    finally:
        temporary.unlink(missing_ok=True)


def _is_compatible(range_text: str) -> bool:
    return NpmSpec(range_text).match(Version(__version__))


def _latest_compatible(
    versions: tuple[MarketplaceVersionStatus, ...],
) -> MarketplaceVersionStatus | None:
    compatible = [item for item in versions if item.compatible]
    if not compatible:
        return None
    return max(compatible, key=lambda item: Version(item.version))


def _update_available(
    latest: MarketplaceVersionStatus | None, installed: InstalledPluginStatus | None
) -> bool:
    if latest is None or installed is None:
        return False
    try:
        latest_version = Version(latest.version)
        installed_version = Version(installed.manifest_version)
    except ValueError:
        return True
    return latest_version > installed_version or (
        latest_version == installed_version and latest.package_sha256 != installed.package_sha256
    )


def _find_plugin(index: MarketplaceIndex, plugin_id: str) -> MarketplacePlugin:
    for plugin in index.plugins:
        if plugin.id == plugin_id:
            return plugin
    raise MarketplaceNotFoundError("官方索引里没有这个插件。")


def _find_version(plugin: MarketplacePlugin, version: str) -> MarketplaceVersion:
    for item in plugin.versions:
        if item.version == version:
            return item
    raise MarketplaceNotFoundError("官方索引里没有这个插件版本。")


def _safe_member_name(name: str) -> str:
    if (
        not name
        or "\\" in name
        or ":" in name
        or name.startswith("/")
        or any(character in name for character in '<>"|?*')
        or any(ord(character) < 32 for character in name)
    ):
        raise MarketplacePackageError(f"插件包包含不安全路径：{name!r}")
    trimmed = name.rstrip("/")
    parts = trimmed.split("/")
    if not trimmed or any(
        part in {"", ".", ".."}
        or part.endswith((".", " "))
        or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES
        for part in parts
    ):
        raise MarketplacePackageError(f"插件包包含不安全路径：{name!r}")
    return trimmed


def _is_symlink_entry(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _extract_package(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    try:
        with zipfile.ZipFile(archive) as bundle:
            infos = bundle.infolist()
            if len(infos) > MAX_PACKAGE_FILES:
                raise MarketplacePackageError("插件包里的文件数量超过上限。")
            seen: set[str] = set()
            total = 0
            for info in infos:
                name = _safe_member_name(info.filename)
                if info.flag_bits & 0x1:
                    raise MarketplacePackageError("插件包不能是加密压缩包。")
                if _is_symlink_entry(info):
                    raise MarketplacePackageError("插件包不能包含符号链接。")
                if info.is_dir():
                    continue
                key = name.casefold()
                if key in seen:
                    raise MarketplacePackageError("插件包包含重复文件路径。")
                seen.add(key)
                total += info.file_size
                if total > MAX_EXTRACTED_BYTES:
                    raise MarketplacePackageError("插件包解压后的总大小超过上限。")
                target = destination.joinpath(*name.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink, length=1024 * 1024)
        if not (destination / "manifest.json").is_file():
            raise MarketplacePackageError("插件包根目录缺少 manifest.json。")
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError) as error:
        raise MarketplacePackageError(f"插件包无法解压：{error}") from error
