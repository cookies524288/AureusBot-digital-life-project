"""调试入口：默认只打开网页；重启/关闭只经核对过的 Windows 链和本地管道。"""

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from typing import Any

import pytest

from aureus.cli import debug_restart
from aureus.common.paths import HomePathError

PROJECT_ROOT = Path(debug_restart.__file__).resolve().parents[2]
HOME = Path("C:/aureus-home")
STARTS = ("2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z")
NEW_STARTS = ("2026-01-01T00:00:00Z", "2026-01-01T00:00:11Z", "2026-01-01T00:00:12Z")
URL = "http://127.0.0.1:29501"


def make_chain(
    home: Path = HOME,
    *,
    launcher_pid: int = 42,
    middle_pid: int = 43,
    listener_pid: int = 44,
    started: tuple[str, str, str] = STARTS,
    web_url: str | None = URL,
) -> debug_restart.InstanceChain:
    return debug_restart.InstanceChain(
        launcher_pid=launcher_pid,
        middle_pid=middle_pid,
        listener_pid=listener_pid,
        started=started,
        home=home,
        project_root=PROJECT_ROOT,
        web_url=web_url,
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


def validate(
    records: list[dict[str, object]] | None,
    *,
    listener_pid: int = 44,
    expected_owner: int | None = 42,
    web_url: str | None = URL,
    base_pythonw: Path,
) -> debug_restart.InstanceChain | None:
    return debug_restart._validate_chain(
        records,
        listener_pid=listener_pid,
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
    assert chain.started == STARTS
    assert chain.home == HOME
    assert chain.project_root == PROJECT_ROOT
    assert chain.web_url == URL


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
        subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(install)],
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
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
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_restart, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(debug_restart, "_listening_pids", lambda port: [44])
    monkeypatch.setattr(debug_restart, "_lock_matches", lambda home, pid: True)
    monkeypatch.setattr(
        debug_restart,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    assert debug_restart._find_instance_chain(tmp_path) == make_chain(tmp_path)


def test_find_instance_chain_refuses_multiple_or_mismatched_listeners(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_restart, "running_web_instance", lambda home: (URL, 42))
    monkeypatch.setattr(debug_restart, "_process_chain_records", pytest.fail)
    monkeypatch.setattr(debug_restart, "_listening_pids", lambda port: [44, 45])
    assert debug_restart._find_instance_chain(tmp_path) is None
    monkeypatch.setattr(debug_restart, "_listening_pids", lambda port: [44])
    monkeypatch.setattr(debug_restart, "_lock_matches", lambda home, pid: False)
    assert debug_restart._find_instance_chain(tmp_path) is None


def test_find_instance_chain_without_web_uses_lock_pid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_restart, "running_web_instance", lambda home: None)
    monkeypatch.setattr(
        debug_restart,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    (tmp_path / "aureus.lock.pid").write_text("44\n", encoding="utf-8")
    assert debug_restart._find_instance_chain(tmp_path) == make_chain(tmp_path, web_url=None)


def test_find_instance_chain_without_web_rejects_lock_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_restart, "running_web_instance", lambda home: None)
    monkeypatch.setattr(
        debug_restart,
        "_process_chain_records",
        lambda pid: chain_records(base_pythonw=base_pythonw),
    )
    (tmp_path / "aureus.lock.pid").write_text("45\n", encoding="utf-8")
    assert debug_restart._find_instance_chain(tmp_path) is None


def test_find_instance_chain_does_not_guess_without_any_instance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_pythonw: Path
) -> None:
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_base_pythonw_path", lambda root: base_pythonw)
    monkeypatch.setattr(debug_restart, "running_web_instance", lambda home: None)
    monkeypatch.setattr(debug_restart, "_process_chain_records", pytest.fail)
    assert debug_restart._find_instance_chain(tmp_path) is None


def test_find_instance_chain_requires_windows_and_project_pythonw(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(debug_restart.sys, "platform", "linux")
    assert debug_restart._find_instance_chain(tmp_path) is None
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_base_pythonw_path", lambda root: None)
    assert debug_restart._find_instance_chain(tmp_path) is None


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
    monkeypatch.setattr(debug_restart, "sys", runtime)
    assert debug_restart._base_pythonw_path(root) == pythonw
    for invalid in (python, "", None):
        runtime._base_executable = invalid
        assert debug_restart._base_pythonw_path(root) is None
    del runtime._base_executable
    assert debug_restart._base_pythonw_path(root) is None
    runtime._base_executable = str(python)
    pythonw.unlink()
    assert debug_restart._base_pythonw_path(root) is None
    runtime.prefix = str(tmp_path / "other-venv")
    assert debug_restart._base_pythonw_path(root) is None
    runtime.prefix = str(venv)
    runtime._base_executable = str(tmp_path / "missing-python.exe")
    assert debug_restart._base_pythonw_path(root) is None


def test_terminal_instance_is_detected_from_lock_holder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(debug_restart.sys, "platform", "win32")
    monkeypatch.setattr(debug_restart, "_lock_listener_pid", lambda home: 55)
    monkeypatch.setattr(
        debug_restart,
        "_run_powershell",
        lambda command: json.dumps([{"CommandLine": "python -m aureus chat"}]),
    )
    assert debug_restart._terminal_instance(tmp_path) is True
    monkeypatch.setattr(
        debug_restart,
        "_run_powershell",
        lambda command: json.dumps(
            [{"CommandLine": "pythonw.exe -m aureus.cli.windows_launcher --tray --owner-pid 42"}]
        ),
    )
    assert debug_restart._terminal_instance(tmp_path) is False
    monkeypatch.setattr(debug_restart, "_run_powershell", lambda command: "[]")
    assert debug_restart._terminal_instance(tmp_path) is False


# ---------------------------------------------------------------------------
# 命名管道客户端。
# ---------------------------------------------------------------------------


def test_pipe_name_matches_shared_hash_algorithm() -> None:
    canonical = os.path.normcase(str(PROJECT_ROOT.resolve())).rstrip("\\/")
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    assert debug_restart._pipe_name(PROJECT_ROOT) == "\\\\.\\pipe\\AureusControl-" + digest


def test_send_control_writes_one_line_and_accepts_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, bytes, float]] = []
    responses = [b'{"ok":true,"state":"accepted"}\n']
    monkeypatch.setattr(
        debug_restart,
        "_exchange_pipe",
        lambda pipe, payload, timeout: (
            captured.append((pipe, payload, timeout)) or responses.pop(0)
        ),
    )
    chain = make_chain()
    debug_restart._send_control(chain, "restart")
    assert captured == [(debug_restart._pipe_name(PROJECT_ROOT), b'{"command":"restart"}\n', 5.0)]


def test_send_control_refuses_rejection_invalid_json_and_unknown_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = [
        b'{"ok":false,"error":"processing"}\n',
        b"not-json\n",
        b'{"ok":true,"state":"other"}\n',
    ]
    monkeypatch.setattr(
        debug_restart, "_exchange_pipe", lambda pipe, payload, timeout: responses.pop(0)
    )
    chain = make_chain()
    for command in ("restart", "shutdown", "restart"):
        with pytest.raises(debug_restart.ControlError):
            debug_restart._send_control(chain, command)
    with pytest.raises(debug_restart.ControlError):
        debug_restart._send_control(chain, "open")
    assert responses == []


def test_send_control_surfaces_pipe_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(pipe: str, payload: bytes, seconds: float) -> bytes:
        raise debug_restart.ControlError("控制通道没有响应。")

    monkeypatch.setattr(debug_restart, "_exchange_pipe", timeout)
    with pytest.raises(debug_restart.ControlError):
        debug_restart._send_control(make_chain(), "shutdown")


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
    monkeypatch.setattr(debug_restart, "_connect_pipe", lambda name, timeout: BrokenWriteHandle())
    with pytest.raises(debug_restart.ControlError):
        debug_restart._exchange_pipe("\\\\.\\pipe\\test", b"{}\n", 1.0)


def test_exchange_pipe_reports_empty_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(debug_restart, "_connect_pipe", lambda name, timeout: EmptyReadHandle())
    with pytest.raises(debug_restart.ControlError):
        debug_restart._exchange_pipe("\\\\.\\pipe\\test", b"{}\n", 1.0)


# ---------------------------------------------------------------------------
# 进程存在性核对。
# ---------------------------------------------------------------------------


def test_processes_gone_compares_creation_time_not_only_pid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = make_chain()
    times = {42: STARTS[0], 43: STARTS[1], 44: STARTS[2]}
    monkeypatch.setattr(debug_restart, "_process_started_times", lambda pids: dict(times))
    assert not debug_restart._processes_gone(chain, include_launcher=True)
    assert not debug_restart._processes_gone(chain, include_launcher=False)
    times[43] = "different"
    times[44] = "reused"
    assert debug_restart._processes_gone(chain, include_launcher=False)
    assert not debug_restart._processes_gone(chain, include_launcher=True)
    del times[42]
    assert debug_restart._processes_gone(chain, include_launcher=True)
    monkeypatch.setattr(debug_restart, "_process_started_times", lambda pids: None)
    assert not debug_restart._processes_gone(chain, include_launcher=True)


def test_launcher_identity_requires_same_path_and_creation_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = make_chain()
    monkeypatch.setattr(
        debug_restart,
        "_launcher_identity",
        lambda chain: (str(PROJECT_ROOT / "Aureus.exe"), STARTS[0]),
    )
    assert debug_restart._launcher_is_current(chain)
    monkeypatch.setattr(
        debug_restart, "_launcher_identity", lambda chain: (str(PROJECT_ROOT / "Aureus.exe"), "new")
    )
    assert not debug_restart._launcher_is_current(chain)
    monkeypatch.setattr(debug_restart, "_launcher_identity", lambda chain: None)
    assert not debug_restart._launcher_is_current(chain)


# ---------------------------------------------------------------------------
# 正常等待。
# ---------------------------------------------------------------------------


def test_wait_for_restart_requires_new_python_under_same_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    new_chain = make_chain(tmp_path, middle_pid=53, listener_pid=54, started=NEW_STARTS)
    monkeypatch.setattr(debug_restart, "_processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: new_chain)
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
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, candidate: debug_restart.InstanceChain
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: candidate)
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
    monkeypatch.setattr(debug_restart, "_processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: reused)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) == reused


def test_wait_for_restart_times_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_processes_gone", lambda chain, include_launcher: False)
    ticks = iter([0.0, 190.0])
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(debug_restart.time, "sleep", lambda seconds: None)
    assert debug_restart._wait_for_restart(tmp_path, chain, 190.0) is None


def test_wait_for_tree_exit_and_new_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_processes_gone", lambda chain, include_launcher: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_tree_exit(chain, 190.0)
    monkeypatch.setattr(debug_restart, "_processes_gone", lambda chain, include_launcher: False)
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
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: new_chain)
    monkeypatch.setattr(debug_restart, "_healthy", lambda url: True)
    monkeypatch.setattr(debug_restart.time, "monotonic", lambda: 0.0)
    assert debug_restart._wait_for_new_launcher(tmp_path, chain, 190.0) == new_chain
    assert debug_restart._wait_for_new_launcher(tmp_path, chain, 190.0) != chain


def test_wait_for_new_launcher_times_out_on_same_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: chain)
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
) -> tuple[debug_restart.InstanceChain, list[str]]:
    chain = make_chain(tmp_path)
    sent: list[str] = []
    monkeypatch.setattr(debug_restart, "_prepare_control", lambda home, action: chain)
    monkeypatch.setattr(
        debug_restart,
        "_send_control",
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

    def refuse(chain: debug_restart.InstanceChain, command: str) -> None:
        raise debug_restart.ControlError("控制通道拒绝了请求。")

    monkeypatch.setattr(debug_restart, "_send_control", refuse)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", pytest.fail)
    assert debug_restart._restart(tmp_path, force_wait=190.0) == 1


def test_restart_timeout_then_cancel_ends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: False)
    monkeypatch.setattr(debug_restart, "_taskkill_launcher", pytest.fail)
    assert debug_restart._restart(tmp_path, force_wait=5.0) == 1
    assert sent == ["restart"]


def test_restart_force_target_change_ends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_restart", lambda home, chain, wait: None)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_restart, "_verify_before_force", lambda home, chain: False)
    monkeypatch.setattr(debug_restart, "_taskkill_launcher", pytest.fail)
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
        debug_restart, "_taskkill_launcher", lambda chain: actions.append("kill") or True
    )
    monkeypatch.setattr(
        debug_restart,
        "_wait_for_tree_exit",
        lambda chain, seconds: actions.append("exit") or True,
    )
    monkeypatch.setattr(
        debug_restart, "_start_launcher", lambda chain: actions.append("start") or True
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
    monkeypatch.setattr(debug_restart, "_taskkill_launcher", lambda chain: False)
    assert debug_restart._restart(tmp_path, force_wait=5.0) == 1


def test_shutdown_cancel_force_and_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _chain, sent = patch_prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", lambda chain, seconds: True)
    assert debug_restart._shutdown(tmp_path, force_wait=190.0) == 0
    assert sent == ["shutdown"]

    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", lambda chain, seconds: False)
    monkeypatch.setattr(debug_restart, "_report_current", lambda home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: False)
    monkeypatch.setattr(debug_restart, "_taskkill_launcher", pytest.fail)
    assert debug_restart._shutdown(tmp_path, force_wait=5.0) == 1

    actions: list[str] = []
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: word == "FORCE")
    monkeypatch.setattr(debug_restart, "_verify_before_force", lambda home, chain: True)
    monkeypatch.setattr(
        debug_restart, "_taskkill_launcher", lambda chain: actions.append("kill") or True
    )

    def wait_exit(chain: debug_restart.InstanceChain, seconds: float) -> bool:
        if seconds == debug_restart._FORCE_EXIT_WAIT_SECONDS:
            actions.append("exit")
            return True
        actions.append("timeout")
        return False

    monkeypatch.setattr(debug_restart, "_wait_for_tree_exit", wait_exit)
    monkeypatch.setattr(debug_restart, "_start_launcher", pytest.fail)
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
    monkeypatch.setattr(debug_restart, "_taskkill_launcher", pytest.fail)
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

    monkeypatch.setattr(debug_restart.subprocess, "run", run)
    assert debug_restart._taskkill_launcher(make_chain())
    assert calls[0][0] == ["taskkill", "/T", "/F", "/PID", "42"]
    assert calls[0][1]["creationflags"] == subprocess.CREATE_NO_WINDOW

    monkeypatch.setattr(
        debug_restart.subprocess,
        "run",
        lambda args, **options: CompletedProcess(args, 1),
    )
    assert not debug_restart._taskkill_launcher(make_chain())


def test_start_launcher_calls_start_process_for_root_exe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def run(args: list[str], **options: Any) -> CompletedProcess[str]:
        commands.append(args)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(debug_restart.subprocess, "run", run)
    assert debug_restart._start_launcher(make_chain())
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
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: None)
    monkeypatch.setattr(debug_restart, "_terminal_instance", lambda home: True)
    assert debug_restart._prepare_control(tmp_path, "重启") is None
    assert "/restart" in capsys.readouterr().out

    monkeypatch.setattr(debug_restart, "_terminal_instance", lambda home: False)
    assert debug_restart._prepare_control(tmp_path, "重启") is None
    assert "找不到完整且核对通过" in capsys.readouterr().out

    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: chain)
    monkeypatch.setattr(debug_restart, "_wait_for_pipe", lambda chain: False)
    assert debug_restart._prepare_control(tmp_path, "重启") is None
    assert "旧版 exe" in capsys.readouterr().out


def test_prepare_control_cancel_and_target_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chain = make_chain(tmp_path)
    monkeypatch.setattr(debug_restart, "_interactive_terminal", lambda: True)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: chain)
    monkeypatch.setattr(debug_restart, "_wait_for_pipe", lambda chain: True)
    monkeypatch.setattr(debug_restart, "_report_chain", lambda chain, home: None)
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: False)
    assert debug_restart._prepare_control(tmp_path, "重启") is None

    changed = make_chain(tmp_path, launcher_pid=52)
    checks = iter([chain, changed])
    monkeypatch.setattr(debug_restart, "_find_instance_chain", lambda home: next(checks))
    monkeypatch.setattr(debug_restart, "_confirm", lambda prompt, word: True)
    assert debug_restart._prepare_control(tmp_path, "重启") is None


def test_prepare_control_refuses_noninteractive_terminal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(debug_restart, "_interactive_terminal", lambda: False)
    monkeypatch.setattr(debug_restart, "_find_instance_chain", pytest.fail)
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
