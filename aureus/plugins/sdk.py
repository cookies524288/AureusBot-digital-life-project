"""插件后端 SDK：插件只看到宿主提供的受限能力，不接触核心对象。"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from typing import Any, Protocol

from aureus.plugins.errors import PluginCapabilityError


class CapabilityCaller(Protocol):
    """把能力调用送到宿主；进程内和子进程各有一种实现。"""

    def call(self, method: str, params: dict[str, Any]) -> Any:
        """执行一次能力调用，失败时抛 PluginBackendError。"""
        ...


class CallbackRegistry:
    """保存插件侧定时回调；宿主只拿到不可猜的 token。"""

    def __init__(self) -> None:
        self._callbacks: dict[str, Callable[[], Any]] = {}
        self._lock = threading.Lock()

    def add(self, token: str, callback: Callable[[], Any]) -> None:
        """登记回调。"""
        if not callable(callback):
            raise PluginCapabilityError("定时回调必须是可调用对象。")
        with self._lock:
            self._callbacks[token] = callback

    def pop(self, token: str) -> Callable[[], Any] | None:
        """移除并返回回调。"""
        with self._lock:
            return self._callbacks.pop(token, None)

    def get(self, token: str) -> Callable[[], Any] | None:
        """按 token 查找回调。"""
        with self._lock:
            return self._callbacks.get(token)

    def clear(self) -> None:
        """清空全部回调。"""
        with self._lock:
            self._callbacks.clear()


class StorageView:
    """storage 能力的插件侧接口。"""

    def __init__(self, caller: CapabilityCaller) -> None:
        self._caller = caller

    def get(self, key: str) -> Any:
        """读取一个键。"""
        return self._caller.call("storage.get", {"key": key})

    def set(self, key: str, value: Any) -> None:
        """写入一个 JSON 值。"""
        self._caller.call("storage.set", {"key": key, "value": value})

    def delete(self, key: str) -> bool:
        """删除一个键。"""
        return bool(self._caller.call("storage.delete", {"key": key}))

    def keys(self) -> list[str]:
        """列出键名。"""
        result = self._caller.call("storage.keys", {})
        if not isinstance(result, list):
            raise PluginCapabilityError("storage.keys 返回了无效结果。")
        return [str(key) for key in result]


class ScheduleView:
    """schedule 能力的插件侧接口。"""

    def __init__(self, caller: CapabilityCaller, callbacks: CallbackRegistry) -> None:
        self._caller = caller
        self._callbacks = callbacks
        self._handles: dict[str, str] = {}

    def after(
        self,
        seconds: float,
        callback: Callable[[], Any],
        *,
        name: str = "",
    ) -> str:
        """在若干秒后执行一次。"""
        return self._register(seconds, None, callback, name)

    def every(
        self,
        seconds: float,
        callback: Callable[[], Any],
        *,
        name: str = "",
    ) -> str:
        """每隔若干秒执行一次。"""
        return self._register(seconds, seconds, callback, name)

    def cancel(self, handle: str) -> bool:
        """取消一个由本插件注册的任务。"""
        if not isinstance(handle, str) or not handle:
            raise PluginCapabilityError("定时任务句柄无效。")
        result = bool(self._caller.call("schedule.cancel", {"handle": handle}))
        if result:
            token = self._handles.pop(handle, None)
            if token is not None:
                self._callbacks.pop(token)
        return result

    def _register(
        self,
        seconds: float,
        interval: float | None,
        callback: Callable[[], Any],
        name: str,
    ) -> str:
        if not isinstance(seconds, (int, float)) or seconds < 0:
            raise PluginCapabilityError("定时任务延迟必须是不小于 0 的数字。")
        token = uuid.uuid4().hex
        self._callbacks.add(token, callback)
        try:
            handle = self._caller.call(
                "schedule.register",
                {
                    "token": token,
                    "delay_seconds": float(seconds),
                    "interval_seconds": None if interval is None else float(interval),
                    "name": name,
                },
            )
        except Exception:
            self._callbacks.pop(token)
            raise
        if not isinstance(handle, str) or not handle:
            self._callbacks.pop(token)
            raise PluginCapabilityError("宿主没有返回有效的定时任务句柄。")
        self._handles[handle] = token
        return handle


class HttpView:
    """http 能力的插件侧接口。"""

    def __init__(self, caller: CapabilityCaller) -> None:
        self._caller = caller

    def get(self, url: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]:
        """发起 GET 请求。"""
        return self._request("GET", url, headers=headers)

    def post(
        self,
        url: str,
        *,
        content: str | bytes | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """发起 POST 请求。"""
        return self._request("POST", url, headers=headers, content=content, json_body=json)

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None,
        content: str | bytes | None = None,
        json_body: Any = None,
    ) -> dict[str, Any]:
        result = self._caller.call(
            "http.request",
            {
                "method": method,
                "url": url,
                "headers": headers,
                "content": content,
                "json": json_body,
            },
        )
        if not isinstance(result, dict):
            raise PluginCapabilityError("HTTP 能力返回了无效结果。")
        return result


class ModelView:
    """model 能力的插件侧接口。"""

    def __init__(self, caller: CapabilityCaller) -> None:
        self._caller = caller

    def call(
        self,
        organ_id: str,
        prompt: str,
        *,
        system_context: str = "",
    ) -> dict[str, Any]:
        """经宿主安全网关调用器官。"""
        result = self._caller.call(
            "model.call",
            {
                "organ_id": organ_id,
                "prompt": prompt,
                "system_context": system_context,
            },
        )
        if not isinstance(result, dict):
            raise PluginCapabilityError("模型能力返回了无效结果。")
        return result


class PluginContext:
    """传给插件后端的全部宿主能力。"""

    def __init__(
        self,
        plugin_id: str,
        caller: CapabilityCaller,
        *,
        callbacks: CallbackRegistry | None = None,
    ) -> None:
        self._caller = caller
        self.plugin_id = plugin_id
        self.storage = StorageView(caller)
        self.schedule = ScheduleView(caller, callbacks or CallbackRegistry())
        self.http = HttpView(caller)
        self.model = ModelView(caller)

    def refresh_meme_catalog_if_due(self) -> None:
        """请求宿主在用户启用自动同步且到期时刷新公共梗库。"""
        self._caller.call("meme-catalog.refresh_if_due", {})
