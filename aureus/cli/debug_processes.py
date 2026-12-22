"""Discover the selected Windows instance and verify process identities before control."""

import json
import subprocess
import sys
from pathlib import Path

import httpx

from aureus.web.runner import running_web_instance

from . import debug_chain
from .debug_chain import InstanceChain

_PROCESS_QUERY_TIMEOUT_SECONDS = 5.0
_TASKKILL_TIMEOUT_SECONDS = 10.0
_LOCK_PID_FILE = "aureus.lock.pid"


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _base_pythonw_path(root: Path) -> Path | None:
    """Resolve pythonw only from the base installation of this project's venv."""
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
    """Return None when a read-only query cannot verify the requested records."""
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
    """Read the PIDs listening on the loopback address at the published port."""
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
    """Read the process, its parent and its grandparent."""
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


def _lock_listener_pid(home: Path) -> int | None:
    """Read the lock holder PID if the marker exists and contains a positive integer."""
    try:
        pid = int((home / _LOCK_PID_FILE).read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return pid if pid > 0 else None


def _lock_matches(home: Path, pid: int, *, allow_missing: bool = True) -> bool:
    """Allow a missing marker only for legacy launchers and reject conflicting owners."""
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
    """Select the validator from the command line of the lock holder."""
    if not records or not isinstance(records[0], dict):
        return None
    first = records[0]
    arguments = first.get("CommandLine")
    if not isinstance(arguments, str):
        return None
    if debug_chain.WORKER_COMMAND.search(arguments):
        worker_pid = first.get("ProcessId")
        if not isinstance(worker_pid, int) or isinstance(worker_pid, bool):
            return None
        if not _lock_matches(home, worker_pid, allow_missing=False):
            return None
        worker_link = debug_chain.worker_host_link(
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
        return debug_chain.validate_host_worker_chain(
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
    if debug_chain.LEGACY_LAUNCHER_COMMAND.search(arguments):
        listener_pid = first.get("ProcessId")
        if not isinstance(listener_pid, int) or isinstance(listener_pid, bool):
            return None
        if expected_listener_pid is not None and listener_pid != expected_listener_pid:
            return None
        if not _lock_matches(home, listener_pid):
            return None
        return debug_chain.validate_chain(
            records,
            listener_pid=listener_pid,
            base_pythonw=base_pythonw,
            project_root=project_root,
            expected_owner=expected_owner,
            home=home,
            web_url=web_url,
        )
    return None


def find_instance_chain(home: Path) -> InstanceChain | None:
    """Check the published listener or follow the lock holder when no URL is published."""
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


def terminal_instance(home: Path) -> bool:
    """Identify a terminal lock holder that must be controlled from its own terminal."""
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
        and debug_chain.LEGACY_LAUNCHER_COMMAND.search(line) is None
        and debug_chain.HOST_COMMAND.search(line) is None
        and debug_chain.WORKER_COMMAND.search(line) is None
    )


def _process_started_times(pids: tuple[int, ...]) -> dict[int, str] | None:
    """Query creation times together, omitting missing PIDs and returning None on failure."""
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


def processes_gone(chain: InstanceChain, *, include_launcher: bool) -> bool:
    """Check that all original processes have exited, allowing subsequent PID reuse."""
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
    """Read the top-level executable path and creation time before forced termination."""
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


def launcher_is_current(chain: InstanceChain) -> bool:
    """Require the original creation time and the executable in the verified project root."""
    identity = _launcher_identity(chain)
    if identity is None:
        return False
    executable, started = identity
    return started == chain.started[0] and debug_chain.same_path(
        executable, chain.project_root / "Aureus.exe"
    )


def taskkill_launcher(chain: InstanceChain) -> bool:
    """Terminate only the verified top-level launcher tree under its Job Object (D186)."""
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


def start_launcher(chain: InstanceChain) -> bool:
    """Start the root launcher after the previous tree has exited."""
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
