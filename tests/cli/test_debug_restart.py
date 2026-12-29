"""调试入口：默认只打开网页；重启/关闭只经核对过的 Windows 链和本地管道。"""

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from typing import Any

import pytest

from aureus.cli import debug_chain, debug_pipe, debug_processes, debug_restart
from aureus.common.paths import HomePathError

PROJECT_ROOT = Path(debug_restart.__file__).resolve().parents[2]
HOME = Path("C:/aureus-home")
STARTS = ("2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z")
NEW_STARTS = ("2026-01-01T00:00:00Z", "2026-01-01T00:00:11Z", "2026-01-01T00:00:12Z")
URL = "http://127.0.0.1:29501"


@pytest.fixture(autouse=True)
def block_live_control(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail immediately if any test misses an operating system or network mock."""

    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("Unexpected live control call")

    monkeypatch.setattr(subprocess, "run", unexpected)
    monkeypatch.setattr(debug_pipe, "io", SimpleNamespace(FileIO=unexpected))
    monkeypatch.setattr(debug_pipe, "ctypes", SimpleNamespace(WinDLL=unexpected))
    monkeypatch.setattr(debug_restart.httpx, "get", unexpected)
    monkeypatch.setattr(debug_restart.webbrowser, "open", unexpected)


def make_chain(
    home: Path = HOME,
    *,
    launcher_pid: int = 42,
    middle_pid: int = 43,
    listener_pid: int = 44,
    started: tuple[str, str, str] = STARTS,
    web_url: str | None = URL,
) -> debug_chain.InstanceChain:
    return debug_chain.InstanceChain(
        launcher_pid=launcher_pid,
        middle_pid=middle_pid,
        listener_pid=listener_pid,
        worker_pid=None,
        started=started,
        home=home,
        project_root=PROJECT_ROOT,
        web_url=web_url,
        kind="legacy",
    )


def make_host_worker_chain(
    home: Path = HOME,
    *,
    launcher_pid: int = 42,
    host_pid: int = 43,
    worker_pid: int = 44,
    started: tuple[str, str, str] = STARTS,
    web_url: str | None = URL,
    host_shim: debug_chain.ProcessRef | None = None,
    worker_shim: debug_chain.ProcessRef | None = None,
) -> debug_chain.InstanceChain:
    return debug_chain.InstanceChain(
        launcher_pid=launcher_pid,
        listener_pid=host_pid,
        worker_pid=worker_pid,
        started=started,
        home=home,
        project_root=PROJECT_ROOT,
        web_url=web_url,
        kind="host-worker",
        host_shim=host_shim,
        worker_shim=worker_shim,
    )


def chain_records(
    *,
    base_pythonw: Path,
    launcher_pid: int = 42,
    middle_pid: int = 43,
    listener_pid: int = 44,
    started: tuple[str, str, str] = STARTS,
) -> list[dict[str, object]]:
    command = f"pythonw.exe -m aureus.cli.windows_launcher --tray --owner-pid {launcher_pid}"
    return [
        {
            "ProcessId": listener_pid,
            "ParentProcessId": middle_pid,
            "ExecutablePath": str(base_pythonw),
            "CommandLine": command,
            "Started": started[2],
        },
        {
            "ProcessId": middle_pid,
            "ParentProcessId": launcher_pid,
            "ExecutablePath": str(PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"),
            "CommandLine": command,
            "Started": started[1],
        },
        {
            "ProcessId": launcher_pid,
            "ParentProcessId": 1,
            "ExecutablePath": str(PROJECT_ROOT / "Aureus.exe"),
            "CommandLine": str(PROJECT_ROOT / "Aureus.exe"),
            "Started": started[0],
        },
    ]


def host_worker_records(
    *,
    launcher_pid: int = 42,
    host_pid: int = 43,
    worker_pid: int = 44,
    started: tuple[str, str, str] = STARTS,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    host_command = f"pythonw.exe -m aureus.cli.host --tray --owner-pid {launcher_pid}"
    worker_command = f"pythonw.exe -X utf8 -u -m aureus.cli.worker --home {HOME} --port 29502"
    interpreter = str(PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe")
    launcher = {
        "ProcessId": launcher_pid,
        "ParentProcessId": 1,
        "ExecutablePath": str(PROJECT_ROOT / "Aureus.exe"),
        "CommandLine": str(PROJECT_ROOT / "Aureus.exe"),
        "Started": started[0],
    }
    host = {
        "ProcessId": host_pid,
        "ParentProcessId": launcher_pid,
        "ExecutablePath": interpreter,
        "CommandLine": host_command,
        "Started": started[1],
    }
    worker_records = [
        {
            "ProcessId": worker_pid,
            "ParentProcessId": host_pid,
            "ExecutablePath": interpreter,
            "CommandLine": worker_command,
            "Started": started[2],
        },
        host,
        launcher,
    ]
    listener_records = [
        host,
        launcher,
        {
            "ProcessId": 1,
            "ParentProcessId": 0,
            "ExecutablePath": "C:/Windows/explorer.exe",
            "CommandLine": "explorer.exe",
            "Started": "2025-12-31T23:59:59Z",
        },
    ]
    return worker_records, listener_records


def host_worker_records_with_shims(
    *,
    launcher_pid: int = 42,
    host_shim_pid: int = 43,
    host_pid: int = 44,
    worker_shim_pid: int = 45,
    worker_pid: int = 46,
    started: tuple[str, str, str, str, str] = (
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:00:01Z",
        "2026-01-01T00:00:02Z",
        "2026-01-01T00:00:03Z",
        "2026-01-01T00:00:04Z",
    ),
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    host_command = f"pythonw.exe -m aureus.cli.host --tray --owner-pid {launcher_pid}"
    worker_command = f"pythonw.exe -X utf8 -u -m aureus.cli.worker --home {HOME} --port 29502"
    venv_interpreter = str(PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe")
    launcher = {
        "ProcessId": launcher_pid,
        "ParentProcessId": 1,
        "ExecutablePath": str(PROJECT_ROOT / "Aureus.exe"),
        "CommandLine": str(PROJECT_ROOT / "Aureus.exe"),
        "Started": started[0],
    }
    host_shim = {
        "ProcessId": host_shim_pid,
        "ParentProcessId": launcher_pid,
        "ExecutablePath": venv_interpreter,
        "CommandLine": host_command,
        "Started": started[1],
    }
    host = {
        "ProcessId": host_pid,
        "ParentProcessId": host_shim_pid,
        "ExecutablePath": venv_interpreter,
        "CommandLine": host_command,
        "Started": started[2],
    }
    worker_shim = {
        "ProcessId": worker_shim_pid,
        "ParentProcessId": host_pid,
        "ExecutablePath": venv_interpreter,
        "CommandLine": worker_command,
        "Started": started[3],
    }
    worker_records = [
        {
            "ProcessId": worker_pid,
            "ParentProcessId": worker_shim_pid,
            "ExecutablePath": venv_interpreter,
            "CommandLine": worker_command,
            "Started": started[4],
        },
        worker_shim,
        host,
    ]
    listener_records = [host, host_shim, launcher]
    return worker_records, listener_records


def validate(
    records: list[dict[str, object]] | None,
    *,
    listener_pid: int = 44,
    expected_owner: int | None = 42,
    web_url: str | None = URL,
    base_pythonw: Path,
) -> debug_chain.InstanceChain | None:
    return debug_chain.validate_chain(
        records,
        listener_pid=listener_pid,
        base_pythonw=base_pythonw,
        project_root=PROJECT_ROOT,
        expected_owner=expected_owner,
        home=HOME,
        web_url=web_url,
    )


def validate_host_worker(
    worker_records: list[dict[str, object]] | None,
    listener_records: list[dict[str, object]] | None,
    *,
    host_pid: int = 43,
    worker_pid: int = 44,
    expected_owner: int | None = 42,
    web_url: str | None = URL,
    base_pythonw: Path,
) -> debug_chain.InstanceChain | None:
    return debug_chain.validate_host_worker_chain(
        worker_records,
        listener_records,
        listener_pid=host_pid,
        worker_pid=worker_pid,
        base_pythonw=base_pythonw,
        project_root=PROJECT_ROOT,
        expected_owner=expected_owner,
        home=HOME,
        web_url=web_url,
    )


# ---------------------------------------------------------------------------
# 默认无参数：只打开已发布网页。
# ---------------------------------------------------------------------------


def test_default_opens_only_published_instance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(debug_restart, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(debug_restart, "running_web_url", lambda home: URL)
    monkeypatch.setattr(debug_restart.webbrowser, "open", lambda url: opened.append(url) or True)
    assert debug_restart.main([]) == 0
    assert opened == [URL]
    assert "已打开当前实例网页" in capsys.readouterr().out


def test_default_never_guesses_or_starts_missing_instance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(debug_restart, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(debug_restart, "running_web_url", lambda home: None)
    monkeypatch.setattr(debug_restart.webbrowser, "open", lambda url: opened.append(url))
    assert debug_restart.main([]) == 1
    assert opened == []
    assert "未启动实例，也未重启" in capsys.readouterr().out


def test_default_invalid_home_and_browser_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def invalid_home() -> Path:
        raise HomePathError("合成数据目录无效")

    monkeypatch.setattr(debug_restart, "_launcher_home", invalid_home)
    assert debug_restart.main([]) == 1
    assert "合成数据目录无效" in capsys.readouterr().out
    monkeypatch.setattr(debug_restart, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(debug_restart, "running_web_url", lambda home: URL)
    monkeypatch.setattr(debug_restart.webbrowser, "open", lambda url: False)
    assert debug_restart.main([]) == 1
    assert "未发出重启请求" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 三层链核验。
# ---------------------------------------------------------------------------


@pytest.fixture
def base_pythonw(tmp_path: Path) -> Path:
    install = tmp_path / "versioned"
    install.mkdir()
    executable = install / "pythonw.exe"
    executable.write_bytes(b"synthetic interpreter")
    return executable


def test_complete_three_layer_chain_is_accepted(base_pythonw: Path) -> None:
    chain = validate(chain_records(base_pythonw=base_pythonw), base_pythonw=base_pythonw)
    assert chain is not None
    assert (chain.launcher_pid, chain.middle_pid, chain.listener_pid) == (42, 43, 44)
    assert chain.worker_pid is None
    assert chain.kind == "legacy"
    assert chain.started == STARTS
    assert chain.home == HOME
    assert chain.project_root == PROJECT_ROOT
    assert chain.web_url == URL


def test_complete_host_worker_chain_is_accepted(base_pythonw: Path) -> None:
    worker_records, listener_records = host_worker_records()
    chain = validate_host_worker(worker_records, listener_records, base_pythonw=base_pythonw)
    assert chain == make_host_worker_chain()
    assert chain is not None
    assert (chain.launcher_pid, chain.listener_pid, chain.worker_pid) == (42, 43, 44)
    assert chain.middle_pid is None
    assert chain.started == STARTS
    assert chain.kind == "host-worker"


HostWorkerRecords = tuple[list[dict[str, object]], list[dict[str, object]]]


def test_host_worker_chain_with_venv_shims_is_accepted(base_pythonw: Path) -> None:
    worker_records, listener_records = host_worker_records_with_shims()
    chain = validate_host_worker(
        worker_records,
        listener_records,
        host_pid=44,
        worker_pid=46,
        base_pythonw=base_pythonw,
    )
    assert chain == make_host_worker_chain(
        host_pid=44,
        worker_pid=46,
        started=(
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:02Z",
            "2026-01-01T00:00:04Z",
        ),
        host_shim=debug_chain.ProcessRef(43, "2026-01-01T00:00:01Z"),
        worker_shim=debug_chain.ProcessRef(45, "2026-01-01T00:00:03Z"),
    )


def _host_missing_module(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["CommandLine"] = "pythonw.exe -m unrelated.module --tray --owner-pid 42"


def _worker_missing_module(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[0]["CommandLine"] = "pythonw.exe -m aureus.cli.host --tray --owner-pid 42"


def _host_missing_tray(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["CommandLine"] = "pythonw.exe -m aureus.cli.host --owner-pid 42"


def _host_owner_mismatch(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["CommandLine"] = "pythonw.exe -m aureus.cli.host --tray --owner-pid 77"


def _worker_parent_mismatch(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[0]["ParentProcessId"] = 99


def _host_parent_mismatch(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["ParentProcessId"] = 99


def _host_pid_mismatch(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["ProcessId"] = 99


def _worker_pid_mismatch(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[0]["ProcessId"] = 99


def _host_wrong_executable(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["ExecutablePath"] = "C:/other/pythonw.exe"


def _worker_wrong_executable(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[0]["ExecutablePath"] = "C:/other/pythonw.exe"


def _host_worker_reversed_started(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["Started"] = "2026-01-01T00:00:03Z"


def _worker_shim_wrong_module(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["CommandLine"] = "pythonw.exe -m unrelated.module --home C:/aureus-home"


def _host_shim_wrong_executable(records: HostWorkerRecords) -> None:
    _worker_records, listener_records = records
    listener_records[1]["ExecutablePath"] = "C:/other/pythonw.exe"


def _worker_shim_parent_mismatch(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["ParentProcessId"] = 99


def _worker_shim_reversed_started(records: HostWorkerRecords) -> None:
    worker_records, _listener_records = records
    worker_records[1]["Started"] = "2026-01-01T00:00:05Z"


@pytest.mark.parametrize(
    "mutator",
    [
        _host_missing_module,
        _worker_missing_module,
        _host_missing_tray,
        _host_owner_mismatch,
        _worker_parent_mismatch,
        _host_parent_mismatch,
        _host_pid_mismatch,
        _worker_pid_mismatch,
        _host_wrong_executable,
        _worker_wrong_executable,
        _host_worker_reversed_started,
    ],
)
def test_host_worker_chain_rejects_any_mismatch(
    mutator: Callable[[HostWorkerRecords], None],
    base_pythonw: Path,
) -> None:
    records = host_worker_records()
    mutator(records)
    worker_records, listener_records = records
    assert validate_host_worker(worker_records, listener_records, base_pythonw=base_pythonw) is None


@pytest.mark.parametrize(
    "mutator",
    [
        _worker_shim_wrong_module,
        _host_shim_wrong_executable,
        _worker_shim_parent_mismatch,
        _worker_shim_reversed_started,
    ],
)
def test_host_worker_chain_rejects_bad_venv_shim(
    mutator: Callable[[HostWorkerRecords], None],
    base_pythonw: Path,
) -> None:
    records = host_worker_records_with_shims()
    mutator(records)
    worker_records, listener_records = records
    assert (
        validate_host_worker(
            worker_records,
            listener_records,
            host_pid=44,
            worker_pid=46,
            base_pythonw=base_pythonw,
        )
        is None
    )


def test_host_worker_chain_rejects_other_owner_and_missing_records(
    base_pythonw: Path,
) -> None:
    records = host_worker_records()
    worker_records, listener_records = records
    assert (
        validate_host_worker(
            worker_records,
            listener_records,
            expected_owner=77,
            base_pythonw=base_pythonw,
        )
        is None
    )
    assert validate_host_worker(None, None, base_pythonw=base_pythonw) is None


def _drop_launcher(records: list[dict[str, object]]) -> None:
    records.pop()


def _wrong_listener_path(records: list[dict[str, object]]) -> None:
    records[0]["ExecutablePath"] = "C:/other/pythonw.exe"


def _wrong_middle_path(records: list[dict[str, object]]) -> None:
    records[1]["ExecutablePath"] = "C:/other/pythonw.exe"


def _wrong_launcher_path(records: list[dict[str, object]]) -> None:
    records[2]["ExecutablePath"] = "C:/other/Aureus.exe"


def _middle_missing_module(records: list[dict[str, object]]) -> None:
    records[1]["CommandLine"] = "pythonw.exe -m unrelated.module --tray --owner-pid 42"


def _listener_missing_tray(records: list[dict[str, object]]) -> None:
    records[0]["CommandLine"] = "pythonw.exe -m aureus.cli.windows_launcher --owner-pid 42"


def _middle_owner_mismatch(records: list[dict[str, object]]) -> None:
    records[1]["CommandLine"] = "pythonw.exe -m aureus.cli.windows_launcher --tray --owner-pid 77"


def _listener_owner_mismatch(records: list[dict[str, object]]) -> None:
    records[0]["CommandLine"] = "pythonw.exe -m aureus.cli.windows_launcher --tray --owner-pid 77"


def _reversed_started(records: list[dict[str, object]]) -> None:
    records[2]["Started"] = "2026-01-01T00:00:03Z"


def _middle_parent_mismatch(records: list[dict[str, object]]) -> None:
    records[1]["ParentProcessId"] = 99


def _listener_parent_mismatch(records: list[dict[str, object]]) -> None:
    records[0]["ParentProcessId"] = 99


def _not_a_record(records: list[dict[str, object]]) -> None:
    records[1] = "not-a-process"  # type: ignore[assignment]


@pytest.mark.parametrize(
    "mutator",
    [
        _drop_launcher,
        _wrong_listener_path,
        _wrong_middle_path,
        _wrong_launcher_path,
        _middle_missing_module,
        _listener_missing_tray,
        _middle_owner_mismatch,
        _listener_owner_mismatch,
        _reversed_started,
        _middle_parent_mismatch,
        _listener_parent_mismatch,
        _not_a_record,
    ],
)
def test_chain_validation_rejects_any_mismatch(
    mutator: Callable[[list[dict[str, object]]], None],
    base_pythonw: Path,
) -> None:
    records = chain_records(base_pythonw=base_pythonw)
    mutator(records)
    assert validate(records, base_pythonw=base_pythonw) is None


def test_chain_validation_rejects_other_owner_and_missing_records(base_pythonw: Path) -> None:
    records = chain_records(base_pythonw=base_pythonw)
    assert validate(records, expected_owner=77, base_pythonw=base_pythonw) is None
    assert validate(None, base_pythonw=base_pythonw) is None


def test_chain_accepts_only_verifiable_aliases_of_the_base_interpreter(
    tmp_path: Path, base_pythonw: Path
) -> None:
    install = base_pythonw.parent
    alias = tmp_path / "alias"
    if sys.platform == "win32":
        import_module("_winapi").CreateJunction(str(install), str(alias))
    else:
        alias.symlink_to(install, target_is_directory=True)
    records = chain_records(base_pythonw=base_pythonw)
    records[0]["ExecutablePath"] = str(alias / "pythonw.exe")
    assert validate(records, base_pythonw=base_pythonw) == make_chain()

    foreign = tmp_path / "other" / "pythonw.exe"
    foreign.parent.mkdir()
    foreign.write_bytes(base_pythonw.read_bytes())
    for rejected in (foreign, tmp_path / "missing" / "pythonw.exe", Path("pythonw.exe")):
        records[0]["ExecutablePath"] = str(rejected)
        assert validate(records, base_pythonw=base_pythonw) is None
    base_pythonw.unlink()
    records[0]["ExecutablePath"] = str(base_pythonw)
    assert validate(records, base_pythonw=base_pythonw) is None


def test_find_instance_chain_uses_published_listener(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [44])
    monkeypatch.setattr(debug_processes, "_lock_matches", lambda home, pid: True)
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    assert debug_processes.find_instance_chain(tmp_path) == make_chain(tmp_path)


def test_find_instance_chain_accepts_host_worker_with_worker_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    seen_pids: list[int] = []
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [43])

    def records(pid: int) -> list[dict[str, object]]:
        seen_pids.append(pid)
        worker_records, listener_records = host_worker_records()
        if pid == 44:
            return worker_records
        assert pid == 43
        return listener_records

    monkeypatch.setattr(debug_processes, "_process_chain_records", records)
    (tmp_path / "aureus.lock.pid").write_text("44\n", encoding="utf-8")
    assert debug_processes.find_instance_chain(tmp_path) == make_host_worker_chain(tmp_path)
    assert seen_pids == [44, 43]


def test_find_instance_chain_rejects_wrong_listener_or_lock_owner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: host_worker_records()[1 if pid == 43 else 0],
    )
    (tmp_path / "aureus.lock.pid").write_text("44\n", encoding="utf-8")
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [44])
    assert debug_processes.find_instance_chain(tmp_path) is None
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [43])
    (tmp_path / "aureus.lock.pid").write_text("45\n", encoding="utf-8")
    assert debug_processes.find_instance_chain(tmp_path) is None
    (tmp_path / "aureus.lock.pid").unlink()
    assert debug_processes.find_instance_chain(tmp_path) is None


def test_find_instance_chain_accepts_host_worker_with_venv_shims(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [44])

    def records(pid: int) -> list[dict[str, object]]:
        worker_records, listener_records = host_worker_records_with_shims()
        return worker_records if pid == 46 else listener_records

    monkeypatch.setattr(debug_processes, "_process_chain_records", records)
    (tmp_path / "aureus.lock.pid").write_text("46\n", encoding="utf-8")
    assert debug_processes.find_instance_chain(tmp_path) == make_host_worker_chain(
        tmp_path,
        host_pid=44,
        worker_pid=46,
        started=(
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:02Z",
            "2026-01-01T00:00:04Z",
        ),
        host_shim=debug_chain.ProcessRef(43, "2026-01-01T00:00:01Z"),
        worker_shim=debug_chain.ProcessRef(45, "2026-01-01T00:00:03Z"),
    )


def test_find_instance_chain_without_web_accepts_host_worker_from_worker_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: None)
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: host_worker_records()[1 if pid == 43 else 0],
    )
    (tmp_path / "aureus.lock.pid").write_text("44\n", encoding="utf-8")
    assert debug_processes.find_instance_chain(tmp_path) == make_host_worker_chain(
        tmp_path, web_url=None
    )


def test_find_instance_chain_refuses_multiple_or_mismatched_listeners(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(debug_processes, "_process_chain_records", pytest.fail)
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [44, 45])
    assert debug_processes.find_instance_chain(tmp_path) is None
    monkeypatch.setattr(debug_processes, "_listening_pids", lambda port: [44])
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    monkeypatch.setattr(debug_processes, "_lock_matches", lambda home, pid: False)
    assert debug_processes.find_instance_chain(tmp_path) is None


def test_headless_control_uses_only_the_requested_home_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "aureus.lock.pid").write_text("44", encoding="utf-8")
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: None)
    monkeypatch.setattr(debug_processes, "_process_chain_records", pytest.fail)
    assert debug_processes.find_instance_chain(tmp_path) is None
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: host_worker_records()[1 if pid == 43 else 0],
    )
    assert debug_processes.find_instance_chain(other) == make_host_worker_chain(other, web_url=None)


def test_find_instance_chain_without_web_uses_lock_pid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: None)
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    (tmp_path / "aureus.lock.pid").write_text("44\n", encoding="utf-8")
    assert debug_processes.find_instance_chain(tmp_path) == make_chain(tmp_path, web_url=None)


def test_find_instance_chain_without_web_rejects_lock_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: None)
    monkeypatch.setattr(
        debug_processes,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    (tmp_path / "aureus.lock.pid").write_text("45\n", encoding="utf-8")
    assert debug_processes.find_instance_chain(tmp_path) is None


def test_find_instance_chain_does_not_guess_without_any_instance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_processes, "running_web_instance", lambda home: None)
    monkeypatch.setattr(debug_processes, "_process_chain_records", pytest.fail)
    assert debug_processes.find_instance_chain(tmp_path) is None


def test_find_instance_chain_requires_windows_and_project_pythonw(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "linux")
    assert debug_processes.find_instance_chain(tmp_path) is None
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_base_pythonw_path", lambda root: None)
    assert debug_processes.find_instance_chain(tmp_path) is None


def test_base_pythonw_is_derived_only_from_the_project_venv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "checkout"
    venv = root / ".venv"
    venv.mkdir(parents=True)
    installation = tmp_path / "python-install"
    installation.mkdir()
    python = installation / "python.exe"
    python.write_bytes(b"synthetic executable")
    pythonw = installation / "pythonw.exe"
    pythonw.write_bytes(b"synthetic window executable")
    runtime = SimpleNamespace(
        prefix=str(venv),
        base_prefix=str(installation),
        _base_executable=str(python),
    )
    monkeypatch.setattr(debug_processes, "sys", runtime)
    assert debug_processes._base_pythonw_path(root) == pythonw
    for invalid in (python, "", None):
        runtime._base_executable = invalid
        assert debug_processes._base_pythonw_path(root) is None
    del runtime._base_executable
    assert debug_processes._base_pythonw_path(root) is None
    runtime._base_executable = str(python)
    pythonw.unlink()
    assert debug_processes._base_pythonw_path(root) is None
    runtime.prefix = str(tmp_path / "other-venv")
    assert debug_processes._base_pythonw_path(root) is None
    runtime.prefix = str(venv)
    runtime._base_executable = str(tmp_path / "missing-python.exe")
    assert debug_processes._base_pythonw_path(root) is None


def test_terminal_instance_is_detected_from_lock_holder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(debug_processes.sys, "platform", "win32")
    monkeypatch.setattr(debug_processes, "_lock_listener_pid", lambda home: 55)
    monkeypatch.setattr(
        debug_processes,
        "_run_powershell",
        lambda command: json.dumps([{"CommandLine": "python -m aureus chat"}]),
    )
    assert debug_processes.terminal_instance(tmp_path) is True
    monkeypatch.setattr(
        debug_processes,
        "_run_powershell",
        lambda command: json.dumps(
            [{"CommandLine": "pythonw.exe -m aureus.cli.windows_launcher --tray --owner-pid 42"}]
        ),
    )
    assert debug_processes.terminal_instance(tmp_path) is False
    monkeypatch.setattr(
        debug_processes,
        "_run_powershell",
        lambda command: json.dumps(
            [{"CommandLine": "pythonw.exe -m aureus.cli.worker --home C:/aureus-home"}]
        ),
    )
    assert debug_processes.terminal_instance(tmp_path) is False
    monkeypatch.setattr(debug_processes, "_run_powershell", lambda command: "[]")
    assert debug_processes.terminal_instance(tmp_path) is False


# ---------------------------------------------------------------------------
# 命名管道客户端。
# ---------------------------------------------------------------------------


def test_pipe_name_matches_shared_hash_algorithm() -> None:
    canonical = os.path.normcase(str(PROJECT_ROOT.resolve())).rstrip("\\/")
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    assert debug_pipe._pipe_name(PROJECT_ROOT) == "\\\\.\\pipe\\AureusControl-" + digest


def test_pipe_wait_expires_before_control(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = iter([0.0, 0.0, 5.0])
    sleeps: list[float] = []
    monkeypatch.setattr(debug_pipe, "_pipe_exists", lambda name: False)
    monkeypatch.setattr(
        debug_pipe, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=sleeps.append)
    )
    assert not debug_pipe.wait_for_pipe(make_chain())
    assert sleeps == [0.5]


def test_send_control_writes_one_line_and_accepts_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, bytes, float]] = []
    responses = [b'{"ok":true,"state":"accepted"}\n']
    monkeypatch.setattr(
        debug_pipe,
        "_exchange_pipe",
        lambda pipe, payload, timeout: (
            captured.append((pipe, payload, timeout)) or responses.pop(0)
        ),
    )
    chain = make_chain()
    debug_pipe.send_control(chain, "restart")
    assert captured == [(debug_pipe._pipe_name(PROJECT_ROOT), b'{"command":"restart"}\n', 5.0)]


def test_send_control_refuses_rejection_invalid_json_and_unknown_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = [
        b'{"ok":false,"error":"processing"}\n',
        b"not-json\n",
        b'{"ok":true,"state":"other"}\n',
    ]
    monkeypatch.setattr(
        debug_pipe, "_exchange_pipe", lambda pipe, payload, timeout: responses.pop(0)
    )
    chain = make_chain()
    for command in ("restart", "shutdown", "restart"):
        with pytest.raises(debug_pipe.ControlError):
            debug_pipe.send_control(chain, command)
    with pytest.raises(debug_pipe.ControlError):
        debug_pipe.send_control(chain, "open")
    assert responses == []


def test_send_control_surfaces_pipe_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(pipe: str, payload: bytes, seconds: float) -> bytes:
        raise debug_pipe.ControlError("控制通道没有响应。")

    monkeypatch.setattr(debug_pipe, "_exchange_pipe", timeout)
    with pytest.raises(debug_pipe.ControlError):
        debug_pipe.send_control(make_chain(), "shutdown")


class BrokenWriteHandle:
    def write(self, payload: bytes) -> int:
        raise OSError("synthetic broken pipe")

    def close(self) -> None:
        return None


class EmptyReadHandle:
    def write(self, payload: bytes) -> int:
        return len(payload)

    def read(self, size: int) -> bytes:
        return b""

    def close(self) -> None:
        return None


def test_exchange_pipe_converts_write_error_to_control_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(debug_pipe, "_connect_pipe", lambda name, timeout: BrokenWriteHandle())
    with pytest.raises(debug_pipe.ControlError):
        debug_pipe._exchange_pipe("\\\\.\\pipe\\test", b"{}\n", 1.0)


def test_exchange_pipe_reports_empty_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(debug_pipe, "_connect_pipe", lambda name, timeout: EmptyReadHandle())
    with pytest.raises(debug_pipe.ControlError):
        debug_pipe._exchange_pipe("\\\\.\\pipe\\test", b"{}\n", 1.0)


# ---------------------------------------------------------------------------
# 进程存在性核对。
# ---------------------------------------------------------------------------


def test_processes_gone_compares_creation_time_not_only_pid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = make_chain()
    times = {42: STARTS[0], 43: STARTS[1], 44: STARTS[2]}
    monkeypatch.setattr(debug_processes, "_process_started_times", lambda pids: dict(times))
    assert not debug_processes.processes_gone(chain, include_launcher=True)
    assert not debug_processes.processes_gone(chain, include_launcher=False)
    times[43] = "different"
    times[44] = "reused"
    assert debug_processes.processes_gone(chain, include_launcher=False)
    assert not debug_processes.processes_gone(chain, include_launcher=True)
    del times[42]
    assert debug_processes.processes_gone(chain, include_launcher=True)
    monkeypatch.setattr(debug_processes, "_process_started_times", lambda pids: None)
    assert not debug_processes.processes_gone(chain, include_launcher=True)


def test_host_worker_processes_gone_watches_host_and_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = make_host_worker_chain()
    times = {42: STARTS[0], 43: STARTS[1], 44: STARTS[2]}
    monkeypatch.setattr(debug_processes, "_process_started_times", lambda pids: dict(times))
    assert not debug_processes.processes_gone(chain, include_launcher=False)
    times[43] = "different"
    times[44] = "reused"
    assert debug_processes.processes_gone(chain, include_launcher=False)
    assert not debug_processes.processes_gone(chain, include_launcher=True)
    del times[42]
    assert debug_processes.processes_gone(chain, include_launcher=True)


def test_host_worker_processes_gone_also_watches_venv_shims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = make_host_worker_chain(
        host_shim=debug_chain.ProcessRef(45, "2026-01-01T00:00:03Z"),
        worker_shim=debug_chain.ProcessRef(46, "2026-01-01T00:00:04Z"),
    )
    times = {
        42: STARTS[0],
        43: STARTS[1],
        44: STARTS[2],
        45: "2026-01-01T00:00:03Z",
        46: "2026-01-01T00:00:04Z",
    }
    monkeypatch.setattr(debug_processes, "_process_started_times", lambda pids: dict(times))
    times[43] = "host gone"
    times[44] = "worker gone"
    assert not debug_processes.processes_gone(chain, include_launcher=False)
    times[45] = "host shim gone"
    assert not debug_processes.processes_gone(chain, include_launcher=False)
    times[46] = "worker shim gone"
    assert debug_processes.processes_gone(chain, include_launcher=False)


def test_launcher_identity_requires_same_path_and_creation_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = make_chain()
    monkeypatch.setattr(
        debug_processes,
        "_launcher_identity",
        lambda chain: (str(PROJECT_ROOT / "Aureus.exe"), STARTS[0]),
    )
    assert debug_processes.launcher_is_current(chain)
    monkeypatch.setattr(
        debug_processes,
        "_launcher_identity",
        lambda chain: (str(PROJECT_ROOT / "Aureus.exe"), "new"),
    )
    assert not debug_processes.launcher_is_current(chain)
    monkeypatch.setattr(debug_processes, "_launcher_identity", lambda chain: None)
    assert not debug_processes.launcher_is_current(chain)


# ---------------------------------------------------------------------------
# 正常等待。
# ---------------------------------------------------------------------------


def test_wait_for_restart_requires_new_python_under_same_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    new_chain = make_chain(tmp_path, middle_pid=53, listener_pid=54, started=NEW_STARTS)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: new_chain)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) == new_chain


def test_wait_for_restart_requires_new_host_and_worker_under_same_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_host_worker_chain(tmp_path)
    new_chain = make_host_worker_chain(tmp_path, host_pid=53, worker_pid=54, started=NEW_STARTS)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: new_chain)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) == new_chain


@pytest.mark.parametrize(
    "candidate",
    [
        make_chain(middle_pid=53, listener_pid=54, started=STARTS),
        make_chain(middle_pid=53, listener_pid=54, started=NEW_STARTS, web_url=None),
    ],
)
def test_wait_for_restart_rejects_wrong_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, candidate: debug_chain.InstanceChain
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: candidate)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    ticks = iter([0.0, 190.0])
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(debug_restart.time, "sleep", lambda seconds: None)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) is None


def test_wait_for_restart_accepts_reused_pid_with_newer_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    reused = make_chain(tmp_path, middle_pid=43, listener_pid=44, started=NEW_STARTS)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: reused)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) == reused


def test_wait_for_restart_times_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: False)
    ticks = iter([0.0, 190.0])
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(debug_restart.time, "sleep", lambda seconds: None)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) is None


def test_wait_for_tree_exit_and_new_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_tree_exit(chain, 190.0)
    monkeypatch.setattr(debug_processes, "processes_gone", lambda chain, include_launcher: False)
    ticks = iter([0.0, 190.0])
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(debug_restart.time, "sleep", lambda seconds: None)
    assert not debug_restart._wait_for_tree_exit(chain, 190.0)

    new_chain = make_chain(
        tmp_path,
        launcher_pid=52,
        middle_pid=53,
        listener_pid=54,
        started=(
            "2026-01-01T00:00:10Z",
            "2026-01-01T00:00:11Z",
            "2026-01-01T00:00:12Z",
        ),
    )
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: new_chain)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_new_launcher(tmp_path, chain, 190.0) == new_chain
    assert debug_restart._wait_for_new_launcher(tmp_path, chain, 190.0) != chain


def test_wait_for_new_launcher_times_out_on_same_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: chain)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    ticks = iter([0.0, 190.0])
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(debug_restart.time, "sleep", lambda seconds: None)
    assert debug_restart._wait_for_new_launcher(tmp_path, chain, 190.0) is None


# ---------------------------------------------------------------------------
# 控制流程：确认、取消和强制分支。
# ---------------------------------------------------------------------------


def patch_prepare(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[debug_chain.InstanceChain, list[str]]:
    chain = make_chain(tmp_path)
    sent: list[str] = []
    monkeypatch.setattr(debug_restart, "_prepare_control", lambda home, action: chain)
    monkeypatch.setattr(
        debug_pipe,
        "send_control",
        lambda chain, command: sent.append(command),
    )
    return chain, sent


def test_restart_success_returns_after_new_python(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    new_chain = make_chain(tmp_path, middle_pid=53, listener_pid=54, started=NEW_STARTS)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: new_chain)
    assert debug_restart._restart(tmp_path, force_wait=190.0) == 0
    assert sent == ["restart"]


def test_restart_control_error_does_not_wait(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, _sent = patch_prepare(monkeypatch, tmp_path)

    def refuse(chain: debug_chain.InstanceChain, command: str) -> None:
        raise debug_pipe.ControlError("控制通道拒绝了请求。")

    monkeypatch.setattr(debug_pipe, "send_control", refuse)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", pytest.fail)
    assert debug_restart._restart(tmp_path, force_wait=190.0) == 1


def test_restart_timeout_then_cancel_ends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: False)
    monkeypatch.setattr(debug_processes, "taskkill_launcher", pytest.fail)
    assert debug_restart._restart(tmp_path, force_wait=5.0) == 1
    assert sent == ["restart"]


@pytest.mark.parametrize("action", [debug_restart._restart, debug_restart._shutdown])
@pytest.mark.parametrize("change", ["chain", "root", "started", "unavailable"])
def test_force_rechecks_chain_and_launcher_before_kill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, action: Callable[..., int], change: str
) -> None:
    chain, sent = patch_prepare(monkeypatch, tmp_path)
    current = make_chain(tmp_path, launcher_pid=52) if change == "chain" else chain
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", lambda chain, wait: False)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: current)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_processes, "taskkill_launcher", pytest.fail)
    monkeypatch.setattr(debug_processes, "start_launcher", pytest.fail)
    queries: list[str] = []

    def query(command: str) -> str | None:
        queries.append(command)
        if change == "unavailable":
            return None
        root = tmp_path if change == "root" else PROJECT_ROOT
        started = NEW_STARTS[1] if change == "started" else STARTS[0]
        return json.dumps({"ExecutablePath": str(root / "Aureus.exe"), "Started": started})

    monkeypatch.setattr(debug_processes, "_run_powershell", query)
    assert action(tmp_path, force_wait=5.0) == 1
    assert sent == ["restart" if action is debug_restart._restart else "shutdown"]
    assert len(queries) == (0 if change == "chain" else 1)


def test_restart_force_target_change_ends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_restart, "_verify_before_force", lambda home, chain: False)
    monkeypatch.setattr(debug_processes, "taskkill_launcher", pytest.fail)
    assert debug_restart._restart(tmp_path, force_wait=5.0) == 1
    assert sent == ["restart"]


def test_restart_force_success_order_and_taskkill_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, _sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_restart, "_verify_before_force", lambda home, chain: True)
    actions: list[str] = []
    monkeypatch.setattr(
        debug_processes, "taskkill_launcher", lambda chain: actions.append("kill") or True
    )
    monkeypatch.setattr(
        debug_restart,
        "_wait_for_tree_exit",
        lambda chain, seconds: actions.append("exit") or True,
    )
    monkeypatch.setattr(
        debug_processes, "start_launcher", lambda chain: actions.append("start") or True
    )
    monkeypatch.setattr(
        debug_restart,
        "_wait_for_new_launcher",
        lambda home, chain, seconds: actions.append("ready") or chain,
    )
    assert debug_restart._restart(tmp_path, force_wait=5.0) == 0
    assert actions == ["kill", "exit", "start", "ready"]

    actions.clear()
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_processes, "taskkill_launcher", lambda chain: False)
    assert debug_restart._restart(tmp_path, force_wait=5.0) == 1


def test_shutdown_cancel_force_and_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", lambda chain, seconds: True)
    assert debug_restart._shutdown(tmp_path, force_wait=190.0) == 0
    assert sent == ["shutdown"]

    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", lambda chain, seconds: False)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: False)
    monkeypatch.setattr(debug_processes, "taskkill_launcher", pytest.fail)
    assert debug_restart._shutdown(tmp_path, force_wait=5.0) == 1

    actions: list[str] = []
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_restart, "_verify_before_force", lambda home, chain: True)
    monkeypatch.setattr(
        debug_processes, "taskkill_launcher", lambda chain: actions.append("kill") or True
    )

    def wait_exit(chain: debug_chain.InstanceChain, seconds: float) -> bool:
        if seconds == debug_restart._FORCE_EXIT_WAIT_SECONDS:
            actions.append("exit")
            return True
        actions.append("timeout")
        return False

    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", wait_exit)
    monkeypatch.setattr(debug_processes, "start_launcher", pytest.fail)
    assert debug_restart._shutdown(tmp_path, force_wait=5.0) == 0
    assert actions == ["timeout", "kill", "exit"]


def test_shutdown_force_target_change_ends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", lambda chain, seconds: False)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_restart, "_verify_before_force", lambda home, chain: False)
    monkeypatch.setattr(debug_processes, "taskkill_launcher", pytest.fail)
    assert debug_restart._shutdown(tmp_path, force_wait=5.0) == 1


# ---------------------------------------------------------------------------
# 强制命令只作用于顶层启动器。
# ---------------------------------------------------------------------------


def test_taskkill_targets_only_the_verified_launcher_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def run(args: list[str], **options: Any) -> CompletedProcess[str]:
        calls.append((args, options))
        return CompletedProcess(args, 0)

    monkeypatch.setattr(debug_processes.subprocess, "run", run)
    assert debug_processes.taskkill_launcher(make_chain())
    assert calls[0][0] == ["taskkill", "/T", "/F", "/PID", "42"]
    assert calls[0][1]["creationflags"] == subprocess.CREATE_NO_WINDOW

    monkeypatch.setattr(
        debug_processes.subprocess,
        "run",
        lambda args, **options: CompletedProcess(args, 1),
    )
    assert not debug_processes.taskkill_launcher(make_chain())


def test_start_launcher_calls_start_process_for_root_exe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def run(args: list[str], **options: Any) -> CompletedProcess[str]:
        commands.append(args)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(debug_processes.subprocess, "run", run)
    assert debug_processes.start_launcher(make_chain())
    assert commands[0][:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
    assert "Start-Process -FilePath" in commands[0][-1]
    assert str(PROJECT_ROOT / "Aureus.exe") in commands[0][-1]


# ---------------------------------------------------------------------------
# 准备阶段：找不到链、旧启动器、终端实例和非交互终端。
# ---------------------------------------------------------------------------


def test_prepare_control_reports_unverified_or_terminal_instances(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(debug_restart, "_interactive_terminal", lambda: True)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: None)
    monkeypatch.setattr(debug_processes, "terminal_instance", lambda home: True)
    assert debug_restart._prepare_control(tmp_path, "重启") is None
    assert "/restart" in capsys.readouterr().out

    monkeypatch.setattr(debug_processes, "terminal_instance", lambda home: False)
    assert debug_restart._prepare_control(tmp_path, "重启") is None
    assert "找不到完整且核对通过" in capsys.readouterr().out

    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: chain)
    monkeypatch.setattr(debug_pipe, "wait_for_pipe", lambda chain: False)
    assert debug_restart._prepare_control(tmp_path, "重启") is None
    assert "旧版 exe" in capsys.readouterr().out


def test_prepare_control_cancel_and_target_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_interactive_terminal", lambda: True)
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: chain)
    monkeypatch.setattr(debug_pipe, "wait_for_pipe", lambda chain: True)
    monkeypatch.setattr(debug_restart, "_report_chain", lambda chain, home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: False)
    assert debug_restart._prepare_control(tmp_path, "重启") is None

    changed = make_chain(tmp_path, launcher_pid=52)
    checks = iter([chain, changed])
    monkeypatch.setattr(debug_processes, "find_instance_chain", lambda home: next(checks))
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: True)
    assert debug_restart._prepare_control(tmp_path, "重启") is None


def test_prepare_control_refuses_noninteractive_terminal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(debug_restart, "_interactive_terminal", lambda: False)
    monkeypatch.setattr(debug_processes, "find_instance_chain", pytest.fail)
    monkeypatch.setattr("builtins.input", pytest.fail)
    assert debug_restart._prepare_control(tmp_path, "重启") is None


# ---------------------------------------------------------------------------
# main()：--force 只缩短等待，仍需动作；旧用法不变。
# ---------------------------------------------------------------------------


def test_main_force_requires_restart_or_shutdown(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(debug_restart, "_launcher_home", pytest.fail)
    assert debug_restart.main(["--force"]) == 1
    assert "--force 只能与" in capsys.readouterr().out


def test_main_force_shortens_only_the_normal_wait(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(debug_restart, "_launcher_home", lambda: tmp_path)

    def restart(home: Path, *, force_wait: float) -> int:
        waits.append(force_wait)
        return 0

    def shutdown(home: Path, *, force_wait: float) -> int:
        waits.append(force_wait)
        return 0

    monkeypatch.setattr(debug_restart, "_restart", restart)
    monkeypatch.setattr(debug_restart, "_shutdown", shutdown)
    assert debug_restart.main(["--restart"]) == 0
    assert debug_restart.main(["--restart", "--force"]) == 0
    assert debug_restart.main(["--shutdown"]) == 0
    assert debug_restart.main(["--shutdown", "--force"]) == 0
    assert waits == [190.0, 5.0, 190.0, 5.0]


def test_main_rejects_restart_and_shutdown_together() -> None:
    with pytest.raises(SystemExit):
        debug_restart.main(["--restart", "--shutdown"])


def test_old_password_entry_points_are_gone() -> None:
    assert not hasattr(debug_restart, "getpass")
    assert not hasattr(debug_restart, "_verified_target")
