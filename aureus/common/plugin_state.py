"""D263：本地插件宿主状态与整包摘要。"""

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aureus.common.clock import Clock, SystemClock

PLUGIN_STATE_FILENAME = "plugin-state.json"
_STATE_FORMAT_VERSION = 1


@dataclass(frozen=True)
class PluginState:
    """宿主确认的一份插件包摘要与启用状态。"""

    plugin_id: str
    manifest_version: str
    package_sha256: str
    enabled: bool
    confirmed_at: datetime


class PluginStateFile:
    """在插件包外读写宿主确认状态；清单发现只读取，不创建状态文件。"""

    def __init__(self, plugins_dir: Path, clock: Clock | None = None) -> None:
        self._plugins_dir = plugins_dir
        self._path = plugins_dir / PLUGIN_STATE_FILENAME
        self._clock = clock or SystemClock()

    def read(self) -> dict[str, PluginState]:
        """读取状态文件；缺失文件表示尚未确认任何插件。"""
        if self._path.is_symlink() or self._path.is_junction():
            raise ValueError("插件状态文件不能是链接。")
        if not self._path.exists():
            return {}
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("format_version") != _STATE_FORMAT_VERSION:
            raise ValueError("插件状态文件格式无效。")
        records = raw.get("plugins")
        if not isinstance(records, dict):
            raise ValueError("插件状态文件缺少 plugins 对象。")
        states: dict[str, PluginState] = {}
        for plugin_id, record in records.items():
            if (
                not isinstance(plugin_id, str)
                or not _valid_plugin_id(plugin_id)
                or not _valid_record(record)
            ):
                raise ValueError("插件状态文件包含无效记录。")
            if record["plugin_id"] != plugin_id:
                raise ValueError("插件状态记录 ID 与索引不一致。")
            confirmed_at = datetime.fromisoformat(record["confirmed_at"])
            if confirmed_at.tzinfo is None or confirmed_at.utcoffset() is None:
                raise ValueError("插件确认时间必须带时区。")
            states[plugin_id] = PluginState(
                plugin_id=plugin_id,
                manifest_version=record["manifest_version"],
                package_sha256=record["package_sha256"],
                enabled=record["enabled"],
                confirmed_at=confirmed_at,
            )
        return states

    def confirm(self, plugin_id: str, manifest_version: str) -> PluginState:
        """记录维护者确认的当前包摘要；不执行或导入插件代码。"""
        if not _valid_plugin_id(plugin_id):
            raise ValueError("插件 ID 格式无效。")
        digest = package_digest(self._plugins_dir / plugin_id)
        return self.record_verified_confirmation(plugin_id, manifest_version, digest)

    def record_verified_confirmation(
        self, plugin_id: str, manifest_version: str, package_sha256: str
    ) -> PluginState:
        """D265：只记录调用方本次核验过的摘要。"""
        if not _valid_plugin_id(plugin_id) or not _valid_package_digest(package_sha256):
            raise ValueError("插件 ID 或包摘要无效。")
        states = self.read()
        state = PluginState(
            plugin_id=plugin_id,
            manifest_version=manifest_version,
            package_sha256=package_sha256,
            enabled=True,
            confirmed_at=self._clock.now(),
        )
        states[plugin_id] = state
        self._write(states)
        return state

    def set_enabled(self, state: PluginState, enabled: bool) -> PluginState:
        """更新已确认插件的启用开关，不改变包摘要或确认时间。"""
        states = self.read()
        current = states.get(state.plugin_id)
        if current != state:
            raise ValueError("插件状态已变化，请重新读取后再操作。")
        if enabled and package_digest(self._plugins_dir / state.plugin_id) != state.package_sha256:
            raise ValueError("插件包内容已变化，必须重新确认。")
        updated = PluginState(
            plugin_id=state.plugin_id,
            manifest_version=state.manifest_version,
            package_sha256=state.package_sha256,
            enabled=enabled,
            confirmed_at=state.confirmed_at,
        )
        states[state.plugin_id] = updated
        self._write(states)
        return updated

    def remove(self, plugin_id: str) -> bool:
        """删除一个插件的授权/启用记录；插件包由卸载流程另行处理。"""
        if not _valid_plugin_id(plugin_id):
            raise ValueError("插件 ID 格式无效。")
        states = self.read()
        if plugin_id not in states:
            return False
        del states[plugin_id]
        self._write(states)
        return True

    def _write(self, states: dict[str, PluginState]) -> None:
        self._plugins_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "format_version": _STATE_FORMAT_VERSION,
            "plugins": {
                plugin_id: {
                    "plugin_id": state.plugin_id,
                    "manifest_version": state.manifest_version,
                    "package_sha256": state.package_sha256,
                    "enabled": state.enabled,
                    "confirmed_at": state.confirmed_at.isoformat(),
                }
                for plugin_id, state in sorted(states.items())
            },
        }
        encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        temporary_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self._plugins_dir,
                prefix=".plugin-state-",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_name = temporary.name
                temporary.write(encoded)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_name, self._path)
        finally:
            if temporary_name is not None:
                Path(temporary_name).unlink(missing_ok=True)

    def write_merged(
        self, states: dict[str, PluginState], *, preserving: dict[str, PluginState]
    ) -> None:
        """在导入暂存区序列化按 ID 合并的宿主状态。"""
        self._write({**preserving, **states})


def package_digest(
    plugin_directory: Path,
    *,
    manifest_bytes: bytes | None = None,
    capture_file: Callable[[str, bytes], None] | None = None,
) -> str:
    """按排序后的包内相对路径与内容计算完整 SHA-256，不跟随符号链接。"""
    if plugin_directory.is_symlink() or plugin_directory.is_junction():
        raise ValueError("插件目录不能是符号链接或目录联接。")
    root = plugin_directory.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("插件路径不是目录。")
    digest = hashlib.sha256()
    files: list[Path] = []
    for path in root.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError("插件包不能包含符号链接或目录联接。")
        if path.is_file():
            files.append(path)
    files.sort(key=lambda path: path.relative_to(root).as_posix())
    for path in files:
        relative = path.relative_to(root).as_posix()
        encoded_path = relative.encode("utf-8")
        content = path.read_bytes()
        if manifest_bytes is not None and relative == "manifest.json":
            if content != manifest_bytes:
                raise ValueError("插件清单在读取期间发生变化。")
            manifest_bytes = None
        digest.update(len(encoded_path).to_bytes(8, "big"))
        digest.update(encoded_path)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
        if capture_file is not None:
            capture_file(relative, content)
    if manifest_bytes is not None:
        raise ValueError("插件清单在读取期间丢失。")
    return digest.hexdigest()


def _valid_record(value: object) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("plugin_id"), str)
        and isinstance(value.get("manifest_version"), str)
        and isinstance(value.get("package_sha256"), str)
        and _valid_package_digest(value["package_sha256"])
        and isinstance(value.get("enabled"), bool)
        and isinstance(value.get("confirmed_at"), str)
    )


def _valid_package_digest(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)


def _valid_plugin_id(value: str) -> bool:
    return (
        bool(value)
        and value[0] in "abcdefghijklmnopqrstuvwxyz0123456789"
        and len(value) <= 64
        and all(character in "abcdefghijklmnopqrstuvwxyz0123456789-" for character in value)
    )
