"""Discover SnowLuma 2.1.1 and prepare a missing loopback listener while stopped."""

import json
import os
import re
import secrets
import socket
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import AliasPath, BaseModel, Field, SecretStr, ValidationError

from aureus.common import QQConfig

_ACCOUNT_FILE = re.compile(r"onebot_([1-9][0-9]{0,19})\.json")
_LOOPBACK = ("127.0.0.1", "localhost")
DEFAULT_CONSOLE_PORT = 5099


class SnowLumaError(RuntimeError):
    """A configuration or process error with a safe user-facing message."""


class MissingListenerError(SnowLumaError):
    """The next managed launch can prepare the account's local server."""


class _Release(BaseModel):
    version: Literal["2.1.1"]
    target: Literal["win32-x64"]


class _Console(BaseModel):
    host: str = Field(default="127.0.0.1", alias="webuiHost")
    port: int = Field(default=DEFAULT_CONSOLE_PORT, alias="webuiPort", ge=1, le=65535)
    tls: bool = Field(default=False, validation_alias=AliasPath("webuiTls", "enabled"))


class _Server(BaseModel):
    host: str
    port: int = Field(ge=1, le=65535)
    role: str
    message_format: str = Field(default="array", alias="messageFormat")
    path: str = "/"
    token: SecretStr | None = Field(default=None, alias="accessToken")


@dataclass(frozen=True, slots=True)
class Binding:
    """The in-memory login for one local OneBot server."""

    qq: QQConfig
    port: int
    token: SecretStr | None


def console_port(root: Path) -> int:
    """Accept only the known local runtime layout and a plain loopback console."""
    if not root.is_absolute():
        raise SnowLumaError("AUREUS_SNOWLUMA_DIR 必须指向绝对路径。")
    if not all((root / name).is_file() for name in ("node.exe", "index.mjs", "release.json")):
        raise SnowLumaError("请将 SnowLuma 2.1.1 安装到 Aureus.exe 旁的 SnowLuma 文件夹。")
    try:
        _Release.model_validate_json((root / "release.json").read_bytes(), strict=True)
        runtime = root / "config" / "runtime.json"
        if not runtime.exists():
            return DEFAULT_CONSOLE_PORT
        console = _Console.model_validate_json(runtime.read_bytes(), strict=True)
    except (OSError, ValidationError):
        raise SnowLumaError("请检查 SnowLuma 2.1.1 Windows x64 版本和控制台配置。") from None
    if console.host not in _LOOPBACK or console.tls:
        raise SnowLumaError("SnowLuma 控制台需使用本机回环地址和 HTTP。")
    return console.port


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise SnowLumaError("SnowLuma 配置包含重复字段，请先检查配置。")
    return result


def _add_server(
    path: Path,
    original: bytes,
    profile: dict[str, object],
    servers: list[object],
    check_stopped: Callable[[], None],
) -> _Server:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        entry = {
            "name": "Aureus",
            "accessToken": secrets.token_urlsafe(32),
            "messageFormat": "array",
            "reportSelfMessage": False,
            "host": "127.0.0.1",
            "port": listener.getsockname()[1],
            "path": "/",
            "role": "Universal",
        }
        servers.append(entry)
        payload = json.dumps(profile, ensure_ascii=False, indent=2, allow_nan=False).encode()
        with NamedTemporaryFile(
            dir=path.parent, prefix=path.name + ".", suffix=".bak", delete=False
        ) as backup:
            backup.write(original)
            backup.flush()
            os.fsync(backup.fileno())
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as staged:
            staged.write(payload)
            staged.close()
            check_stopped()
            if Path(backup.name).read_bytes() != original or path.read_bytes() != original:
                raise SnowLumaError("SnowLuma 配置或备份已变化，请确认后再开启。")
            os.replace(staged.name, path)
        return _Server.model_validate(entry, strict=True)


def read_binding(
    root: Path, qq: QQConfig, *, check_stopped: Callable[[], None] | None = None
) -> Binding | None:
    """Only managed startup supplies the stop check permitting an additive edit."""
    accounts = [
        (match[1], path)
        for path in (root / "config").glob("onebot_*.json")
        if (match := _ACCOUNT_FILE.fullmatch(path.name))
    ]
    if not accounts:
        return None
    if len(accounts) != 1:
        raise SnowLumaError("发现多个 QQ 账号，请在 Aureus 手动指定 QQ 连接。")
    account, path = accounts[0]
    try:
        if path.is_symlink() or not path.is_file():
            raise SnowLumaError("SnowLuma 账号配置必须是本机普通文件。")
        original = path.read_bytes()
        profile = json.loads(original, object_pairs_hook=_unique_fields)
        if not isinstance(profile, dict) or not isinstance(profile.get("networks"), dict):
            raise SnowLumaError("SnowLuma 账号网络配置不完整。")
        entries = profile["networks"].setdefault("wsServers", [])
        if not isinstance(entries, list):
            raise SnowLumaError("请检查 SnowLuma 的正向 WebSocket 列表。")
        servers = [_Server.model_validate(item, strict=True) for item in entries]
        local = [
            s
            for s in servers
            if s.role == "Universal" and s.host in _LOOPBACK and s.message_format == "array"
        ]
        if len(local) > 1:
            raise SnowLumaError("发现多个本机正向 WebSocket，请手动指定 QQ 连接。")
        if local:
            server = local[0]
        elif check_stopped is None:
            raise MissingListenerError("登录配置已就绪，请重启 Aureus 以自动配置 QQ 连接。")
        else:
            server = _add_server(path, original, profile, entries, check_stopped)
        route = server.path or "/"
        if not route.startswith("/"):
            raise SnowLumaError("请在 SnowLuma 检查正向 WebSocket 路径。")
        config = QQConfig.model_validate(
            {
                **qq.model_dump(),
                "enabled": True,
                "account_id": account,
                "endpoint": f"ws://127.0.0.1:{server.port}{route}",
            }
        )
    except OSError:
        raise SnowLumaError("未能读取、备份或保存 SnowLuma 配置，请检查目录权限。") from None
    except ValueError:
        raise SnowLumaError("请检查 SnowLuma 的 OneBot 正向 WebSocket 配置。") from None
    return Binding(config, server.port, server.token)
