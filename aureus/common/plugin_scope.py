"""D276：插件后端权限 scope 的共享校验。

scope 是宿主认识的能力名，不是给插件自由解释的标签。未知前缀、通配符、
没有域名的 http scope 和私网地址都在这里拒绝；真正的调用仍由宿主按能力
注册表再检查一次，manifest 校验不能代替运行时授权。
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

CapabilityName = Literal["storage", "schedule", "http", "model", "meme-catalog"]
_EXACT_SCOPES: dict[str, CapabilityName] = {
    "storage": "storage",
    "schedule": "schedule",
    "meme-catalog": "meme-catalog",
    "model": "model",
}
_HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_FORBIDDEN_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home", ".lan")
_DEFAULT_PORTS = {"http": 80, "https": 443}


class PluginScopeError(ValueError):
    """插件权限 scope 无效。"""


@dataclass(frozen=True)
class PluginScope:
    """一个已经过宿主解析的权限 scope。"""

    capability: CapabilityName
    raw: str
    host: str | None = None
    port: int | None = None


@dataclass(frozen=True)
class PluginPermissions:
    """一个插件后端声明的权限集合。"""

    scopes: frozenset[PluginScope]

    @classmethod
    def parse(cls, values: list[str]) -> PluginPermissions:
        """解析 manifest 中的字符串权限列表。"""
        if not isinstance(values, list):
            raise PluginScopeError("插件权限必须是字符串列表。")
        return cls(frozenset(parse_scope(value) for value in values))

    def allows(self, capability: CapabilityName) -> bool:
        """是否声明了某类能力。"""
        return any(scope.capability == capability for scope in self.scopes)

    def allows_http(self, host: str, port: int, scheme: str) -> bool:
        """是否允许访问这个 HTTP 目标；host 必须已经规范化。"""
        default_port = _DEFAULT_PORTS.get(scheme)
        for scope in self.scopes:
            if scope.capability != "http" or scope.host != host:
                continue
            if scope.port is None and port == default_port:
                return True
            if scope.port is not None and port == scope.port:
                return True
        return False

    def http_hosts(self) -> frozenset[str]:
        """所有允许的域名，用于诊断和审计。"""
        return frozenset(scope.host for scope in self.scopes if scope.host is not None)


def parse_scope(value: str) -> PluginScope:
    """解析单个 scope；任何含糊、通配或未知写法都拒绝。"""
    if not isinstance(value, str) or not value or value != value.strip():
        raise PluginScopeError("插件权限 scope 不能为空或带首尾空白。")
    if any(character in value for character in "*?[]"):
        raise PluginScopeError("插件权限不允许通配符。")
    exact = _EXACT_SCOPES.get(value)
    if exact is not None:
        return PluginScope(capability=exact, raw=value)
    if not value.startswith("http:"):
        raise PluginScopeError(f"未知的插件权限 scope：{value}")

    authority = value.removeprefix("http:")
    if not authority:
        raise PluginScopeError("http 权限必须写明允许的域名。")
    if any(character in authority for character in "/\\?#@ \t\r\n"):
        raise PluginScopeError("http 权限只能写域名和可选端口。")
    host, separator, port_text = authority.partition(":")
    if not host or (separator and not port_text):
        raise PluginScopeError("http 权限必须写明允许的域名。")
    host = host.lower()
    _validate_domain(host)
    port: int | None = None
    if separator:
        if not port_text.isdecimal():
            raise PluginScopeError("http 权限的端口必须是 1–65535。")
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise PluginScopeError("http 权限的端口必须是 1–65535。")
    return PluginScope(capability="http", raw=value, host=host, port=port)


@dataclass(frozen=True)
class HttpTarget:
    """经过校验、可以交给 HTTP 能力的请求目标。"""

    scheme: str
    host: str
    port: int


def validate_http_url(url: str, permissions: PluginPermissions) -> HttpTarget:
    """校验请求 URL 是否在 http scope 允许的域名和端口内。"""
    if not isinstance(url, str) or not url or len(url) > 2_048:
        raise PluginScopeError("HTTP 地址不能为空，也不能超过 2048 个字符。")
    if any(character in url for character in "\r\n\t\\") or " " in url:
        raise PluginScopeError("HTTP 地址不能包含空白或反斜杠。")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as error:
        raise PluginScopeError("HTTP 地址格式无效。") from error
    scheme = parsed.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise PluginScopeError("HTTP 能力只允许 http 或 https 地址。")
    if parsed.username is not None or parsed.password is not None:
        raise PluginScopeError("HTTP 地址不能包含用户名或密码。")
    if parsed.fragment:
        raise PluginScopeError("HTTP 地址不能包含片段。")
    host = (parsed.hostname or "").lower()
    if not host:
        raise PluginScopeError("HTTP 地址缺少域名。")
    _validate_domain(host)
    effective_port = port if port is not None else _DEFAULT_PORTS[scheme]
    if not permissions.allows_http(host, effective_port, scheme):
        allowed = "、".join(sorted(permissions.http_hosts())) or "无"
        raise PluginScopeError(f"插件未获准访问 {host}（已允许：{allowed}）。")
    return HttpTarget(scheme=scheme, host=host, port=effective_port)


def _validate_domain(host: str) -> None:
    if len(host) > 253 or host.endswith("."):
        raise PluginScopeError("HTTP 域名格式无效。")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise PluginScopeError("HTTP 能力不允许直接使用 IP 地址，请写域名。")
    if host == "localhost" or host.endswith(_FORBIDDEN_HOST_SUFFIXES):
        raise PluginScopeError("HTTP 能力不允许访问本机或局域网域名。")
    labels = host.split(".")
    if len(labels) < 2 or any(_HOST_LABEL.fullmatch(label) is None for label in labels):
        raise PluginScopeError("HTTP 域名格式无效。")
