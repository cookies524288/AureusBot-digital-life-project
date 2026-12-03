"""插件后端运行体：官方进程内加载，用户插件独立子进程。"""

from __future__ import annotations

import contextlib
import importlib.util
import inspect
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from types import ModuleType
from typing import Any

from aureus.common.plugin_scope import PluginPermissions
from aureus.plugins.errors import (
    PluginBackendCrashed,
    PluginBackendError,
    PluginBackendTimeout,
    PluginCapabilityError,
)
from aureus.plugins.ipc import IpcChannel, IpcRequestError, exception_from_payload
from aureus.plugins.sdk import CallbackRegistry, CapabilityCaller, PluginContext

logger = logging.getLogger(__name__)

DEFAULT_STARTUP_TIMEOUT_SECONDS = 5.0
DEFAULT_CALLBACK_TIMEOUT_SECONDS = 10.0
DEFAULT_DEACTIVATE_TIMEOUT_SECONDS = 2.0
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BYTECODE_LOCK = threading.RLock()


@dataclass(frozen=True)
class PluginBackendSpec:
    """一个已经核验过的后端包。"""

    plugin_id: str
    source: str
    path: Path
    entry: str
    permissions: PluginPermissions
    manifest_version: str
    package_sha256: str


class LocalPluginRuntime:
    """在 worker 进程内运行官方插件；每次调用都有线程超时。"""

    def __init__(
        self,
        spec: PluginBackendSpec,
        caller: CapabilityCaller,
        *,
        startup_timeout: float = DEFAULT_STARTUP_TIMEOUT_SECONDS,
        callback_timeout: float = DEFAULT_CALLBACK_TIMEOUT_SECONDS,
        deactivate_timeout: float = DEFAULT_DEACTIVATE_TIMEOUT_SECONDS,
    ) -> None:
        self.spec = spec
        self._caller = caller
        self._startup_timeout = startup_timeout
        self._callback_timeout = callback_timeout
        self._deactivate_timeout = deactivate_timeout
        self._callbacks = CallbackRegistry()
        self._module: ModuleType | None = None
        self._stopped = False

    def start(self) -> None:
        """导入模块并调用 activate；卡住只影响本插件线程。"""
        context = PluginContext(
            self.spec.plugin_id,
            self._caller,
            callbacks=self._callbacks,
        )

        def activate() -> None:
            with _without_bytecode():
                self._module = _load_module(self.spec)
                try:
                    hook = getattr(self._module, "activate", None)
                    if hook is not None:
                        result = hook(context)
                        if inspect.isawaitable(result):
                            raise PluginCapabilityError("插件后端 activate 不能返回 awaitable。")
                finally:
                    with contextlib.suppress(ValueError):
                        sys.path.remove(str(self.spec.path))

        _run_with_timeout(
            activate,
            self._startup_timeout,
            f"插件 {self.spec.plugin_id} 启动",
        )

    def invoke_callback(self, token: str) -> None:
        """执行插件登记的回调。"""
        callback = self._callbacks.get(token)
        if callback is None:
            raise PluginCapabilityError("插件回调不存在或已经取消。")
        with _without_bytecode():
            _run_with_timeout(
                callback,
                self._callback_timeout,
                f"插件 {self.spec.plugin_id} 定时回调",
            )

    def stop(self) -> None:
        """调用 deactivate 并清空回调；不删除插件数据。"""
        if self._stopped:
            return
        self._stopped = True
        module = self._module
        if module is not None:
            hook = getattr(module, "deactivate", None)
            if hook is not None:
                try:
                    _run_with_timeout(
                        hook,
                        self._deactivate_timeout,
                        f"插件 {self.spec.plugin_id} 停止",
                    )
                except PluginBackendError:
                    logger.warning("插件 %s 的 deactivate 失败", self.spec.plugin_id)
        self._callbacks.clear()


class SubprocessPluginRuntime:
    """在独立 Python 子进程中运行用户插件；崩溃或卡死不会拖住 worker。"""

    def __init__(
        self,
        spec: PluginBackendSpec,
        capability_handler: Callable[[str, dict[str, Any]], Any],
        *,
        on_failure: Callable[[BaseException], None],
        startup_timeout: float = DEFAULT_STARTUP_TIMEOUT_SECONDS,
        callback_timeout: float = DEFAULT_CALLBACK_TIMEOUT_SECONDS,
        deactivate_timeout: float = DEFAULT_DEACTIVATE_TIMEOUT_SECONDS,
    ) -> None:
        self.spec = spec
        self._capability_handler = capability_handler
        self._on_failure = on_failure
        self._startup_timeout = startup_timeout
        self._callback_timeout = callback_timeout
        self._deactivate_timeout = deactivate_timeout
        self._server: socket.socket | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._channel: IpcChannel | None = None
        self._token = ""
        self._stopping = threading.Event()
        self._hello = threading.Event()
        self._monitor: threading.Thread | None = None
        self._failure_reported = False

    @property
    def pid(self) -> int | None:
        """子进程 PID；尚未启动时为 None。"""
        return None if self._process is None else self._process.pid

    def start(self) -> None:
        """启动子进程、完成握手并调用 activate。"""
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(1)
        port = int(self._server.getsockname()[1])
        self._token = secrets.token_hex(32)
        command = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-u",
            "-m",
            "aureus.plugins.subprocess_entry",
            "--plugin-id",
            self.spec.plugin_id,
            "--plugin-root",
            str(self.spec.path),
            "--entry",
            self.spec.entry,
            "--ipc-host",
            "127.0.0.1",
            "--ipc-port",
            str(port),
            "--token",
            self._token,
        ]
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
        try:
            self._process = subprocess.Popen(
                command,
                cwd=_PROJECT_ROOT,
                env=_child_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            connection = self._accept_connection()
            self._channel = IpcChannel(
                connection,
                on_request=self._handle_request,
                name=f"plugin-{self.spec.plugin_id}",
            )
            self._channel.start()
            if not self._hello.wait(self._startup_timeout):
                raise PluginBackendTimeout(f"插件 {self.spec.plugin_id} 子进程没有完成握手。")
            self._channel.request("activate", {}, timeout=self._startup_timeout)
        except BaseException:
            self._terminate()
            raise
        self._monitor = threading.Thread(
            target=self._monitor_process,
            name=f"aureus-plugin-monitor-{self.spec.plugin_id}",
            daemon=True,
        )
        self._monitor.start()

    def invoke_callback(self, token: str) -> None:
        """让插件子进程执行定时回调。"""
        channel = self._require_channel()
        try:
            channel.request("callback", {"token": token}, timeout=self._callback_timeout)
        except IpcRequestError as error:
            self._report_failure(error)
            raise
        except PluginBackendError as error:
            self._report_failure(error)
            self._stopping.set()
            self._terminate()
            raise

    def stop(self) -> None:
        """正常请求插件停用，再结束子进程。"""
        self._stopping.set()
        channel = self._channel
        if channel is not None and not channel.closed:
            try:
                channel.request("deactivate", {}, timeout=self._deactivate_timeout)
            except PluginBackendError:
                logger.warning("插件 %s 的 deactivate 没有正常返回", self.spec.plugin_id)
            with contextlib.suppress(PluginBackendError):
                channel.notify("shutdown", {})
        self._terminate()
        monitor = self._monitor
        if monitor is not None:
            monitor.join(timeout=2.0)

    def _accept_connection(self) -> socket.socket:
        assert self._server is not None
        assert self._process is not None
        deadline = monotonic() + self._startup_timeout
        self._server.settimeout(0.05)
        while monotonic() < deadline:
            if self._process.poll() is not None:
                raise PluginBackendCrashed(
                    f"插件 {self.spec.plugin_id} 子进程在连接宿主前退出"
                    f"（退出码 {self._process.returncode}）。"
                )
            try:
                connection, _address = self._server.accept()
            except TimeoutError:
                continue
            connection.settimeout(None)
            return connection
        raise PluginBackendTimeout(f"插件 {self.spec.plugin_id} 子进程没有在启动超时内连接宿主。")

    def _handle_request(self, method: str, params: dict[str, Any]) -> Any:
        if method == "hello":
            if params.get("token") != self._token:
                raise PluginCapabilityError("插件子进程握手令牌无效。")
            if params.get("plugin_id") != self.spec.plugin_id:
                raise PluginCapabilityError("插件子进程握手 ID 无效。")
            self._hello.set()
            return {"plugin_id": self.spec.plugin_id}
        return self._capability_handler(method, params)

    def _monitor_process(self) -> None:
        process = self._process
        if process is None:
            return
        returncode = process.wait()
        if not self._stopping.is_set():
            self._report_failure(
                PluginBackendCrashed(
                    f"插件 {self.spec.plugin_id} 子进程意外退出（退出码 {returncode}）。"
                )
            )
        self._close_channel()

    def _report_failure(self, error: BaseException) -> None:
        if self._failure_reported:
            return
        self._failure_reported = True
        try:
            self._on_failure(error)
        except Exception:
            logger.exception("处理插件 %s 失败状态时出错", self.spec.plugin_id)

    def _require_channel(self) -> IpcChannel:
        channel = self._channel
        if channel is None or channel.closed:
            raise PluginBackendCrashed(f"插件 {self.spec.plugin_id} 子进程没有运行。")
        return channel

    def _terminate(self) -> None:
        self._close_channel()
        server = self._server
        self._server = None
        if server is not None:
            with contextlib.suppress(OSError):
                server.close()
        process = self._process
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    logger.warning("插件 %s 子进程没有在强制结束后退出", self.spec.plugin_id)

    def _close_channel(self) -> None:
        channel = self._channel
        self._channel = None
        if channel is not None:
            channel.close()


class _RpcCapabilityCaller(CapabilityCaller):
    """子进程侧的能力调用器。"""

    def __init__(self, channel: IpcChannel, timeout: float = 60.0) -> None:
        self._channel = channel
        self._timeout = timeout

    def call(self, method: str, params: dict[str, Any]) -> Any:
        try:
            return self._channel.request(method, params, timeout=self._timeout)
        except IpcRequestError as error:
            raise exception_from_payload({"code": error.code, "message": error.message}) from error


def _load_module(spec: PluginBackendSpec) -> ModuleType:
    entry = spec.path.joinpath(*spec.entry.removeprefix("./").split("/")).resolve()
    if not entry.is_relative_to(spec.path.resolve()):
        raise PluginCapabilityError("插件后端入口指向包外。")
    module_name = f"aureus_plugin_{spec.plugin_id}_{spec.package_sha256[:12]}"
    module_spec = importlib.util.spec_from_file_location(module_name, entry)
    if module_spec is None or module_spec.loader is None:
        raise PluginCapabilityError("无法加载插件后端入口。")
    module = importlib.util.module_from_spec(module_spec)
    sys.path.insert(0, str(spec.path))
    try:
        module_spec.loader.exec_module(module)
    except BaseException:
        with contextlib.suppress(ValueError):
            sys.path.remove(str(spec.path))
        raise
    return module


def _run_with_timeout(function: Callable[[], Any], timeout: float, label: str) -> None:
    """在独立守护线程运行同步插件代码；超时不让宿主线程一起卡住。"""
    errors: list[BaseException] = []

    def target() -> None:
        try:
            function()
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=target, name=f"{label}-runner", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise PluginBackendTimeout(f"{label}超时（{timeout:g} 秒）。")
    if errors:
        raise errors[0]


def _child_environment() -> dict[str, str]:
    """子进程只保留运行 Python 所需变量，不继承密钥或数据根配置。"""
    allowed = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "TMPDIR",
        "VIRTUAL_ENV",
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONIOENCODING",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
    }
    environment = {name: value for name, value in os.environ.items() if name in allowed}
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(_PROJECT_ROOT), *([existing_pythonpath] if existing_pythonpath else [])]
    )
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


@contextmanager
def _without_bytecode():
    """官方插件导入/回调期间不往插件包写 __pycache__，避免改变整包摘要。"""
    with _BYTECODE_LOCK:
        previous = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            yield
        finally:
            sys.dont_write_bytecode = previous
