"""插件后端 http 能力：域名白名单、超时和响应大小上限。

不跟随重定向，避免允许域名通过 302 跳到另一个域名；不解析 DNS，也不接受
IP 字面量，避免把「允许的域名」变成任意私网访问入口。
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from aureus.common.plugin_scope import PluginPermissions, PluginScopeError, validate_http_url
from aureus.plugins.errors import PluginCapabilityError, PluginResourceLimitError

MAX_REQUEST_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 10.0
MAX_HEADER_COUNT = 20
MAX_HEADER_BYTES = 8 * 1024
_FORBIDDEN_HEADERS = frozenset({"host", "content-length", "transfer-encoding"})


class PluginHttpClient:
    """按插件权限发起的受限 HTTP 请求。"""

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not 0 < timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise ValueError("插件 HTTP 超时必须大于 0 且不超过 10 秒。")
        self._timeout_seconds = timeout_seconds
        self._client = httpx.Client(
            transport=transport,
            timeout=timeout_seconds,
            follow_redirects=False,
        )

    def request(
        self,
        permissions: PluginPermissions,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        content: str | bytes | None = None,
        json_body: Any = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """发起一次受限请求，返回状态、响应头和受限长度的正文。"""
        normalized_method = method.upper() if isinstance(method, str) else ""
        if normalized_method not in {"GET", "POST"}:
            raise PluginCapabilityError("插件 HTTP 只允许 GET 或 POST。")
        try:
            target = validate_http_url(url, permissions)
        except PluginScopeError as error:
            raise PluginCapabilityError(str(error)) from error
        normalized_headers = _validate_headers(headers)
        timeout = self._timeout_seconds if timeout_seconds is None else timeout_seconds
        if not 0 < timeout <= MAX_TIMEOUT_SECONDS:
            raise PluginCapabilityError("插件 HTTP 超时必须在 0–10 秒之间。")
        request_content: bytes | None
        if content is not None and json_body is not None:
            raise PluginCapabilityError("HTTP 请求不能同时提供 content 和 json。")
        if content is None:
            request_content = None
        elif isinstance(content, str):
            request_content = content.encode("utf-8")
        elif isinstance(content, bytes):
            request_content = content
        else:
            raise PluginCapabilityError("HTTP 请求正文必须是字符串或字节。")
        if request_content is not None and len(request_content) > MAX_REQUEST_BYTES:
            raise PluginResourceLimitError(f"HTTP 请求正文超过 {MAX_REQUEST_BYTES} 字节上限。")
        if json_body is not None:
            try:
                request_content = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            except (TypeError, ValueError) as error:
                raise PluginCapabilityError("HTTP JSON 正文无法序列化。") from error
            if len(request_content) > MAX_REQUEST_BYTES:
                raise PluginResourceLimitError(f"HTTP 请求正文超过 {MAX_REQUEST_BYTES} 字节上限。")
            normalized_headers.setdefault("Content-Type", "application/json")

        try:
            with self._client.stream(
                normalized_method,
                f"{target.scheme}://{target.host}"
                + (f":{target.port}" if _is_explicit_port(target.scheme, target.port) else "")
                + _path_and_query(url),
                headers=normalized_headers,
                content=request_content,
                timeout=timeout,
            ) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise PluginResourceLimitError(
                            f"HTTP 响应超过 {MAX_RESPONSE_BYTES} 字节上限。"
                        )
                encoding = response.encoding or "utf-8"
                return {
                    "status": response.status_code,
                    "content_type": response.headers.get("content-type"),
                    "text": bytes(body).decode(encoding, errors="replace"),
                    "bytes": len(body),
                }
        except PluginResourceLimitError:
            raise
        except httpx.HTTPError as error:
            raise PluginCapabilityError(f"HTTP 请求失败：{type(error).__name__}") from error

    def close(self) -> None:
        """关闭连接池。"""
        self._client.close()


def _validate_headers(headers: dict[str, str] | None) -> dict[str, str]:
    if headers is None:
        return {}
    if not isinstance(headers, dict) or len(headers) > MAX_HEADER_COUNT:
        raise PluginCapabilityError("HTTP 请求头必须是数量有限的对象。")
    result: dict[str, str] = {}
    size = 0
    for name, value in headers.items():
        if (
            not isinstance(name, str)
            or not isinstance(value, str)
            or not name
            or not (name + value).isascii()
            or any(character in name + value for character in "\r\n")
            or name.lower() in _FORBIDDEN_HEADERS
        ):
            raise PluginCapabilityError("HTTP 请求头无效。")
        size += len(name) + len(value)
        if size > MAX_HEADER_BYTES:
            raise PluginResourceLimitError("HTTP 请求头超过大小上限。")
        result[name] = value
    return result


def _path_and_query(url: str) -> str:
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    path = parsed.path or "/"
    return path + (f"?{parsed.query}" if parsed.query else "")


def _is_explicit_port(scheme: str, port: int) -> bool:
    return not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443))
