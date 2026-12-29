"""Manage the optional local SnowLuma installation without exporting its settings."""

import os
import subprocess
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from threading import RLock

from aureus.common import AureusPaths, QQConfig
from aureus.common.paths import PROJECT_ROOT

from .snowluma_config import (
    Binding,
    MissingListenerError,
    SnowLumaError,
    console_port,
    read_binding,
)
from .snowluma_windows import check_stopped, listener_pid

_CHILD_ENV = {
    "APPDATA",
    "LOCALAPPDATA",
    "USERPROFILE",
    "PROGRAMDATA",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "PATH",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
}


@dataclass(frozen=True, slots=True)
class SnowLumaStatus:
    """Expose only the local control state, never account or connection credentials."""

    enabled: bool
    running: bool
    console_url: str | None
    message: str
    restart_required: bool


class SnowLuma:
    """Own the child launched by this Core only."""

    def __init__(self, paths: AureusPaths, qq: QQConfig) -> None:
        self._marker = paths.snowluma_enabled_file
        self._root = Path(os.environ.get("AUREUS_SNOWLUMA_DIR") or PROJECT_ROOT / "SnowLuma")
        self._qq = qq
        self._manual = bool(qq.enabled or qq.endpoint or qq.account_id or qq.token_key)
        self._child: subprocess.Popen[bytes] | None = None
        self._error = ""
        self._lock = RLock()
        self._closed = False
        self.binding: Binding | None = None

    def start(self) -> QQConfig:
        """Resolve the effective QQ route before Core wires its channels."""
        if self._marker.is_file():
            try:
                self.binding = self._launch()
            except SnowLumaError as error:
                self._error = str(error)
        return self.binding.qq if self.binding else self._qq

    def _launch(self) -> Binding | None:
        port = console_port(self._root)
        stopped = partial(check_stopped, self._root, port)
        stopped()
        binding = None
        if not self._manual:
            binding = read_binding(self._root, self._qq, check_stopped=stopped)
            if binding and (port == binding.port or listener_pid(binding.port) is not None):
                raise SnowLumaError("SnowLuma 的 OneBot 端口已被占用，请检查端口。")
        try:
            self._child = subprocess.Popen(
                [self._root / "node.exe", "./index.mjs"],
                cwd=self._root,
                env={name: os.environ[name] for name in _CHILD_ENV if name in os.environ},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            raise SnowLumaError("无法启动 SnowLuma，请检查安装文件及运行权限。") from None
        if self._child.poll() is not None:
            raise SnowLumaError("SnowLuma 启动后已退出，请检查其日志。")
        return binding

    def _running(self) -> bool:
        return self._child is not None and self._child.poll() is None

    def can_connect(self) -> bool:
        """Check ownership before each managed handshake, including after a disconnect."""
        with self._lock:
            if not self._running() or self._child is None or self.binding is None:
                return False
            try:
                return (
                    read_binding(self._root, self._qq) == self.binding
                    and listener_pid(self.binding.port) == self._child.pid
                )
            except SnowLumaError as error:
                self._error = str(error)
                return False

    def _stop(self) -> None:
        child = self._child
        if child is not None and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                raise SnowLumaError("未能停止托管的 SnowLuma，请检查进程。") from None
        self._child = None

    def close(self) -> None:
        """Release the owned child without resetting the persistent preference."""
        with self._lock:
            self._closed = True
            self._stop()

    def set_enabled(self, enabled: bool) -> SnowLumaStatus:
        """Serialize API operations and keep the process consistent with the switch."""
        with self._lock:
            if self._closed:
                raise SnowLumaError("Aureus 正在退出。")
            try:
                if enabled:
                    if not self._running():
                        self._launch()
                    if not self._marker.exists():
                        self._marker.touch(exist_ok=False)
                else:
                    self._stop()
                    self._marker.unlink(missing_ok=True)
            except OSError:
                self._stop()
                raise SnowLumaError("未能保存 SnowLuma 开关，请检查数据目录权限。") from None
            self._error = ""
            return self.status(local=True)

    def status(self, *, local: bool) -> SnowLumaStatus:
        """Expose the link only after a child-owned listener appears on this machine."""
        with self._lock:
            enabled = self._marker.is_file()
            running = self._running()
            url = None
            restart = False
            try:
                if not local:
                    message = "请在运行 Aureus 的电脑上管理 SnowLuma。"
                elif not enabled:
                    console_port(self._root)
                    message = "开启后，请在 SnowLuma 控制台登录 QQ。"
                elif not running or self._child is None:
                    message = self._error or "SnowLuma 已退出，请检查其日志后重新开启。"
                else:
                    port = console_port(self._root)
                    pid = listener_pid(port)
                    if pid is None:
                        message = "正在等待 SnowLuma 控制台启动。"
                    elif pid != self._child.pid:
                        message = "控制台端口由其他程序占用。"
                    else:
                        url = f"http://127.0.0.1:{port}/"
                        message, restart = self._connection_status()
            except SnowLumaError as error:
                message = str(error)
                restart = isinstance(error, MissingListenerError)
            return SnowLumaStatus(enabled, running, url, message, restart)

    def _connection_status(self) -> tuple[str, bool]:
        if self._manual:
            return "已保留手动设置的 QQ 连接。", False
        binding = read_binding(self._root, self._qq)
        if binding is None:
            return "请打开 SnowLuma 控制台登录 QQ，登录后重启 Aureus。", False
        if binding != self.binding:
            return "请重启 Aureus 以应用 QQ 连接。", True
        pid = listener_pid(binding.port)
        if pid is None:
            return "正在等待 SnowLuma 的本机 QQ 端口。", False
        if self._child is None or pid != self._child.pid:
            return "QQ 端口由其他程序占用。", False
        return "SnowLuma 已运行，连接状态请查看 QQ 页面。", False
