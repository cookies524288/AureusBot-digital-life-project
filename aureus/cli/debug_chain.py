"""Validate legacy and host/worker launch records for local Windows control."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

LEGACY_LAUNCHER_COMMAND = re.compile(r"(?<!\S)-m\s+aureus\.cli\.windows_launcher(?=\s|$)")
HOST_COMMAND = re.compile(r"(?<!\S)-m\s+aureus\.cli\.host(?=\s|$)")
WORKER_COMMAND = re.compile(r"(?<!\S)-m\s+aureus\.cli\.worker(?=\s|$)")
_TRAY_ARGUMENT = re.compile(r"(?<!\S)--tray(?=\s|$)")
_OWNER_PID_ARGUMENT = re.compile(r"(?<!\S)--owner-pid\s+(\d+)(?=\s|$)")


@dataclass(frozen=True)
class ProcessRef:
    """Pair a verified PID with its creation time to distinguish reused PIDs."""

    pid: int
    started: str


@dataclass(frozen=True)
class InstanceChain:
    """Store creation times for launcher, redirector and listener or launcher, host and worker."""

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


def same_path(value: object, expected: Path) -> bool:
    """Compare normalized Windows path strings without resolving aliases."""
    return isinstance(value, str) and os.path.normcase(os.path.normpath(value)) == os.path.normcase(
        os.path.normpath(str(expected))
    )


def _same_base_interpreter(value: object, expected: Path) -> bool:
    """Accept an installation alias only when it identifies the same executable file."""
    if not isinstance(value, str):
        return False
    executable = Path(value)
    try:
        return executable.is_absolute() and executable.is_file() and executable.samefile(expected)
    except (OSError, ValueError):
        return False


def _same_project_interpreter(value: object, project_root: Path, base_pythonw: Path) -> bool:
    """Require the project venv or its own base interpreter for each host and worker."""
    return same_path(
        value, project_root / ".venv" / "Scripts" / "pythonw.exe"
    ) or _same_base_interpreter(value, base_pythonw)


def _same_venv_interpreter(value: object, project_root: Path) -> bool:
    """Require a python.exe or pythonw.exe redirector inside this project's venv."""
    scripts = project_root / ".venv" / "Scripts"
    return same_path(value, scripts / "python.exe") or same_path(value, scripts / "pythonw.exe")


def _record_pid(record: dict[str, object]) -> int | None:
    pid = record.get("ProcessId")
    return pid if isinstance(pid, int) and not isinstance(pid, bool) else None


def _record_started(record: dict[str, object]) -> str | None:
    started = record.get("Started")
    return started if isinstance(started, str) else None


def _record_has_module(record: dict[str, object], pattern: re.Pattern[str]) -> bool:
    arguments = record.get("CommandLine")
    return isinstance(arguments, str) and pattern.search(arguments) is not None


def worker_host_link(
    records: list[dict[str, object]] | None,
    *,
    base_pythonw: Path,
    project_root: Path,
) -> tuple[int, ProcessRef | None] | None:
    """Identify the host and optional worker redirector in three worker ancestry records."""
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
    if not _record_has_module(worker, WORKER_COMMAND):
        return None
    if not _same_project_interpreter(worker.get("ExecutablePath"), project_root, base_pythonw):
        return None
    if _record_has_module(parent, HOST_COMMAND):
        if worker.get("ParentProcessId") != parent_pid:
            return None
        if not _same_project_interpreter(parent.get("ExecutablePath"), project_root, base_pythonw):
            return None
        return parent_pid, None
    if (
        _record_has_module(parent, WORKER_COMMAND)
        and _same_venv_interpreter(parent.get("ExecutablePath"), project_root)
        and _record_has_module(grandparent, HOST_COMMAND)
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
    """Identify the launcher and optional host redirector in three host ancestry records."""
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
    if not _record_has_module(host, HOST_COMMAND):
        return None
    if not _same_project_interpreter(host.get("ExecutablePath"), project_root, base_pythonw):
        return None
    launcher = project_root / "Aureus.exe"
    if same_path(parent.get("ExecutablePath"), launcher):
        if host.get("ParentProcessId") != parent_pid:
            return None
        return parent_pid, None
    if (
        _record_has_module(parent, HOST_COMMAND)
        and _same_venv_interpreter(parent.get("ExecutablePath"), project_root)
        and same_path(grandparent.get("ExecutablePath"), launcher)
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


def validate_chain(
    records: list[dict[str, object]] | None,
    *,
    listener_pid: int,
    base_pythonw: Path,
    project_root: Path,
    expected_owner: int | None,
    home: Path,
    web_url: str | None,
) -> InstanceChain | None:
    """Require a direct legacy chain from launcher through the venv to base pythonw."""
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
    if not same_path(launcher.get("ExecutablePath"), project_root / "Aureus.exe"):
        return None
    if not same_path(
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
            or LEGACY_LAUNCHER_COMMAND.search(arguments) is None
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


def validate_host_worker_chain(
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
    """Verify launcher, host and worker with at most one redirector on each link."""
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
    worker_link = worker_host_link(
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
            or HOST_COMMAND.search(arguments) is None
            or _TRAY_ARGUMENT.search(arguments) is None
        ):
            return None
        owner_argument = _OWNER_PID_ARGUMENT.search(arguments)
        if owner_argument is None or int(owner_argument.group(1)) != launcher_pid:
            return None
    for process in (worker, *([worker_records[1]] if worker_shim is not None else [])):
        arguments = process.get("CommandLine")
        if not isinstance(arguments, str) or WORKER_COMMAND.search(arguments) is None:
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
