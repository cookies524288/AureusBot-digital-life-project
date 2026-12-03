"""本地调试入口：默认打开网页；重启和关闭只经核对过的 Windows 进程链与 C# 启动器管道。"""

import argparse
import contextlib
import ctypes
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal

import httpx

from aureus.common.paths import HomePathError
from aureus.web.runner import running_web_instance, running_web_url

from .windows_launcher import _launcher_home

# C# 看门狗的宽限是 180 秒，调试端多等 10 秒再判定超时（D186）。
_NORMAL_WAIT_SECONDS = 190.0
# --force 只缩短正常等待窗口，不跳过两次确认。
_FORCE_WAIT_SECONDS = 5.0
# 完整链已存在但管道还没出现时，先等这么久再判定为旧版启动器（D186 第 9 条）。
_PIPE_WAIT_SECONDS = 5.0
_PIPE_POLL_SECONDS = 0.5
_PIPE_RETRY_SECONDS = 0.2
_WAIT_POLL_SECONDS = 1.0
_PIPE_RESPONSE_LIMIT_BYTES = 4096
_HEALTH_TIMEOUT_SECONDS = 3.0
_PROCESS_QUERY_TIMEOUT_SECONDS = 5.0
_TASKKILL_TIMEOUT_SECONDS = 10.0
# taskkill /F 之后整棵树通常几秒内退出；这是确认窗口，不是启动窗口。
_FORCE_EXIT_WAIT_SECONDS = 30.0
_ERROR_PIPE_BUSY = 231
_PIPE_PREFIX = "\\\\.\\pipe\\"
_LOCK_PID_FILE = "aureus.lock.pid"
_LEGACY_LAUNCHER_COMMAND = re.compile(r"(?<!\S)-m\s+aureus\.cli\.windows_launcher(?=\s|$)")
_HOST_COMMAND = re.compile(r"(?<!\S)-m\s+aureus\.cli\.host(?=\s|$)")
_WORKER_COMMAND = re.compile(r"(?<!\S)-m\s+aureus\.cli\.worker(?=\s|$)")
_TRAY_ARGUMENT = re.compile(r"(?<!\S)--tray(?=\s|$)")
_OWNER_PID_ARGUMENT = re.compile(r"(?<!\S)--owner-pid\s+(\d+)(?=\s|$)")


class ControlError(Exception):
    """本地控制通道不可用、拒绝请求或响应不符；消息是固定文案。"""


@dataclass(frozen=True)
class ProcessRef:
    """核对通过的一个进程：PID 加创建时刻，避免 PID 复用误判。"""

    pid: int
    started: str


@dataclass(frozen=True)
class InstanceChain:
    """核对通过的 Windows 进程链。

    ``started`` 对旧链依次是启动器、venv 中转层、实际 Python；对新链依次是启动器、
    host、worker。``worker_pid`` 只在 host/worker 链里有值。
    """

    launcher_pid: int
    listener_pid: int
    worker_pid: int | None
    started: tuple[str, str, str]
    home: Path
    project_root: Path
    web_url: str | None
    kind: Literal["legacy", "host-worker"] = "legacy"
    middle_pid: int | None = None
    host_shim: ProcessRef | None = None
    worker_shim: ProcessRef | None = None


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _root_hash(project_root: Path) -> str:
    """与 C# 启动器相同的规范化：小写、反斜杠、无结尾分隔符，再取 SHA-256 前 16 位。"""
    canonical = os.path.normcase(str(project_root.resolve())).rstrip("\\/")
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _pipe_name(project_root: Path) -> str:
    """命名管道全名；C# 和 Python 必须由同一个项目根目录算出同一个名字。"""
    return _PIPE_PREFIX + "AureusControl-" + _root_hash(project_root)


def _base_pythonw_path(root: Path) -> Path | None:
    """仅使用当前项目虚拟环境的基础解释器定位对应的窗口程序。"""
    try:
        if Path(sys.prefix).resolve(strict=True) != (root / ".venv").resolve(strict=True):
            return None
        base_path = getattr(sys, "_base_executable", None)
        if not isinstance(base_path, str) or not base_path:
            return None
        base_executable = Path(base_path).resolve(strict=True)
        if (
            Path(sys.base_prefix).resolve(strict=True) == Path(sys.prefix).resolve(strict=True)
            or base_executable.name.lower() != "python.exe"
        ):
            return None
        base_pythonw = base_executable.with_name("pythonw.exe")
        return base_pythonw.resolve(strict=True) if base_pythonw.is_file() else None
    except (AttributeError, OSError, ValueError):
        return None


def _run_powershell(command: str) -> str | None:
    """只执行只读查询；失败返回 None，由调用方按“无法核对”处理。"""
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=_PROCESS_QUERY_TIMEOUT_SECONDS,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout


def _listening_pids(port: int) -> list[int] | None:
    """读取本机回环地址上监听该端口的全部进程号。"""
    command = (
        "@(Get-NetTCPConnection -LocalPort "
        + str(port)
        + " -State Listen -ErrorAction Stop | "
        + "Where-Object { $_.LocalAddress -eq '127.0.0.1' } | "
        + "Select-Object -ExpandProperty OwningProcess) | ConvertTo-Json -Compress"
    )
    stdout = _run_powershell(command)
    if stdout is None:
        return None
    try:
        pids = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(pids, int):
        pids = [pids]
    if not isinstance(pids, list) or not all(type(pid) is int for pid in pids):
        return None
    return pids


def _process_chain_records(listener_pid: int) -> list[dict[str, object]] | None:
    """读取指定进程、它的父进程和祖父进程三条记录。"""
    command = (
        "$p = Get-CimInstance Win32_Process -Filter 'ProcessId = "
        + str(listener_pid)
        + "' -ErrorAction SilentlyContinue; "
        + "if ($null -eq $p) { '[]' } else { "
        + "$m = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $p.ParentProcessId) "
        + "-ErrorAction SilentlyContinue; "
        + "$l = if ($null -eq $m) { $null } else { Get-CimInstance Win32_Process "
        + "-Filter ('ProcessId = ' + $m.ParentProcessId) -ErrorAction SilentlyContinue }; "
        + "@($p, $m, $l) | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine, "
        + "@{Name='Started'; Expression={$_.CreationDate.ToUniversalTime().ToString('o')}} "
        + "| ConvertTo-Json -Compress }"
    )
    stdout = _run_powershell(command)
    if stdout is None:
        return None
    try:
        records = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        return None
    return records


def _same_path(value: object, expected: Path) -> bool:
    return isinstance(value, str) and os.path.normcase(os.path.normpath(value)) == os.path.normcase(
        os.path.normpath(str(expected))
    )


def _same_base_interpreter(value: object, expected: Path) -> bool:
    """Windows 进程查询可能返回安装目录别名，但必须核实为同一文件。"""
    if not isinstance(value, str):
        return False
    executable = Path(value)
    try:
        return executable.is_absolute() and executable.is_file() and executable.samefile(expected)
    except (OSError, ValueError):
        return False


def _same_project_interpreter(value: object, project_root: Path, base_pythonw: Path) -> bool:
    """host/worker 必须来自本项目的 venv，或该 venv 背后的同一个基础解释器。"""
    return _same_path(
        value, project_root / ".venv" / "Scripts" / "pythonw.exe"
    ) or _same_base_interpreter(value, base_pythonw)


def _same_venv_interpreter(value: object, project_root: Path) -> bool:
    """Venv 重定向层必须是本项目 .venv 的 python.exe/pythonw.exe。"""
    scripts = project_root / ".venv" / "Scripts"
    return _same_path(value, scripts / "python.exe") or _same_path(value, scripts / "pythonw.exe")


def _record_pid(record: dict[str, object]) -> int | None:
    pid = record.get("ProcessId")
    return pid if isinstance(pid, int) and not isinstance(pid, bool) else None


def _record_started(record: dict[str, object]) -> str | None:
    started = record.get("Started")
    return started if isinstance(started, str) else None


def _record_has_module(record: dict[str, object], pattern: re.Pattern[str]) -> bool:
    arguments = record.get("CommandLine")
    return isinstance(arguments, str) and pattern.search(arguments) is not None


def _worker_host_link(
    records: list[dict[str, object]] | None,
    *,
    base_pythonw: Path,
    project_root: Path,
) -> tuple[int, ProcessRef | None] | None:
    """从 worker 的三条记录找出 host，并识别 worker 前的 venv 重定向层。"""
    if (
        records is None
        or len(records) != 3
        or not all(isinstance(record, dict) for record in records)
    ):
        return None
    worker, parent, grandparent = records
    worker_pid = _record_pid(worker)
    parent_pid = _record_pid(parent)
    grandparent_pid = _record_pid(grandparent)
    if worker_pid is None or parent_pid is None or grandparent_pid is None:
        return None
    if not _record_has_module(worker, _WORKER_COMMAND):
        return None
    if not _same_project_interpreter(worker.get("ExecutablePath"), project_root, base_pythonw):
        return None
    if _record_has_module(parent, _HOST_COMMAND):
        if worker.get("ParentProcessId") != parent_pid:
            return None
        if not _same_project_interpreter(parent.get("ExecutablePath"), project_root, base_pythonw):
            return None
        return parent_pid, None
    if (
        _record_has_module(parent, _WORKER_COMMAND)
        and _same_venv_interpreter(parent.get("ExecutablePath"), project_root)
        and _record_has_module(grandparent, _HOST_COMMAND)
        and _same_project_interpreter(grandparent.get("ExecutablePath"), project_root, base_pythonw)
    ):
        if parent.get("ParentProcessId") != grandparent_pid:
            return None
        if worker.get("ParentProcessId") != parent_pid:
            return None
        started = _record_started(parent)
        if started is None:
            return None
        return grandparent_pid, ProcessRef(parent_pid, started)
    return None


def _host_launcher_link(
    records: list[dict[str, object]] | None,
    *,
    base_pythonw: Path,
    project_root: Path,
) -> tuple[int, ProcessRef | None] | None:
    """从 host 的三条记录找出启动器，并识别 host 前的 venv 重定向层。"""
    if (
        records is None
        or len(records) != 3
        or not all(isinstance(record, dict) for record in records)
    ):
        return None
    host, parent, grandparent = records
    host_pid = _record_pid(host)
    parent_pid = _record_pid(parent)
    grandparent_pid = _record_pid(grandparent)
    if host_pid is None or parent_pid is None or grandparent_pid is None:
        return None
    if not _record_has_module(host, _HOST_COMMAND):
        return None
    if not _same_project_interpreter(host.get("ExecutablePath"), project_root, base_pythonw):
        return None
    launcher = project_root / "Aureus.exe"
    if _same_path(parent.get("ExecutablePath"), launcher):
        if host.get("ParentProcessId") != parent_pid:
            return None
        return parent_pid, None
    if (
        _record_has_module(parent, _HOST_COMMAND)
        and _same_venv_interpreter(parent.get("ExecutablePath"), project_root)
        and _same_path(grandparent.get("ExecutablePath"), launcher)
    ):
        if parent.get("ParentProcessId") != grandparent_pid:
            return None
        if host.get("ParentProcessId") != parent_pid:
            return None
        started = _record_started(parent)
        if started is None:
            return None
        return grandparent_pid, ProcessRef(parent_pid, started)
    return None


def _validate_chain(
    records: list[dict[str, object]] | None,
    *,
    listener_pid: int,
    base_pythonw: Path,
    project_root: Path,
    expected_owner: int | None,
    home: Path,
    web_url: str | None,
) -> InstanceChain | None:
    """只接受启动器 → 项目 .venv 中转层 → 基础 pythonw 的直属链；任何一项不符都返回 None。"""
    if (
        records is None
        or len(records) != 3
        or not all(isinstance(record, dict) for record in records)
    ):
        return None
    listener, middle, launcher = records
    launcher_pid = launcher.get("ProcessId")
    middle_pid = middle.get("ProcessId")
    if not isinstance(launcher_pid, int) or isinstance(launcher_pid, bool):
        return None
    if not isinstance(middle_pid, int) or isinstance(middle_pid, bool):
        return None
    if listener.get("ProcessId") != listener_pid:
        return None
    if middle.get("ParentProcessId") != launcher_pid:
        return None
    if listener.get("ParentProcessId") != middle_pid:
        return None
    if expected_owner is not None and launcher_pid != expected_owner:
        return None
    if not _same_path(launcher.get("ExecutablePath"), project_root / "Aureus.exe"):
        return None
    if not _same_path(
        middle.get("ExecutablePath"), project_root / ".venv" / "Scripts" / "pythonw.exe"
    ):
        return None
    if not _same_base_interpreter(listener.get("ExecutablePath"), base_pythonw):
        return None
    launcher_started = launcher.get("Started")
    middle_started = middle.get("Started")
    listener_started = listener.get("Started")
    if (
        not isinstance(launcher_started, str)
        or not isinstance(middle_started, str)
        or not isinstance(listener_started, str)
        or not (launcher_started < middle_started < listener_started)
    ):
        return None
    for process in (middle, listener):
        arguments = process.get("CommandLine")
        if (
            not isinstance(arguments, str)
            or _LEGACY_LAUNCHER_COMMAND.search(arguments) is None
            or _TRAY_ARGUMENT.search(arguments) is None
        ):
            return None
        owner_argument = _OWNER_PID_ARGUMENT.search(arguments)
        if owner_argument is None or int(owner_argument.group(1)) != launcher_pid:
            return None
    return InstanceChain(
        launcher_pid=launcher_pid,
        middle_pid=middle_pid,
        listener_pid=listener_pid,
        worker_pid=None,
        started=(launcher_started, middle_started, listener_started),
        home=home,
        project_root=project_root,
        web_url=web_url,
        kind="legacy",
    )


def _validate_host_worker_chain(
    worker_records: list[dict[str, object]] | None,
    listener_records: list[dict[str, object]] | None,
    *,
    listener_pid: int,
    worker_pid: int,
    base_pythonw: Path,
    project_root: Path,
    expected_owner: int | None,
    home: Path,
    web_url: str | None,
) -> InstanceChain | None:
    """只接受启动器 → host → worker 的链，允许两侧各有一层 venv 重定向。"""
    if (
        worker_records is None
        or listener_records is None
        or len(worker_records) != 3
        or len(listener_records) != 3
        or not all(isinstance(record, dict) for record in (*worker_records, *listener_records))
    ):
        return None
    worker = worker_records[0]
    host = listener_records[0]
    if worker.get("ProcessId") != worker_pid or host.get("ProcessId") != listener_pid:
        return None
    worker_link = _worker_host_link(
        worker_records,
        base_pythonw=base_pythonw,
        project_root=project_root,
    )
    if worker_link is None or worker_link[0] != listener_pid:
        return None
    host_link = _host_launcher_link(
        listener_records,
        base_pythonw=base_pythonw,
        project_root=project_root,
    )
    if host_link is None:
        return None
    launcher_pid, host_shim = host_link
    _host_pid, worker_shim = worker_link
    if expected_owner is not None and launcher_pid != expected_owner:
        return None
    launcher_record = listener_records[2] if host_shim is not None else listener_records[1]
    launcher_started = _record_started(launcher_record)
    host_started = _record_started(host)
    worker_started = _record_started(worker)
    if (
        launcher_started is None
        or host_started is None
        or worker_started is None
        or launcher_started >= host_started
        or host_started >= worker_started
    ):
        return None
    if host_shim is not None and not (launcher_started < host_shim.started < host_started):
        return None
    if worker_shim is not None and not (host_started < worker_shim.started < worker_started):
        return None
    for process in (host, *([listener_records[1]] if host_shim is not None else [])):
        arguments = process.get("CommandLine")
        if (
            not isinstance(arguments, str)
            or _HOST_COMMAND.search(arguments) is None
            or _TRAY_ARGUMENT.search(arguments) is None
        ):
            return None
        owner_argument = _OWNER_PID_ARGUMENT.search(arguments)
        if owner_argument is None or int(owner_argument.group(1)) != launcher_pid:
            return None
    for process in (worker, *([worker_records[1]] if worker_shim is not None else [])):
        arguments = process.get("CommandLine")
        if not isinstance(arguments, str) or _WORKER_COMMAND.search(arguments) is None:
            return None
    return InstanceChain(
        launcher_pid=launcher_pid,
        listener_pid=listener_pid,
        worker_pid=worker_pid,
        started=(launcher_started, host_started, worker_started),
        home=home,
        project_root=project_root,
        web_url=web_url,
        kind="host-worker",
        host_shim=host_shim,
        worker_shim=worker_shim,
    )


def _lock_listener_pid(home: Path) -> int | None:
    """读取单实例锁旁的持有者 PID；读不到或内容不合法时返回 None。"""
    try:
        pid = int((home / _LOCK_PID_FILE).read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return pid if pid > 0 else None


def _lock_matches(home: Path, pid: int, *, allow_missing: bool = True) -> bool:
    """锁标记必须属于指定进程；旧链允许标记暂时不存在，新链要求明确归属。"""
    try:
        text = (home / _LOCK_PID_FILE).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return allow_missing
    except (OSError, UnicodeDecodeError):
        return False
    try:
        return int(text) == pid
    except ValueError:
        return False


def _chain_from_records(
    records: list[dict[str, object]] | None,
    *,
    expected_listener_pid: int | None,
    base_pythonw: Path,
    project_root: Path,
    expected_owner: int | None,
    home: Path,
    web_url: str | None,
) -> InstanceChain | None:
    """按锁持有者的命令行区分旧链和 host/worker 链，再交给对应的严格核验。"""
    if not records or not isinstance(records[0], dict):
        return None
    first = records[0]
    arguments = first.get("CommandLine")
    if not isinstance(arguments, str):
        return None
    if _WORKER_COMMAND.search(arguments):
        worker_pid = first.get("ProcessId")
        if not isinstance(worker_pid, int) or isinstance(worker_pid, bool):
            return None
        if not _lock_matches(home, worker_pid, allow_missing=False):
            return None
        worker_link = _worker_host_link(
            records,
            base_pythonw=base_pythonw,
            project_root=project_root,
        )
        if worker_link is None:
            return None
        host_pid, _worker_shim = worker_link
        if expected_listener_pid is not None and host_pid != expected_listener_pid:
            return None
        listener_records = _process_chain_records(host_pid)
        return _validate_host_worker_chain(
            records,
            listener_records,
            listener_pid=host_pid,
            worker_pid=worker_pid,
            base_pythonw=base_pythonw,
            project_root=project_root,
            expected_owner=expected_owner,
            home=home,
            web_url=web_url,
        )
    if _LEGACY_LAUNCHER_COMMAND.search(arguments):
        listener_pid = first.get("ProcessId")
        if not isinstance(listener_pid, int) or isinstance(listener_pid, bool):
            return None
        if expected_listener_pid is not None and listener_pid != expected_listener_pid:
            return None
        if not _lock_matches(home, listener_pid):
            return None
        return _validate_chain(
            records,
            listener_pid=listener_pid,
            base_pythonw=base_pythonw,
            project_root=project_root,
            expected_owner=expected_owner,
            home=home,
            web_url=web_url,
        )
    return None


def _find_instance_chain(home: Path) -> InstanceChain | None:
    """找到并核对旧三层链或新 host/worker 链；网页无发布时从锁 PID 向上核对。"""
    if sys.platform != "win32":
        return None
    project_root = _project_root()
    base_pythonw = _base_pythonw_path(project_root)
    if base_pythonw is None:
        return None
    instance = running_web_instance(home)
    if instance is not None:
        url, owner = instance
        parts = httpx.URL(url)
        port = parts.port
        if (
            parts.scheme != "http"
            or parts.host != "127.0.0.1"
            or not isinstance(port, int)
            or parts.path not in ("", "/")
            or parts.query
        ):
            return None
        listener_pids = _listening_pids(port)
        if listener_pids is None:
            return None
        unique_pids = set(listener_pids)
        if len(unique_pids) != 1:
            return None
        listener_pid = next(iter(unique_pids))
        lock_pid = _lock_listener_pid(home)
        records = _process_chain_records(lock_pid if lock_pid is not None else listener_pid)
        return _chain_from_records(
            records,
            expected_listener_pid=listener_pid,
            base_pythonw=base_pythonw,
            project_root=project_root,
            expected_owner=owner,
            home=home,
            web_url=url,
        )
    lock_pid = _lock_listener_pid(home)
    if lock_pid is None:
        return None
    records = _process_chain_records(lock_pid)
    return _chain_from_records(
        records,
        expected_listener_pid=None,
        base_pythonw=base_pythonw,
        project_root=project_root,
        expected_owner=None,
        home=home,
        web_url=None,
    )


def _terminal_instance(home: Path) -> bool:
    """锁被普通终端实例持有时，提示用终端的 /restart、/quit。"""
    if sys.platform != "win32":
        return False
    pid = _lock_listener_pid(home)
    if pid is None:
        return False
    command = (
        "$p = Get-CimInstance Win32_Process -Filter 'ProcessId = "
        + str(pid)
        + "' -ErrorAction SilentlyContinue; if ($null -eq $p) { '[]' } else { "
        + "ConvertTo-Json -InputObject @($p | Select-Object CommandLine) -Compress }"
    )
    stdout = _run_powershell(command)
    if stdout is None:
        return False
    try:
        records = json.loads(stdout)
    except ValueError:
        return False
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return False
    line = records[0].get("CommandLine")
    return (
        isinstance(line, str)
        and "--tray" not in line
        and _LEGACY_LAUNCHER_COMMAND.search(line) is None
        and _HOST_COMMAND.search(line) is None
        and _WORKER_COMMAND.search(line) is None
    )


def _pipe_exists(pipe_name: str) -> bool:
    """管道存在且至少有一个空闲实例时返回 True；ERROR_PIPE_BUSY 也算存在。"""
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if kernel32.WaitNamedPipeW(ctypes.c_wchar_p(pipe_name), 0):
            return True
        return ctypes.get_last_error() == _ERROR_PIPE_BUSY
    except OSError:
        return False


def _wait_for_pipe(chain: InstanceChain) -> bool:
    """完整链已存在但管道还没出现时先等一会，避免启动中误报旧版。"""
    pipe_name = _pipe_name(chain.project_root)
    deadline = time.monotonic() + _PIPE_WAIT_SECONDS
    while True:
        if _pipe_exists(pipe_name):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_PIPE_POLL_SECONDS)


def _connect_pipe(pipe_name: str, timeout: float) -> IO[bytes]:
    """连接 C# 命名管道；服务器实例短时忙时重试到超时。"""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return io.FileIO(pipe_name, "r+b")
        except OSError as error:
            if time.monotonic() >= deadline:
                raise ControlError("无法连接本地控制通道。") from error
            time.sleep(_PIPE_RETRY_SECONDS)


def _read_line(handle: IO[bytes]) -> bytes:
    """逐字节读取一行响应，避免在管道上做不可靠的缓冲读取。"""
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
    """写一次请求并读一行响应；读取放在线程里，保证命令行不会被无响应管道卡死。"""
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


def _send_control(chain: InstanceChain, command: str) -> None:
    """发送一次 restart/shutdown；只接受 accepted 响应，不重复发送。"""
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


def _process_started_times(pids: tuple[int, ...]) -> dict[int, str] | None:
    """一次查询多个 PID 的创建时刻；PID 不存在就缺席，查询失败返回 None。"""
    if not pids:
        return {}
    condition = " OR ".join("ProcessId = " + str(pid) for pid in pids)
    command = (
        "ConvertTo-Json -InputObject @(Get-CimInstance Win32_Process -Filter '"
        + condition
        + "' -ErrorAction SilentlyContinue | Select-Object ProcessId, "
        + "@{Name='Started'; Expression={$_.CreationDate.ToUniversalTime().ToString('o')}}) "
        + "-Compress"
    )
    stdout = _run_powershell(command)
    if stdout is None:
        return None
    if not stdout.strip():
        return {}
    try:
        records = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        return None
    result: dict[int, str] = {}
    for record in records:
        if not isinstance(record, dict):
            return None
        pid = record.get("ProcessId")
        started = record.get("Started")
        if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(started, str):
            return None
        result[pid] = started
    return result


def _processes_gone(chain: InstanceChain, *, include_launcher: bool) -> bool:
    """按 PID 加创建时刻确认进程已退出；PID 被复用不算同一个进程。"""
    if chain.kind == "host-worker":
        assert chain.worker_pid is not None
        expected = [
            (chain.listener_pid, chain.started[1]),
            (chain.worker_pid, chain.started[2]),
        ]
        if chain.host_shim is not None:
            expected.append((chain.host_shim.pid, chain.host_shim.started))
        if chain.worker_shim is not None:
            expected.append((chain.worker_shim.pid, chain.worker_shim.started))
    else:
        assert chain.middle_pid is not None
        expected = [
            (chain.middle_pid, chain.started[1]),
            (chain.listener_pid, chain.started[2]),
        ]
    if include_launcher:
        expected.append((chain.launcher_pid, chain.started[0]))
    times = _process_started_times(tuple(pid for pid, _ in expected))
    if times is None:
        return False
    return all(times.get(pid) != started for pid, started in expected)


def _launcher_identity(chain: InstanceChain) -> tuple[str, str] | None:
    """读取顶层启动器的可执行文件路径和创建时刻，用来确认强制分支的目标没有变化。"""
    command = (
        "$p = Get-CimInstance Win32_Process -Filter 'ProcessId = "
        + str(chain.launcher_pid)
        + "' -ErrorAction SilentlyContinue; if ($null -eq $p) { '[]' } else { "
        + "ConvertTo-Json -InputObject @($p | Select-Object ExecutablePath, "
        + "@{Name='Started'; Expression={$_.CreationDate.ToUniversalTime().ToString('o')}}) "
        + "-Compress }"
    )
    stdout = _run_powershell(command)
    if stdout is None:
        return None
    try:
        records = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list) or len(records) != 1:
        return None
    record = records[0]
    if not isinstance(record, dict):
        return None
    executable = record.get("ExecutablePath")
    started = record.get("Started")
    if not isinstance(executable, str) or not isinstance(started, str):
        return None
    return executable, started


def _launcher_is_current(chain: InstanceChain) -> bool:
    identity = _launcher_identity(chain)
    if identity is None:
        return False
    executable, started = identity
    return started == chain.started[0] and _same_path(executable, chain.project_root / "Aureus.exe")


def _healthy(url: str) -> bool:
    try:
        return httpx.get(url, trust_env=False, timeout=_HEALTH_TIMEOUT_SECONDS).status_code == 200
    except (httpx.HTTPError, httpx.InvalidURL):
        return False


def _wait_for_restart(
    home: Path, chain: InstanceChain, wait_seconds: float
) -> InstanceChain | None:
    """正常重启保留同一个 C# 和 Job，等旧运行时退出、新运行时接管（D204 第 2 条）。"""
    deadline = time.monotonic() + wait_seconds
    while True:
        if _processes_gone(chain, include_launcher=False):
            current = _find_instance_chain(home)
            newer_runtime = current is not None and current.started[2] > chain.started[2]
            if current is not None and current.kind == "host-worker":
                newer_runtime = newer_runtime and current.started[1] > chain.started[1]
            if (
                current is not None
                and current.kind == chain.kind
                and current.launcher_pid == chain.launcher_pid
                and current.started[0] == chain.started[0]
                and newer_runtime
                and current.web_url is not None
                and _healthy(current.web_url)
            ):
                return current
        if time.monotonic() >= deadline:
            return None
        time.sleep(_WAIT_POLL_SECONDS)


def _wait_for_tree_exit(chain: InstanceChain, wait_seconds: float) -> bool:
    """等启动器及其 host/worker 或旧三层进程全部退出。"""
    deadline = time.monotonic() + wait_seconds
    while True:
        if _processes_gone(chain, include_launcher=True):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_WAIT_POLL_SECONDS)


def _wait_for_new_launcher(
    home: Path, previous: InstanceChain, wait_seconds: float
) -> InstanceChain | None:
    """强制重启后等待全新的启动器链、网页和单实例锁，不能只报旧链结束。"""
    deadline = time.monotonic() + wait_seconds
    while True:
        current = _find_instance_chain(home)
        if (
            current is not None
            and (
                current.launcher_pid != previous.launcher_pid
                or current.started[0] != previous.started[0]
            )
            and current.started[0] > previous.started[0]
            and current.web_url is not None
            and _healthy(current.web_url)
        ):
            return current
        if time.monotonic() >= deadline:
            return None
        time.sleep(_WAIT_POLL_SECONDS)


def _verify_before_force(home: Path, chain: InstanceChain) -> bool:
    """强制前再次核对顶层目标；完整链变了但顶层启动器仍是同一个时允许继续。"""
    current = _find_instance_chain(home)
    if current is not None and (
        current.launcher_pid != chain.launcher_pid or current.started[0] != chain.started[0]
    ):
        return False
    return _launcher_is_current(chain)


def _taskkill_launcher(chain: InstanceChain) -> bool:
    """只结束核对通过的顶层 Aureus.exe 树，让 Job Object 一并清理 Python（D186 第 4 条）。"""
    try:
        completed = subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(chain.launcher_pid)],
            capture_output=True,
            timeout=_TASKKILL_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _start_launcher(chain: InstanceChain) -> bool:
    """强制重启结束后用 Start-Process 重新打开根目录 Aureus.exe。"""
    executable = str(chain.project_root / "Aureus.exe").replace("'", "''")
    command = "Start-Process -FilePath '" + executable + "'"
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            timeout=_PROCESS_QUERY_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _interactive_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _confirm(prompt: str, word: str) -> bool:
    try:
        return input(prompt).strip() == word
    except (EOFError, KeyboardInterrupt):
        return False


def _report_chain(chain: InstanceChain, home: Path) -> None:
    print(f"启动器 PID：{chain.launcher_pid}")
    if chain.kind == "host-worker":
        print(f"网页 host PID：{chain.listener_pid}")
        print(f"核心 worker PID：{chain.worker_pid}")
    else:
        print(f"实际 Python PID：{chain.listener_pid}")
    print(f"数据根目录：{home}")
    print(f"网页地址：{chain.web_url or '未发布（无头或卡死）'}")


def _report_current(home: Path) -> None:
    current = _find_instance_chain(home)
    if current is None:
        print("当前未发现完整且核对通过的进程链。")
        return
    _report_chain(current, home)


def _prepare_control(home: Path, action: str) -> InstanceChain | None:
    """找到、显示并确认目标；确认后目标变化时不再继续。"""
    if not _interactive_terminal():
        print("需要可交互的终端，已退出；未发送控制命令。")
        return None
    chain = _find_instance_chain(home)
    if chain is None:
        if _terminal_instance(home):
            print("检测到终端实例；请使用 /restart 或 /quit。未结束任何进程。")
        else:
            print("找不到完整且核对通过的 Windows 启动器进程链；未结束任何进程。")
        return None
    if not _wait_for_pipe(chain):
        print(
            "当前启动器可能是旧版 exe，不包含本地控制入口；"
            "请先部署新的 Aureus.exe。未结束任何进程。"
        )
        return None
    _report_chain(chain, home)
    if not _confirm(f"确认{action}该实例？输入 yes 继续：", "yes"):
        print("已取消；未发送控制命令。")
        return None
    if _find_instance_chain(home) != chain:
        print("目标实例在确认后发生变化；未发送控制命令。")
        return None
    return chain


def _restart(home: Path, *, force_wait: float) -> int:
    """先发一次正常重启；正常等待超时后必须输入 FORCE 才结束顶层启动器树。"""
    chain = _prepare_control(home, "重启")
    if chain is None:
        return 1
    try:
        _send_control(chain, "restart")
    except ControlError:
        print("本地控制通道拒绝或无法完成请求；未重复发送。")
        return 1
    print("控制通道已接受一次重启请求；正在等待旧 Python 退出和新实例接管。")
    new_chain = _wait_for_restart(home, chain, force_wait)
    if new_chain is not None:
        print(f"已确认同一启动器下的新 Python 接管，网页地址：{new_chain.web_url}")
        return 0
    print("正常重启等待超时；当前状态如下：")
    _report_current(home)
    if not _confirm("输入 FORCE 结束核对通过的顶层启动器进程树：", "FORCE"):
        print("已取消；未结束任何进程。")
        return 1
    if not _verify_before_force(home, chain):
        print("目标进程已变化或无法核对；未结束任何进程。")
        return 1
    if not _taskkill_launcher(chain):
        print("结束顶层启动器失败；未启动新实例。")
        return 1
    if not _wait_for_tree_exit(chain, _FORCE_EXIT_WAIT_SECONDS):
        print("顶层启动器结束后仍有旧进程未退出；未启动新实例。")
        return 1
    if not _start_launcher(chain):
        print("未能启动根目录 Aureus.exe；请手动打开并核实。")
        return 1
    print("已结束旧启动器并重新启动 Aureus.exe；正在等待新实例、网页和单实例锁。")
    new_chain = _wait_for_new_launcher(home, chain, _NORMAL_WAIT_SECONDS)
    if new_chain is not None:
        print(f"已确认新启动器接管，网页地址：{new_chain.web_url}")
        return 0
    print("重启后未能确认新的完整实例；请查看启动器窗口。")
    return 1


def _shutdown(home: Path, *, force_wait: float) -> int:
    """先发一次正常关闭；正常等待超时后必须输入 FORCE 才结束顶层启动器树，不启动新实例。"""
    chain = _prepare_control(home, "关闭")
    if chain is None:
        return 1
    try:
        _send_control(chain, "shutdown")
    except ControlError:
        print("本地控制通道拒绝或无法完成请求；未重复发送。")
        return 1
    print("控制通道已接受一次关闭请求；正在等待完整进程链退出。")
    if _wait_for_tree_exit(chain, force_wait):
        print("已确认启动器、中转层和实际 Python 全部退出。")
        return 0
    print("正常关闭等待超时；当前状态如下：")
    _report_current(home)
    if not _confirm("输入 FORCE 结束核对通过的顶层启动器进程树：", "FORCE"):
        print("已取消；未结束任何进程。")
        return 1
    if not _verify_before_force(home, chain):
        print("目标进程已变化或无法核对；未结束任何进程。")
        return 1
    if not _taskkill_launcher(chain):
        print("结束顶层启动器失败；未确认完整进程链退出。")
        return 1
    if not _wait_for_tree_exit(chain, _FORCE_EXIT_WAIT_SECONDS):
        print("顶层启动器结束后仍有旧进程未退出；请手动检查。")
        return 1
    print("已确认完整进程链退出；未启动新实例。")
    return 0


def main(argv: list[str] | None = None) -> int:
    """默认打开网页；--restart/--shutdown 经本地控制通道；--force 只缩短正常等待。"""
    parser = argparse.ArgumentParser(
        description="打开网页，或通过本地控制通道重启/关闭 Windows 实例"
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--restart", action="store_true", help="经本地控制通道正常重启")
    actions.add_argument("--shutdown", action="store_true", help="经本地控制通道正常关闭")
    parser.add_argument(
        "--force",
        action="store_true",
        help="把正常等待从 190 秒缩短为 5 秒；仍需 yes 和 FORCE 两次确认",
    )
    args = parser.parse_args(argv)
    if args.force and not (args.restart or args.shutdown):
        print("--force 只能与 --restart 或 --shutdown 一起使用。")
        return 1
    try:
        home = _launcher_home()
    except HomePathError as error:
        print(f"找不到本次检出的数据根目录：{error}")
        return 1
    wait_seconds = _FORCE_WAIT_SECONDS if args.force else _NORMAL_WAIT_SECONDS
    if args.restart:
        return _restart(home, force_wait=wait_seconds)
    if args.shutdown:
        return _shutdown(home, force_wait=wait_seconds)
    url = running_web_url(home)
    if url is None:
        print("未发现该数据根目录已发布的网页地址；未启动实例，也未重启。")
        return 1
    if not webbrowser.open(url):
        print("未能打开当前实例网页；未发出重启请求。")
        return 1
    print("已打开当前实例网页。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
