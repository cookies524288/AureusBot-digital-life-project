"""D255/D256 插件清单和包的共享校验。"""

import re
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from semantic_version import NpmSpec, Version

from aureus import __version__
from aureus.common.plugin_scope import PluginPermissions, PluginScopeError
from aureus.common.plugin_state import package_digest

PLUGIN_ID_PATTERN = r"[a-z0-9][a-z0-9-]{0,63}"
BUILTIN_PLUGIN_IDS = frozenset({"welcome-panel", "meme-wiki"})
BUILTIN_PLUGINS_DIR = Path(__file__).resolve().parents[1] / "builtin_plugins"


class _PluginUI(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry: str = Field(min_length=1)
    host: str
    permissions: list[str]


class _PluginCompatibility(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aureus: str = Field(min_length=1)


class _PluginBackend(BaseModel):
    """插件后端入口和能力声明（D275/D276）。"""

    model_config = ConfigDict(extra="forbid")

    entry: str = Field(min_length=1)
    permissions: list[str] = Field(default_factory=list)
    api_version: str = Field(default="1", alias="apiVersion")


class PluginManifest(BaseModel):
    """随包提供的插件清单。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=f"^{PLUGIN_ID_PATTERN}$")
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    api_version: str = Field(alias="apiVersion")
    compatibility: _PluginCompatibility
    ui: _PluginUI
    backend: _PluginBackend | None = None


def inspect_plugin(
    plugin_path: Path,
    aureus_version: Version | None = None,
    *,
    capture_file: Callable[[str, bytes], None] | None = None,
) -> tuple[PluginManifest, bool, str]:
    """核验清单、兼容范围和整包内容，并返回可用于确认的摘要。"""
    if not re.fullmatch(PLUGIN_ID_PATTERN, plugin_path.name):
        raise ValueError("插件目录 ID 格式无效。")
    if plugin_path.is_symlink() or plugin_path.is_junction():
        raise ValueError("插件目录不能是链接。")
    manifest_path = plugin_path / "manifest.json"
    if manifest_path.is_symlink() or manifest_path.is_junction():
        raise ValueError("manifest 文件不能是链接。")
    manifest_bytes = manifest_path.read_bytes()
    manifest = PluginManifest.model_validate_json(manifest_bytes)
    if manifest.id != plugin_path.name:
        raise ValueError("manifest ID 与插件目录名不一致。")

    compatible = _validate_manifest(manifest, plugin_path).match(
        aureus_version or Version(__version__)
    )
    digest = package_digest(plugin_path, manifest_bytes=manifest_bytes, capture_file=capture_file)
    return manifest, compatible, digest


def _validate_manifest(manifest: PluginManifest, plugin_path: Path) -> NpmSpec:
    if not manifest.name.strip():
        raise ValueError("插件名称不能为空。")
    if manifest.api_version != "1":
        raise ValueError("不支持插件 API 版本。")
    if manifest.ui.host not in {"react", "iframe"}:
        raise ValueError("插件宿主声明无效。")
    if any(permission != "console.read" for permission in manifest.ui.permissions):
        raise ValueError("插件声明了未知权限。")
    parts = manifest.ui.entry.removeprefix("./").split("/")
    if any(
        part in {"", ".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]+", part) or part.endswith(".")
        for part in parts
    ) or Path(parts[-1]).suffix.lower() not in {".js", ".mjs"}:
        raise ValueError("插件入口必须是包内的 .js 或 .mjs 相对路径。")
    plugin_root = plugin_path.resolve(strict=True)
    entry = plugin_root.joinpath(*parts).resolve()
    if not entry.is_relative_to(plugin_root):
        raise ValueError("插件入口不能指向包外。")
    if not entry.is_file():
        raise ValueError("插件入口文件不存在。")
    if manifest.backend is not None:
        _validate_backend(manifest.backend, plugin_root)
    try:
        Version(manifest.version)
        if not manifest.compatibility.aureus.strip():
            raise ValueError("兼容范围不能为空。")
        return NpmSpec(manifest.compatibility.aureus)
    except ValueError as error:
        raise ValueError("插件版本或兼容范围不是有效的 SemVer。") from error


def _validate_backend(backend: _PluginBackend, plugin_root: Path) -> None:
    """校验后端入口和 scope；这里只做静态检查，不导入插件代码。"""
    if backend.api_version != "1":
        raise ValueError("不支持插件后端 API 版本。")
    try:
        PluginPermissions.parse(backend.permissions)
    except PluginScopeError as error:
        raise ValueError(str(error)) from error
    parts = backend.entry.removeprefix("./").split("/")
    if (
        any(
            part in {"", ".", ".."}
            or not re.fullmatch(r"[A-Za-z0-9._-]+", part)
            or part.endswith(".")
            for part in parts
        )
        or Path(parts[-1]).suffix.lower() != ".py"
    ):
        raise ValueError("插件后端入口必须是包内的 .py 相对路径。")
    entry = plugin_root.joinpath(*parts).resolve()
    if not entry.is_relative_to(plugin_root):
        raise ValueError("插件后端入口不能指向包外。")
    if not entry.is_file():
        raise ValueError("插件后端入口文件不存在。")
