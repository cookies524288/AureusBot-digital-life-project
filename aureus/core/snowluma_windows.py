"""Check local SnowLuma process ownership before a launch, link or handshake."""

import ctypes
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path

from .snowluma_config import SnowLumaError

_TCP_TABLE_OWNER_PID_LISTENER = 3
_ERROR_INSUFFICIENT_BUFFER = 122
_TCP_ROW = struct.Struct("<6I")


def listener_pid(port: int) -> int | None:
    """Read IPv4 listener ownership without opening a connection to an unknown peer."""
    if sys.platform != "win32":
        raise SnowLumaError("本机托管需要 Windows x64。")
    table = ctypes.windll.iphlpapi.GetExtendedTcpTable
    size = ctypes.c_ulong()
    args = (ctypes.byref(size), False, socket.AF_INET, _TCP_TABLE_OWNER_PID_LISTENER, 0)
    if table(None, *args) != _ERROR_INSUFFICIENT_BUFFER:
        raise SnowLumaError("无法检查 Windows 监听端口。")
    buffer = ctypes.create_string_buffer(size.value)
    if table(buffer, *args):
        raise SnowLumaError("无法检查 Windows 监听端口。")
    (count,) = struct.unpack_from("<I", buffer)
    for index in range(count):
        _, address, local_port, _, _, pid = _TCP_ROW.unpack_from(buffer, 4 + index * _TCP_ROW.size)
        if address in (0, 0x0100007F) and socket.ntohs(local_port & 0xFFFF) == port:
            return pid
    return None


def check_stopped(root: Path, port: int) -> None:
    """Refuse to edit even while another copy is starting up without a listener."""
    if listener_pid(port) is not None:
        raise SnowLumaError("控制台端口已被占用，请先退出外部 SnowLuma 或检查端口。")
    shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "$ErrorActionPreference = 'Stop'; Get-Process | "
        "Where-Object { $_.ProcessName -eq 'node' } | ForEach-Object { $_.Path }"
    )
    try:
        result = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", command],
            check=True,
            capture_output=True,
            timeout=5,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise SnowLumaError("无法检查 SnowLuma 是否已在运行。") from None
    if any(Path(line) == root / "node.exe" for line in result.stdout.splitlines()):
        raise SnowLumaError("请先退出外部 SnowLuma，再由 Aureus 开启。")
