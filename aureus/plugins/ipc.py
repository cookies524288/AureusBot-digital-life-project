"""插件子进程的 JSON 行 IPC。

宿主和插件子进程各有一个 ``IpcChannel``。读线程只负责分派：收到的请求
交给独立线程处理，否则插件在 ``activate`` 里调用宿主能力时会等不到响应。
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import uuid
from collections.abc import Callable
from typing import Any, BinaryIO

from aureus.plugins.errors import (
    PluginBackendError,
    PluginBackendTimeout,
    PluginCapabilityError,
    PluginPermissionDenied,
    PluginResourceLimitError,
)

MAX_MESSAGE_BYTES = 1024 * 1024
_ERROR_TYPES: dict[str, type[PluginBackendError]] = {
    "PluginPermissionDenied": PluginPermissionDenied,
    "PluginCapabilityError": PluginCapabilityError,
    "PluginBackendTimeout": PluginBackendTimeout,
    "PluginResourceLimitError": PluginResourceLimitError,
}


class IpcClosed(PluginBackendError):  # noqa: N818
    """IPC 连接已经关闭。"""


class IpcRequestError(PluginBackendError):
    """对端返回了失败响应。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def encode_message(message: dict[str, Any]) -> bytes:
    """把一条消息编码成一行 UTF-8 JSON。"""
    try:
        encoded = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise PluginCapabilityError("IPC 消息无法序列化。") from error
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise PluginResourceLimitError(f"IPC 消息超过 {MAX_MESSAGE_BYTES} 字节上限。")
    return encoded + b"\n"


def read_message(stream: BinaryIO) -> dict[str, Any] | None:
    """从二进制流读取一行消息；EOF 返回 None。"""
    line = stream.readline(MAX_MESSAGE_BYTES + 1)
    if not line:
        return None
    if len(line) > MAX_MESSAGE_BYTES or not line.endswith(b"\n"):
        raise PluginResourceLimitError("IPC 消息过长或没有换行。")
    try:
        value = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PluginCapabilityError("IPC 消息不是合法 JSON。") from error
    if not isinstance(value, dict):
        raise PluginCapabilityError("IPC 消息必须是 JSON 对象。")
    return value


def error_payload(error: BaseException) -> dict[str, str]:
    """把宿主异常转换成不会带内部细节的错误响应。"""
    return {"code": type(error).__name__, "message": str(error)}


def exception_from_payload(payload: object) -> PluginBackendError:
    """把对端错误响应还原成对应的异常类型。"""
    if not isinstance(payload, dict):
        return PluginCapabilityError("IPC 对端返回了无效错误。")
    code = str(payload.get("code", "PluginCapabilityError"))
    message = str(payload.get("message", "插件能力调用失败。"))
    error_type = _ERROR_TYPES.get(code, PluginCapabilityError)
    return error_type(message)


class IpcChannel:
    """一条已连接的 JSON 行通道。"""

    def __init__(
        self,
        sock: socket.socket,
        *,
        on_request: Callable[[str, dict[str, Any]], Any],
        name: str = "plugin-ipc",
    ) -> None:
        self._socket = sock
        self._on_request = on_request
        self._name = name
        self._reader = sock.makefile("rb")
        self._writer = sock.makefile("wb")
        self._send_lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._pending_lock = threading.Lock()
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def closed(self) -> bool:
        """连接是否已经关闭。"""
        return self._closed.is_set()

    def start(self) -> None:
        """启动读线程。"""
        if self._thread is not None:
            raise RuntimeError("IPC 通道已经启动过")
        self._thread = threading.Thread(
            target=self._read_loop,
            name=f"{self._name}-reader",
            daemon=True,
        )
        self._thread.start()

    def request(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float,
    ) -> Any:
        """发送请求并等待响应。"""
        if timeout <= 0:
            raise ValueError("IPC 请求超时必须大于 0")
        request_id = uuid.uuid4().hex
        event = threading.Event()
        holder: dict[str, Any] = {}
        with self._pending_lock:
            self._pending[request_id] = (event, holder)
        try:
            self._send(
                {
                    "type": "request",
                    "id": request_id,
                    "method": method,
                    "params": params,
                }
            )
            if not event.wait(timeout):
                raise PluginBackendTimeout(f"插件 IPC 请求 {method} 超时。")
        finally:
            with self._pending_lock:
                self._pending.pop(request_id, None)
        if "error" in holder:
            raise IpcRequestError(
                str(holder["error"].get("code", "PluginCapabilityError")),
                str(holder["error"].get("message", "插件能力调用失败。")),
            )
        return holder.get("result")

    def notify(self, method: str, params: dict[str, Any]) -> None:
        """发送不需要响应的消息。"""
        self._send({"type": "notification", "method": method, "params": params})

    def close(self) -> None:
        """关闭连接并唤醒所有等待者。"""
        if self._closed.is_set():
            return
        self._closed.set()
        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for event, holder in pending:
            holder["error"] = {"code": "IpcClosed", "message": "插件 IPC 连接已关闭。"}
            event.set()
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self._socket.close()
        with contextlib.suppress(OSError):
            self._reader.close()
            self._writer.close()

    def _send(self, message: dict[str, Any]) -> None:
        if self._closed.is_set():
            raise IpcClosed("插件 IPC 连接已经关闭。")
        encoded = encode_message(message)
        with self._send_lock:
            if self._closed.is_set():
                raise IpcClosed("插件 IPC 连接已经关闭。")
            try:
                self._writer.write(encoded)
                self._writer.flush()
            except (OSError, ValueError) as error:
                self.close()
                raise IpcClosed("插件 IPC 写入失败。") from error

    def _read_loop(self) -> None:
        try:
            while not self._closed.is_set():
                message = read_message(self._reader)
                if message is None:
                    break
                message_type = message.get("type")
                if message_type == "response":
                    self._deliver_response(message)
                elif message_type == "request":
                    threading.Thread(
                        target=self._handle_request,
                        args=(message,),
                        name=f"{self._name}-request",
                        daemon=True,
                    ).start()
                elif message_type == "notification":
                    threading.Thread(
                        target=self._handle_notification,
                        args=(message,),
                        name=f"{self._name}-notification",
                        daemon=True,
                    ).start()
        except (OSError, PluginBackendError):
            pass
        finally:
            self.close()

    def _deliver_response(self, message: dict[str, Any]) -> None:
        request_id = str(message.get("id", ""))
        with self._pending_lock:
            pending = self._pending.get(request_id)
        if pending is None:
            return
        event, holder = pending
        if message.get("ok") is True:
            holder["result"] = message.get("result")
        else:
            holder["error"] = message.get("error")
        event.set()

    def _handle_request(self, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params")
        if (
            not isinstance(request_id, str)
            or not isinstance(method, str)
            or not isinstance(params, dict)
        ):
            return
        try:
            result = self._on_request(method, params)
        except BaseException as error:
            self._send_response(request_id, ok=False, error=error_payload(error))
        else:
            self._send_response(request_id, ok=True, result=result)

    def _handle_notification(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params")
        if not isinstance(method, str) or not isinstance(params, dict):
            return
        with contextlib.suppress(Exception):
            self._on_request(method, params)

    def _send_response(
        self,
        request_id: str,
        *,
        ok: bool,
        result: Any = None,
        error: dict[str, str] | None = None,
    ) -> None:
        message: dict[str, Any] = {"type": "response", "id": request_id, "ok": ok}
        if ok:
            message["result"] = result
        else:
            message["error"] = error or {
                "code": "PluginCapabilityError",
                "message": "插件能力调用失败。",
            }
        with contextlib.suppress(PluginBackendError):
            self._send(message)
