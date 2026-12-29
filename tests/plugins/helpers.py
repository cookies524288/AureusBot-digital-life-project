"""插件后端测试的合成包和宿主。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aureus.common import AureusPaths, ManualClock
from aureus.common.plugin_state import PluginStateFile
from aureus.organs import OrganResponse
from aureus.plugins import PluginBackendHost, PluginRestartPolicy, PluginTimeouts

CLOCK = ManualClock(datetime(2026, 12, 3, 12, 0, tzinfo=UTC))


def write_description(package: Path, label: str = "插件管理") -> None:
    """Use a complete host-rendered contribution, including in backend-only fixtures."""
    command = {"id": "manage", "label": label, "action": {"kind": "open_plugins"}}
    (package / "entry.json").write_text(
        json.dumps({"schemaVersion": 1, "commands": [command]}), encoding="utf-8"
    )


def write_package(
    root: Path,
    plugin_id: str,
    backend_code: str | None,
    permissions: list[str],
    *,
    api_version: str = "1",
    compatibility: str = "*",
    backend_entry: str = "backend.py",
) -> Path:
    """写一个只含合成内容的插件包。"""
    package = root / plugin_id
    package.mkdir(parents=True)
    write_description(package)
    if backend_code is not None:
        (package / backend_entry).write_text(backend_code, encoding="utf-8")
    manifest: dict[str, Any] = {
        "id": plugin_id,
        "name": f"合成插件 {plugin_id}",
        "version": "1.0.0",
        "apiVersion": "1",
        "compatibility": {"aureus": compatibility},
        "ui": {"entry": "entry.json", "host": "declarative", "permissions": []},
    }
    if backend_code is not None:
        manifest["backend"] = {
            "entry": backend_entry,
            "apiVersion": api_version,
            "permissions": permissions,
        }
    (package / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )
    return package


def install_user_plugin(
    paths: AureusPaths,
    plugin_id: str,
    backend_code: str,
    permissions: list[str],
) -> Path:
    """写用户插件包，但先不确认。"""
    return write_package(paths.plugins_dir, plugin_id, backend_code, permissions)


def confirm(paths: AureusPaths, plugin_id: str) -> None:
    """用固定测试时钟确认当前包。"""
    PluginStateFile(paths.plugins_dir, CLOCK).confirm(plugin_id, "1.0.0")


HOST_TIMEOUTS = PluginTimeouts(startup=3.0, callback=3.0)
NO_RESTARTS = PluginRestartPolicy(limit=0)


def make_host(
    paths: AureusPaths,
    *,
    timeouts: PluginTimeouts = HOST_TIMEOUTS,
    restart_policy: PluginRestartPolicy = NO_RESTARTS,
    **kwargs: Any,
) -> PluginBackendHost:
    """创建测试宿主；默认不自动重启，避免故障插件拖慢测试。"""
    kwargs.setdefault(
        "model_caller",
        lambda request: OrganResponse(request.organ_id, "合成模型回复"),
    )
    return PluginBackendHost(
        paths, None, timeouts=timeouts, restart_policy=restart_policy, **kwargs
    )


def storage_path(paths: AureusPaths, plugin_id: str) -> Path:
    """插件 storage 的落盘位置。"""
    return paths.plugin_data_dir / plugin_id / "storage.json"
