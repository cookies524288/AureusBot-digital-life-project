"""用户插件后端子进程入口。

子进程只通过回环 JSON 行 IPC 调用宿主能力；它不打开数据库，也不读取
identity/secrets。入口路径由宿主先按 manifest 和摘要核验。
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import socket
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any

from aureus.plugins.ipc import IpcChannel
from aureus.plugins.runtime import _RpcCapabilityCaller
from aureus.plugins.sdk import CallbackRegistry, PluginContext


class _BackendProcess:
    """子进程内的模块和上下文。"""

    def __init__(self, plugin_id: str, root: Path, entry: str, channel: IpcChannel) -> None:
        self._plugin_id = plugin_id
        self._root = root
        self._entry = entry
        self._channel = channel
        self._callbacks = CallbackRegistry()
        self._module: ModuleType | None = None
        self._context: PluginContext | None = None
        self._stop = threading.Event()

    def handle(self, method: str, params: dict[str, Any]) -> Any:
        """处理宿主发来的生命周期和回调请求。"""
        if method == "activate":
            self._activate()
            return {"plugin_id": self._plugin_id}
        if method == "callback":
            token = params.get("token")
            if not isinstance(token, str):
                raise ValueError("定时回调 token 无效。")
            callback = self._callbacks.get(token)
            if callback is None:
                raise ValueError("定时回调不存在或已经取消。")
            callback()
            return {"ok": True}
        if method == "deactivate":
            self._deactivate()
            return {"ok": True}
        if method == "shutdown":
            self._stop.set()
            return {"ok": True}
        raise ValueError(f"未知插件后端请求：{method}")

    def wait(self) -> None:
        """保持子进程存活，直到宿主要求关闭或 IPC 断开。"""
        while not self._stop.wait(0.1):
            if self._channel.closed:
                return

    def _activate(self) -> None:
        if self._module is not None:
            return
        sys.path.insert(0, str(self._root))
        try:
            self._module = _load_module(self._plugin_id, self._root, self._entry)
            self._context = PluginContext(
                self._plugin_id,
                _RpcCapabilityCaller(self._channel),
                callbacks=self._callbacks,
            )
            hook = getattr(self._module, "activate", None)
            if hook is not None:
                result = hook(self._context)
                if inspect.isawaitable(result):
                    raise ValueError("插件后端 activate 不能返回 awaitable。")
        except BaseException:
            sys.path.remove(str(self._root))
            raise

    def _deactivate(self) -> None:
        module = self._module
        if module is None:
            return
        hook = getattr(module, "deactivate", None)
        if hook is not None:
            result = hook()
            if inspect.isawaitable(result):
                raise ValueError("插件后端 deactivate 不能返回 awaitable。")
        self._callbacks.clear()


def _load_module(plugin_id: str, root: Path, entry: str) -> ModuleType:
    path = root.joinpath(*entry.removeprefix("./").split("/")).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("插件后端入口指向包外。")
    module_spec = importlib.util.spec_from_file_location(f"aureus_plugin_{plugin_id}", path)
    if module_spec is None or module_spec.loader is None:
        raise ValueError("无法加载插件后端入口。")
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    """连接宿主并运行插件后端。"""
    parser = argparse.ArgumentParser(prog="aureus-plugin-backend")
    parser.add_argument("--plugin-id", required=True)
    parser.add_argument("--plugin-root", required=True)
    parser.add_argument("--entry", required=True)
    parser.add_argument("--ipc-host", required=True)
    parser.add_argument("--ipc-port", required=True, type=int)
    parser.add_argument("--token", required=True)
    args = parser.parse_args(argv)
    sock = socket.create_connection((args.ipc_host, args.ipc_port), timeout=10.0)
    sock.settimeout(None)
    holder: list[_BackendProcess] = []

    def handle(method: str, params: dict[str, Any]) -> Any:
        if not holder:
            raise RuntimeError("插件后端尚未初始化。")
        return holder[0].handle(method, params)

    channel = IpcChannel(sock, on_request=handle, name="plugin-child")
    channel.start()
    process = _BackendProcess(
        args.plugin_id,
        Path(args.plugin_root),
        args.entry,
        channel,
    )
    holder.append(process)
    try:
        channel.request(
            "hello",
            {"token": args.token, "plugin_id": args.plugin_id},
            timeout=10.0,
        )
        process.wait()
    finally:
        channel.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
