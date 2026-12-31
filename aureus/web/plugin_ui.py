"""Source-aware plugin listing, authorization and declarative activation (D540)."""

import json
import re
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from semantic_version import Version

from aureus import __version__
from aureus.common import Clock
from aureus.common.plugin_manifest import (
    BUILTIN_PLUGIN_IDS,
    BUILTIN_PLUGINS_DIR,
    PLUGIN_ID_PATTERN,
    inspect_plugin,
    inspect_plugin_package,
)
from aureus.plugins import PluginBackendHost
from aureus.plugins.marketplace import (
    MarketplaceDownloadError,
    MarketplaceError,
    MarketplaceIndexError,
    MarketplaceInstallResult,
    MarketplaceNotFoundError,
    MarketplaceRollbackError,
    PluginMarketplace,
)
from aureus.web.plugin_state import PluginState, PluginStateFile
from aureus.web.plugin_ui_contracts import (
    MarketplaceResponse,
    MarketplaceUninstallResponse,
    PluginActivationResponse,
    PluginListResponse,
    PluginStateResponse,
)

_PACKAGE_CHANGED = "插件包已变化或无法核验，请重新读取清单后确认。"
_README_IMAGE_BYTES = 8 * 1024 * 1024
_README_IMAGE_PIXELS = 16_000_000
_README_IMAGE_TYPES = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
}


def _readme_image_type(data: bytes) -> str:
    if len(data) > _README_IMAGE_BYTES:
        raise HTTPException(413, "README 图片不能超过 8 MiB。")
    try:
        with Image.open(BytesIO(data), formats=tuple(_README_IMAGE_TYPES)) as image:
            mime = _README_IMAGE_TYPES.get(image.format or "")
            if mime is None:
                raise ValueError("无法识别图片格式。")
            if image.width * image.height > _README_IMAGE_PIXELS:
                raise HTTPException(413, "README 图片不能超过 1600 万像素。")
            # PNG 可核验数据块校验和，其他三种格式的 verify 不检查截断，需解码首帧。
            if image.format == "PNG":
                image.verify()
            else:
                image.load()
            return mime
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise HTTPException(415, "README 图片损坏或格式不支持。") from error


class _PluginConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest_version: str = Field(min_length=1)
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _PluginEnabledRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    expected_package_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class _PluginActivation(_PluginConfirmation):
    source: Literal["builtin", "user"] = "user"


class _MarketplaceInstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _MarketplaceUninstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def register_plugin_manifest_routes(
    app: FastAPI,
    plugins_dir: Path | None,
    require_ready: Callable[..., Awaitable[str]],
    same_http_origin: Callable[[Request], bool],
    clock: Clock | None = None,
    plugin_backends: PluginBackendHost | None = None,
    plugin_data_dir: Path | None = None,
    marketplace: PluginMarketplace | None = None,
    on_change: Callable[[str], None] | None = None,
) -> None:
    """Register authenticated package management and UI description routes."""

    def notify() -> None:
        if on_change is not None:
            on_change("plugins")

    plugin_lock = Lock()
    state_change = nullcontext if plugin_backends is None else plugin_backends.state_change

    def package_directory(plugin_id: str, source: Literal["builtin", "user"]) -> Path:
        if not re.fullmatch(PLUGIN_ID_PATTERN, plugin_id):
            raise HTTPException(404, "插件不存在。")
        builtin = plugin_id in BUILTIN_PLUGIN_IDS
        if (source == "builtin") != builtin:
            raise HTTPException(409, "插件来源不匹配，请重新读取清单。")
        directory = BUILTIN_PLUGINS_DIR if builtin else plugins_dir
        if directory is None:
            raise HTTPException(404, "插件不存在。")
        return directory

    @app.get("/api/plugins", response_model=PluginListResponse)
    def list_plugins(
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, list[dict[str, object]]]:
        response.headers["Cache-Control"] = "no-store"
        plugins: list[dict[str, object]] = []
        errors: list[dict[str, object]] = []
        try:
            user_paths = sorted(plugins_dir.iterdir()) if plugins_dir is not None else []
        except FileNotFoundError:
            user_paths = []
        except OSError:
            user_paths = []
            errors.append({"id": "plugins", "reason": "无法读取用户插件目录。"})

        try:
            states = PluginStateFile(plugins_dir, clock).read() if plugins_dir is not None else {}
        except (OSError, ValueError):
            states = {}
            errors.append({"id": "plugin-state", "reason": "插件状态文件读取失败或格式无效。"})

        aureus_version = Version(__version__)
        available = [(path, "user") for path in user_paths]
        available.extend(
            (BUILTIN_PLUGINS_DIR / name, "builtin") for name in sorted(BUILTIN_PLUGIN_IDS)
        )
        for plugin_path, source in available:
            try:
                if source == "user":
                    if not plugin_path.is_dir():
                        continue
                    if plugin_path.name in BUILTIN_PLUGIN_IDS:
                        raise ValueError("用户插件 ID 与内置只读插件冲突，已拒绝用户包。")
                plugins.append(
                    _describe_plugin(
                        plugin_path,
                        states.get(plugin_path.name) if source == "user" else None,
                        aureus_version,
                        plugin_backends,
                        builtin=source == "builtin",
                    )
                )
            except (UnicodeError, json.JSONDecodeError, ValidationError):
                errors.append({"id": plugin_path.name, "reason": "插件清单格式无效。"})
            except OSError:
                errors.append({"id": plugin_path.name, "reason": "插件文件读取失败。"})
            except ValueError as error:
                errors.append({"id": plugin_path.name, "reason": str(error)})
        return {"plugins": plugins, "errors": errors}

    @app.get(
        "/api/plugins/{plugin_id}/readme-image",
        response_class=Response,
        responses={
            200: {
                "content": {
                    mime: {"schema": {"type": "string", "format": "binary"}}
                    for mime in _README_IMAGE_TYPES.values()
                }
            }
        },
    )
    def read_plugin_readme_image(
        plugin_id: str,
        source: Literal["builtin", "user"],
        package_sha256: Annotated[str, Query(pattern=r"^[0-9a-f]{64}$")],
        path: str,
        _token: Annotated[str, Depends(require_ready)],
    ) -> Response:
        directory = package_directory(plugin_id, source)
        if re.search(r"[:\\\x00-\x1f\x7f-\x9f]", path) or any(
            part in {"", ".", ".."} for part in path.split("/")
        ):
            raise HTTPException(422, "请提供包内图片的相对路径。")
        content: bytes | None = None

        # 只匹配摘要扫描得到的路径，不以请求参数打开文件，也不在核验后重新读取。
        def capture_image(relative: str, data: bytes) -> None:
            nonlocal content
            if relative == path:
                content = data

        try:
            package = inspect_plugin_package(directory / plugin_id, capture_file=capture_image)
        except (OSError, ValueError) as error:
            raise HTTPException(409, _PACKAGE_CHANGED) from error
        if package.digest != package_sha256:
            raise HTTPException(409, _PACKAGE_CHANGED)
        if content is None:
            raise HTTPException(404, "插件包中没有这张图片。")
        return Response(
            content,
            media_type=_readme_image_type(content),
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @app.post("/api/plugins/{plugin_id}/confirm", response_model=PluginStateResponse)
    def confirm_plugin(
        plugin_id: str,
        confirmation: _PluginConfirmation,
        request: Request,
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        if not same_http_origin(request):
            raise HTTPException(403, "只能在当前登录的 Aureus 页面操作插件。")
        if plugin_id in BUILTIN_PLUGIN_IDS:
            raise HTTPException(403, "内置插件不使用用户授权记录。")
        if plugins_dir is None or not re.fullmatch(PLUGIN_ID_PATTERN, plugin_id):
            raise HTTPException(404, "插件不存在。")

        with plugin_lock, state_change():
            try:
                manifest, compatible, digest = inspect_plugin(
                    plugins_dir / plugin_id, Version(__version__)
                )
            except (OSError, ValueError) as error:
                raise HTTPException(409, _PACKAGE_CHANGED) from error
            if (manifest.version, digest) != (
                confirmation.manifest_version,
                confirmation.package_sha256,
            ):
                raise HTTPException(409, _PACKAGE_CHANGED)
            if not compatible:
                raise HTTPException(409, "插件与当前 Aureus 版本不兼容。")
            try:
                state = PluginStateFile(plugins_dir, clock).record_verified_confirmation(
                    manifest.id, manifest.version, digest
                )
            except (OSError, ValueError) as error:
                raise HTTPException(409, "插件状态文件无法更新。") from error
            if plugin_backends is not None:
                plugin_backends.enable(manifest.id)
        notify()
        response.headers["Cache-Control"] = "no-store"
        return _state_response(state, changed=False)

    @app.post("/api/plugins/{plugin_id}/activate", response_model=PluginActivationResponse)
    def activate_plugin(
        plugin_id: str,
        activation: _PluginActivation,
        request: Request,
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        if not same_http_origin(request):
            raise HTTPException(403, "只能在当前登录的 Aureus 页面操作插件。")
        directory = package_directory(plugin_id, activation.source)

        with plugin_lock:
            expected = (activation.manifest_version, activation.package_sha256)
            if activation.source == "user":
                state = _read_state(PluginStateFile(directory, clock), plugin_id)
                if not state.enabled or (state.manifest_version, state.package_sha256) != expected:
                    raise HTTPException(409, "插件尚未启用或包已变化，请重新读取清单。")
            try:
                package = inspect_plugin_package(directory / plugin_id, Version(__version__))
            except (OSError, ValueError) as error:
                raise HTTPException(409, _PACKAGE_CHANGED) from error
            if (package.manifest.version, package.digest) != expected:
                raise HTTPException(409, _PACKAGE_CHANGED)
            if not package.compatible:
                raise HTTPException(409, f"{plugin_id} compatibility：Aureus 版本不兼容。")
            if package.description is None:
                raise HTTPException(409, f"{plugin_id} ui：{package.ui_error}")
            if plugin_backends is not None:
                plugin_backends.ensure_plugin(plugin_id)
        response.headers["Cache-Control"] = "no-store"
        return {"description": package.description, "package_sha256": package.digest}

    @app.post("/api/plugins/{plugin_id}/enabled", response_model=PluginStateResponse)
    def set_plugin_enabled(
        plugin_id: str,
        body: _PluginEnabledRequest,
        request: Request,
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        if not same_http_origin(request):
            raise HTTPException(403, "只能在当前登录的 Aureus 页面操作插件。")
        if plugin_id in BUILTIN_PLUGIN_IDS:
            raise HTTPException(403, "内置插件不使用用户启停记录。")
        if plugins_dir is None or not re.fullmatch(PLUGIN_ID_PATTERN, plugin_id):
            raise HTTPException(404, "插件不存在。")

        with plugin_lock, state_change():
            state_file = PluginStateFile(plugins_dir, clock)
            state = _read_state(state_file, plugin_id)
            if (
                body.expected_package_sha256 is not None
                and body.expected_package_sha256 != state.package_sha256
            ):
                raise HTTPException(409, _PACKAGE_CHANGED)
            try:
                manifest, compatible, digest = inspect_plugin(
                    plugins_dir / plugin_id, Version(__version__)
                )
                changed = (manifest.version, digest) != (
                    state.manifest_version,
                    state.package_sha256,
                )
            except (OSError, ValueError) as error:
                if body.enabled:
                    raise HTTPException(409, _PACKAGE_CHANGED) from error
                changed = True
                compatible = False
            if body.enabled and (changed or not compatible):
                raise HTTPException(409, "插件包已变化或不兼容，无法启用。")
            try:
                state = state_file.set_enabled(state, body.enabled)
            except (OSError, ValueError) as error:
                raise HTTPException(409, "插件状态文件无法更新。") from error
            if plugin_backends is not None:
                if state.enabled:
                    plugin_backends.enable(plugin_id)
                else:
                    plugin_backends.disable(plugin_id)
        notify()
        response.headers["Cache-Control"] = "no-store"
        return _state_response(state, changed=changed)

    if marketplace is None and plugins_dir is not None:
        marketplace = PluginMarketplace(
            plugins_dir,
            plugin_data_dir or plugins_dir.parent / "plugin-data",
            clock=clock,
            plugin_backends=plugin_backends,
        )
    if marketplace is not None:
        _register_marketplace_routes(
            app,
            marketplace,
            require_ready,
            same_http_origin,
            plugin_lock,
            notify,
        )
    else:

        @app.get("/api/marketplace", response_model=MarketplaceResponse)
        def list_unconfigured_marketplace(
            response: Response,
            _token: Annotated[str, Depends(require_ready)],
        ) -> dict[str, object]:
            response.headers["Cache-Control"] = "no-store"
            return {"configured": False, "plugins": []}


def _register_marketplace_routes(
    app: FastAPI,
    marketplace: PluginMarketplace,
    require_ready: Callable[..., Awaitable[str]],
    same_http_origin: Callable[[Request], bool],
    plugin_lock: Lock,
    notify: Callable[[], None],
) -> None:
    """注册登录后的官方插件市场读写接口。"""

    @app.get("/api/marketplace", response_model=MarketplaceResponse)
    def list_marketplace(
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        response.headers["Cache-Control"] = "no-store"
        with plugin_lock:
            try:
                plugins = marketplace.list_plugins()
            except MarketplaceIndexError as error:
                raise HTTPException(500, str(error)) from error
            except MarketplaceError as error:
                raise HTTPException(409, str(error)) from error
        return {"configured": True, "plugins": [asdict(plugin) for plugin in plugins]}

    @app.post("/api/marketplace/{plugin_id}/install", response_model=MarketplaceInstallResult)
    def install_marketplace_plugin(
        plugin_id: str,
        body: _MarketplaceInstallRequest,
        request: Request,
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        if not same_http_origin(request):
            raise HTTPException(403, "只能在当前登录的 Aureus 页面安装插件。")
        if not re.fullmatch(PLUGIN_ID_PATTERN, plugin_id):
            raise HTTPException(404, "插件不存在。")
        with plugin_lock:
            try:
                result = marketplace.install(plugin_id, body.version, body.package_sha256)
            except MarketplaceError as error:
                raise _marketplace_http_error(error) from error
        notify()
        response.headers["Cache-Control"] = "no-store"
        return asdict(result)

    @app.post("/api/marketplace/{plugin_id}/uninstall", response_model=MarketplaceUninstallResponse)
    def uninstall_marketplace_plugin(
        plugin_id: str,
        body: _MarketplaceUninstallRequest,
        request: Request,
        response: Response,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        if not same_http_origin(request):
            raise HTTPException(403, "只能在当前登录的 Aureus 页面卸载插件。")
        if not re.fullmatch(PLUGIN_ID_PATTERN, plugin_id):
            raise HTTPException(404, "插件不存在。")
        with plugin_lock:
            try:
                marketplace.uninstall(plugin_id, body.package_sha256)
            except MarketplaceError as error:
                raise _marketplace_http_error(error) from error
        notify()
        response.headers["Cache-Control"] = "no-store"
        return {"plugin_id": plugin_id, "uninstalled": True}


def _marketplace_http_error(error: MarketplaceError) -> HTTPException:
    if isinstance(error, MarketplaceIndexError):
        return HTTPException(500, str(error))
    if isinstance(error, MarketplaceNotFoundError):
        return HTTPException(404, str(error))
    if isinstance(error, MarketplaceDownloadError):
        return HTTPException(502, str(error))
    if isinstance(error, MarketplaceRollbackError):
        return HTTPException(500, str(error))
    return HTTPException(409, str(error))


def _read_state(state_file: PluginStateFile, plugin_id: str) -> PluginState:
    try:
        state = state_file.read().get(plugin_id)
    except (OSError, ValueError) as error:
        raise HTTPException(409, "插件状态文件无法读取。") from error
    if state is None:
        raise HTTPException(409, "插件尚未由维护员确认。")
    return state


def _state_response(state: PluginState, *, changed: bool) -> dict[str, object]:
    return {
        "plugin_id": state.plugin_id,
        "manifest_version": state.manifest_version,
        "package_sha256": state.package_sha256,
        "trusted": not changed,
        "enabled": state.enabled and not changed,
        "package_changed": changed,
        "confirmed_at": state.confirmed_at.isoformat(),
    }


def _describe_plugin(
    plugin_path: Path,
    state: PluginState | None,
    aureus_version: Version,
    plugin_backends: PluginBackendHost | None,
    *,
    builtin: bool,
) -> dict[str, object]:
    package = inspect_plugin_package(plugin_path, aureus_version)
    manifest, compatible, digest = package.manifest, package.compatible, package.digest
    trusted = builtin or (
        state is not None
        and state.manifest_version == manifest.version
        and state.package_sha256 == digest
    )
    source = "builtin" if builtin else "user"
    backend_state = "unknown" if manifest.backend else "none"
    if manifest.backend and plugin_backends is not None:
        status = plugin_backends.status_for(manifest.id)
        # 包已更换时，旧进程仍可能处在停止阶段。
        if status and status.source == source and status.package_sha256 == digest:
            backend_state = status.state
    return {
        "manifest": manifest.model_dump(by_alias=True, exclude={"backend"}, exclude_none=True),
        "source": source,
        "manifest_version": manifest.version,
        "package_sha256": digest,
        "compatible": compatible,
        "compatibility_error": None if compatible else "Aureus 版本不兼容。",
        "ui_compatible": package.description is not None,
        "ui_error": package.ui_error,
        "backend_permissions": manifest.backend.permissions if manifest.backend else [],
        "backend_state": backend_state,
        "readme": package.readme,
        "readme_error": package.readme_error,
        "trusted": trusted,
        "enabled": compatible and trusted and (builtin or (state is not None and state.enabled)),
        "package_changed": state is not None and not trusted,
    }
