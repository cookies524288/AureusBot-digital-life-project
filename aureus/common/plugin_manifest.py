"""D255/D256 插件清单和包的共享校验。"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator
from semantic_version import NpmSpec, Version

from aureus import __version__
from aureus.common.plugin_description import (
    PLUGIN_ID_PATTERN as PLUGIN_ID_PATTERN,
)
from aureus.common.plugin_description import DescriptionError, PluginDescription, parse_description
from aureus.common.plugin_scope import PluginPermissions, PluginScopeError
from aureus.common.plugin_state import package_digest

BUILTIN_PLUGIN_IDS = frozenset({"welcome-panel", "meme-wiki"})
BUILTIN_PLUGINS_DIR = Path(__file__).resolve().parents[1] / "builtin_plugins"
MAX_README_BYTES = 64 * 1024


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
    category: str | None = Field(default=None, max_length=40)
    summary: str | None = Field(default=None, max_length=500)
    author: str | None = Field(default=None, max_length=120)
    license: str | None = Field(default=None, max_length=120)
    repository: str | None = None

    @field_validator("category", "summary", "author", "license", "repository")
    @classmethod
    def _validate_metadata(cls, value: str | None) -> str:
        if value is None or not value.strip():
            raise ValueError("插件说明字段不能为空。")
        return value

    @field_validator("repository")
    @classmethod
    def _validate_repository(cls, value: str) -> str:
        if not re.fullmatch(
            r"https://github\.com/[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?/"
            r"(?!\.{1,2}$)[a-zA-Z0-9_.-]{1,100}",
            value,
        ):
            raise ValueError("请填写 GitHub 仓库的 HTTPS 地址。")
        return value


@dataclass(frozen=True)
class InspectedPlugin:
    """Package identity and UI eligibility from one digest pass."""

    manifest: PluginManifest
    compatible: bool
    digest: str
    description: PluginDescription | None
    ui_error: str | None
    readme: str | None
    readme_error: str | None


def inspect_plugin(
    plugin_path: Path, aureus_version: Version | None = None
) -> tuple[PluginManifest, bool, str]:
    """Keep package and backend eligibility independent of UI availability."""
    package = inspect_plugin_package(plugin_path, aureus_version)
    return package.manifest, package.compatible, package.digest


def inspect_plugin_package(
    plugin_path: Path,
    aureus_version: Version | None = None,
    *,
    capture_file: Callable[[str, bytes], None] | None = None,
) -> InspectedPlugin:
    """从同一轮摘要计算中检查界面说明，调用方可同时提取所需的包内文件。"""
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
    entry = manifest.ui.entry.removeprefix("./")
    content: bytes | None = None
    readme: str | None = None
    readme_error: str | None = None

    def capture_entry(path: str, data: bytes) -> None:
        nonlocal content, readme, readme_error
        if capture_file is not None:
            capture_file(path, data)
        if path == entry:
            content = data
        elif path == "README.md":
            if len(data) > MAX_README_BYTES:
                readme_error = "README.md 超过 64 KiB，无法预览。"
            else:
                try:
                    readme = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    readme_error = "README.md 不是有效的 UTF-8 文本。"

    digest = package_digest(plugin_path, manifest_bytes=manifest_bytes, capture_file=capture_entry)
    description = None
    ui_error = None
    if manifest.ui.host != "declarative":
        ui_error = "此插件界面需要适配"
    elif content is None:
        raise ValueError("ui.entry：界面入口文件与包内路径不一致。")
    else:
        try:
            description = parse_description(content, manifest.id, manifest.ui.permissions)
        except DescriptionError as error:
            ui_error = str(error)
    return InspectedPlugin(
        manifest, compatible, digest, description, ui_error, readme, readme_error
    )


def _validate_manifest(manifest: PluginManifest, plugin_path: Path) -> NpmSpec:
    if not manifest.name.strip():
        raise ValueError("插件名称不能为空。")
    if manifest.api_version != "1":
        raise ValueError("不支持插件 API 版本。")
    if manifest.ui.host not in {"declarative", "react", "iframe"}:
        raise ValueError("插件宿主声明无效。")
    if any(permission != "console.read" for permission in manifest.ui.permissions):
        raise ValueError("插件声明了未知权限。")
    parts = manifest.ui.entry.removeprefix("./").split("/")
    extensions = {".json"} if manifest.ui.host == "declarative" else {".js", ".mjs"}
    if (
        any(
            part in {"", ".", ".."}
            or not re.fullmatch(r"[A-Za-z0-9._-]+", part)
            or part.endswith(".")
            for part in parts
        )
        or Path(parts[-1]).suffix.lower() not in extensions
    ):
        raise ValueError("ui.entry：插件入口必须是与宿主匹配的包内相对路径。")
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
