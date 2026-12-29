"""插件后端 storage 能力：按插件 ID 隔离的 JSON 小仓库。

数据放在数据根的 ``plugin-data/<plugin-id>/storage.json``，不写进插件包，
因此不会改变 D266 的整包摘要。这里不提供 SQL、文件路径或跨插件访问。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from aureus.plugins.errors import PluginBackendError, PluginResourceLimitError

PLUGIN_ID_PATTERN = r"[a-z0-9][a-z0-9-]{0,63}"
MAX_STORAGE_BYTES = 256 * 1024
MAX_KEY_LENGTH = 128


class PluginStorage:
    """一个插件命名空间内的键值存储。"""

    def __init__(self, root: Path, plugin_id: str, *, max_bytes: int = MAX_STORAGE_BYTES) -> None:
        if re.fullmatch(PLUGIN_ID_PATTERN, plugin_id) is None:
            raise ValueError("插件 ID 格式无效。")
        if max_bytes <= 0:
            raise ValueError("插件存储上限必须大于 0。")
        self._root = root
        self._plugin_id = plugin_id
        self._directory = root / plugin_id
        self._path = self._directory / "storage.json"
        self._max_bytes = max_bytes

    def get(self, key: str) -> Any:
        """读取一个键；不存在返回 None。"""
        return self._read().get(_validate_key(key))

    def set(self, key: str, value: Any) -> None:
        """写入一个 JSON 值，并检查整个命名空间的大小。"""
        normalized_key = _validate_key(key)
        data = self._read()
        data[normalized_key] = value
        self._write(data)

    def delete(self, key: str) -> bool:
        """删除一个键；原来不存在返回 False。"""
        normalized_key = _validate_key(key)
        data = self._read()
        if normalized_key not in data:
            return False
        del data[normalized_key]
        self._write(data)
        return True

    def keys(self) -> list[str]:
        """列出当前命名空间的所有键。"""
        return sorted(self._read())

    def clear(self) -> None:
        """清空当前插件的数据；卸载时由宿主调用。"""
        if self._directory.exists():
            self._write({})

    def remove_namespace(self) -> None:
        """删除整个插件数据目录；只删除本插件命名空间。"""
        if not self._directory.exists():
            return
        if self._directory.is_symlink() or self._directory.is_junction():
            raise PluginBackendError("插件数据目录不能是链接，拒绝清理。")
        root = self._root.resolve(strict=False)
        target = self._directory.resolve(strict=False)
        if target.parent != root:
            raise PluginBackendError("插件数据目录越界，拒绝清理。")
        shutil.rmtree(target)

    def _read(self) -> dict[str, Any]:
        if self._path.is_symlink() or self._path.is_junction():
            raise PluginBackendError("插件存储文件不能是链接。")
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise PluginBackendError("插件存储文件读取失败或格式无效。") from error
        if not isinstance(raw, dict):
            raise PluginBackendError("插件存储文件必须是 JSON 对象。")
        return raw

    def _write(self, data: dict[str, Any]) -> None:
        try:
            encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        except (TypeError, ValueError) as error:
            raise PluginBackendError("插件存储值必须是可序列化为 JSON 的对象。") from error
        size = len(encoded.encode("utf-8"))
        if size > self._max_bytes:
            raise PluginResourceLimitError(
                f"插件存储超过 {self._max_bytes} 字节上限（当前 {size} 字节）。"
            )
        if self._directory.exists() and (
            self._directory.is_symlink() or self._directory.is_junction()
        ):
            raise PluginBackendError("插件数据目录不能是链接。")
        self._directory.mkdir(parents=True, exist_ok=True)
        temporary_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self._directory,
                prefix=".storage-",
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


def _validate_key(key: str) -> str:
    if (
        not isinstance(key, str)
        or not key
        or len(key) > MAX_KEY_LENGTH
        or any(character in key for character in "\r\n\t")
    ):
        raise PluginBackendError("插件存储键无效。")
    return key
