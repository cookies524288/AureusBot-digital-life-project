"""Exchange one local control request with the Windows launcher over its named pipe."""

import contextlib
import ctypes
import hashlib
import io
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import IO

from .debug_chain import InstanceChain

# D186 allows the launcher a short startup window before the pipe appears.
_PIPE_WAIT_SECONDS = 5.0
_PIPE_POLL_SECONDS = 0.5
_PIPE_RETRY_SECONDS = 0.2
_PIPE_RESPONSE_LIMIT_BYTES = 4096
_ERROR_PIPE_BUSY = 231
_PIPE_PREFIX = "\\\\.\\pipe\\"


class ControlError(Exception):
    """Report an unavailable channel, rejected command or malformed response."""


def _root_hash(project_root: Path) -> str:
    """Match C# path normalization and the first 16 hex digits of its SHA-256 digest."""
    canonical = os.path.normcase(str(project_root.resolve())).rstrip("\\/")
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _pipe_name(project_root: Path) -> str:
    """Derive the shared control pipe name from the project root."""
    return _PIPE_PREFIX + "AureusControl-" + _root_hash(project_root)


def _pipe_exists(pipe_name: str) -> bool:
    """Count a busy named pipe as present."""
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if kernel32.WaitNamedPipeW(ctypes.c_wchar_p(pipe_name), 0):
            return True
        return ctypes.get_last_error() == _ERROR_PIPE_BUSY
    except OSError:
        return False


def wait_for_pipe(chain: InstanceChain) -> bool:
    """Allow the launcher time to publish its pipe before identifying a legacy build."""
    pipe_name = _pipe_name(chain.project_root)
    deadline = time.monotonic() + _PIPE_WAIT_SECONDS
    while True:
        if _pipe_exists(pipe_name):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_PIPE_POLL_SECONDS)


def _connect_pipe(pipe_name: str, timeout: float) -> IO[bytes]:
    """Retry a busy pipe connection up to the timeout."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return io.FileIO(pipe_name, "r+b")
        except OSError as error:
            if time.monotonic() >= deadline:
                raise ControlError("无法连接本地控制通道。") from error
            time.sleep(_PIPE_RETRY_SECONDS)


def _read_line(handle: IO[bytes]) -> bytes:
    """Read one bounded line byte by byte to avoid buffering the pipe."""
    data = bytearray()
    while len(data) < _PIPE_RESPONSE_LIMIT_BYTES:
        chunk = handle.read(1)
        if not chunk:
            break
        data += chunk
        if chunk == b"\n":
            return bytes(data)
    if not data:
        raise ControlError("控制通道没有返回响应。")
    raise ControlError("控制通道响应过长或没有结束。")


def _exchange_pipe(pipe_name: str, payload: bytes, timeout: float) -> bytes:
    """Write once and read on a worker thread to bound the response wait."""
    handle = _connect_pipe(pipe_name, timeout)
    try:
        try:
            handle.write(payload)
        except OSError as error:
            raise ControlError("控制通道写入失败。") from error
        result: list[bytes] = []
        errors: list[Exception] = []

        def read_response() -> None:
            try:
                result.append(_read_line(handle))
            except (OSError, ControlError) as error:
                errors.append(error)

        worker = threading.Thread(target=read_response, daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            raise ControlError("控制通道没有响应。")
        if errors or not result:
            raise ControlError("控制通道读取失败。")
        return result[0]
    finally:
        with contextlib.suppress(OSError):
            handle.close()


def send_control(chain: InstanceChain, command: str) -> None:
    """Send one restart or shutdown command and require an accepted response."""
    if command not in ("restart", "shutdown"):
        raise ControlError("不支持的控制命令。")
    payload = json.dumps({"command": command}, separators=(",", ":")).encode("utf-8") + b"\n"
    response = _exchange_pipe(_pipe_name(chain.project_root), payload, _PIPE_WAIT_SECONDS)
    try:
        data = json.loads(response.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ControlError("控制通道响应格式不正确。") from error
    if not isinstance(data, dict) or data.get("ok") is not True or data.get("state") != "accepted":
        raise ControlError("控制通道拒绝了请求。")
