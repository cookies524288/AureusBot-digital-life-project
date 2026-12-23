"""本地插件分源清单、授权与激活快照（D255/D256/D263/D265/D266/D274）。"""

import json
import re
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from semantic_version import Version

from aureus import __version__
from aureus.common import Clock
from aureus.common.plugin_manifest import (
    BUILTIN_PLUGIN_IDS,
    BUILTIN_PLUGINS_DIR,
    PLUGIN_ID_PATTERN,
    inspect_plugin,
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
from aureus.web.plugin_assets import register_plugin_assets
from aureus.web.plugin_state import PluginState, PluginStateFile
from aureus.web.plugin_ui_contracts import (
    MarketplaceResponse,
    MarketplaceUninstallResponse,
    PluginActivationResponse,
    PluginListResponse,
    PluginStateResponse,
)

_PACKAGE_CHANGED = "插件包已变化或无法核验，请重新读取清单后确认。"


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
    """注册登录后的插件清单、确认和激活快照。

    on_change: 确认、启停、安装、卸载成功后按分区名通知网页刷新（3.151）；为 None 时不通知。
    """

    def notify() -> None:
        if on_change is not None:
            on_change("plugins")

    plugin_lock = Lock()
    state_change = nullcontext if plugin_backends is None else plugin_backends.state_change
    snapshots: dict[str, tuple[str, dict[str, bytes]]] = {}

    def snapshot_asset(plugin_id: str, digest: str, asset: str) -> bytes | None:
        with plugin_lock:
            snapshot = snapshots.get(plugin_id)
            if snapshot is None or snapshot[0] != digest:
                return None
            return snapshot[1].get(asset)

    register_plugin_assets(app, require_ready, same_http_origin, snapshot_asset)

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
            snapshot = snapshots.get(plugin_id)
            if snapshot is not None and snapshot[0] != digest:
                snapshots.pop(plugin_id)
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
        if not re.fullmatch(PLUGIN_ID_PATTERN, plugin_id):
            raise HTTPException(404, "插件不存在。")
        builtin = plugin_id in BUILTIN_PLUGIN_IDS
        if (activation.source == "builtin") != builtin:
            raise HTTPException(409, "插件来源不匹配，请重新读取清单。")
        directory = BUILTIN_PLUGINS_DIR if builtin else plugins_dir
        if directory is None:
            raise HTTPException(404, "插件不存在。")

        with plugin_lock:
            expected = (activation.manifest_version, activation.package_sha256)
            if not builtin:
                state = _read_state(PluginStateFile(directory, clock), plugin_id)
                if not state.enabled or (state.manifest_version, state.package_sha256) != expected:
                    raise HTTPException(409, "插件尚未启用或包已变化，请重新读取清单。")
            files: dict[str, bytes] = {}
            try:
                manifest, compatible, digest = inspect_plugin(
                    directory / plugin_id, Version(__version__), capture_file=files.__setitem__
                )
            except (OSError, ValueError) as error:
                raise HTTPException(409, _PACKAGE_CHANGED) from error
            if (manifest.version, digest) != expected:
                raise HTTPException(409, _PACKAGE_CHANGED)
            if not compatible or manifest.ui.host != "react":
                raise HTTPException(409, "当前宿主无法激活此插件。")
            snapshots[plugin_id] = (digest, files)
            if plugin_backends is not None:
                plugin_backends.ensure_plugin(plugin_id)
        response.headers["Cache-Control"] = "no-store"
        entry = manifest.ui.entry.removeprefix("./")
        return {"entry_url": f"/plugins/{plugin_id}/{digest}/{entry}"}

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
            if not state.enabled:
                snapshots.pop(plugin_id, None)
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
            snapshots,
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
    snapshots: dict[str, tuple[str, dict[str, bytes]]],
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
            snapshots.pop(plugin_id, None)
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
            snapshots.pop(plugin_id, None)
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
        raise HTTPException(409, "插件尚未由维护者确认。")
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
    plugin_path: Path, state: PluginState | None, aureus_version: Version, *, builtin: bool
) -> dict[str, object]:
    manifest, compatible, digest = inspect_plugin(plugin_path, aureus_version)
    trusted = builtin or (
        state is not None
        and state.manifest_version == manifest.version
        and state.package_sha256 == digest
    )
    return {
        "manifest": manifest.model_dump(by_alias=True, exclude={"backend"}),
        "source": "builtin" if builtin else "user",
        "manifest_version": manifest.version,
        "package_sha256": digest,
        "compatible": compatible,
        "compatibility_error": None if compatible else "Aureus 版本不兼容。",
        "trusted": trusted,
        "enabled": compatible and trusted and (builtin or (state is not None and state.enabled)),
        "package_changed": state is not None and not trusted,
    }
