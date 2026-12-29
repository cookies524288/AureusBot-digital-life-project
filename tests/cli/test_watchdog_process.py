"""由生产托盘动作驱动原始 180 秒看门狗，不验证命名管道身份。"""

import ctypes
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep

import pytest

from tests.cli.test_supervisor_process import compile_fixture

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="实际启动器使用 Windows Job 和命名管道"),
    pytest.mark.cli_integration,
]

GRACE_SECONDS = 180


class ObservedProcess:
    """持有最初进程句柄，避免以重用的 PID 判断子树是否已退出。"""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        self.kernel.OpenProcess.restype = ctypes.c_void_p
        self.kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.kernel.WaitForSingleObject.restype = ctypes.c_ulong
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        self.kernel.CloseHandle.restype = ctypes.c_int
        self.handle = self.kernel.OpenProcess(0x00100000, False, pid)
        assert self.handle, ctypes.WinError(ctypes.get_last_error())

    def alive(self) -> bool:
        result = self.kernel.WaitForSingleObject(self.handle, 0)
        assert result in (0, 258), ctypes.WinError(ctypes.get_last_error())
        return result == 258

    def close(self) -> None:
        assert self.kernel.CloseHandle(self.handle)


def eventually(check: Callable[[], bool], description: str, timeout: float = 10) -> None:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if check():
            return
        sleep(0.025)
    pytest.fail(description)


@dataclass
class WatchdogRun:
    root: Path
    command: str
    launcher: subprocess.Popen[bytes]
    sent_at: float = 0

    def check(self) -> None:
        error = self.root / "fixture-error.txt"
        assert not error.exists(), error.read_text(encoding="utf-8")


def test_production_watchdogs_reap_hung_subtrees_after_tray_controls(tmp_path: Path) -> None:
    runs: list[WatchdogRun] = []
    observed: list[ObservedProcess] = []
    old_trees: list[tuple[WatchdogRun, list[ObservedProcess], list[Path]]] = []
    try:
        for command in ("restart", "shutdown"):
            root = tmp_path / command
            root.mkdir()
            launcher = compile_fixture(
                root,
                fixture_source=Path(__file__).with_name("watchdog_process_fixture.cs"),
                child_main="WatchdogChild",
            )
            process = subprocess.Popen(
                [str(launcher), "--fake"], cwd=root, creationflags=subprocess.CREATE_NO_WINDOW
            )
            run = WatchdogRun(root, command, process)
            runs.append(run)
            eventually(
                lambda root=root: all(
                    (root / f"node-1-{depth}.started").exists() for depth in range(3)
                ),
                f"{command} 合成三层子树未就绪",
            )
            run.check()
            tree: list[ObservedProcess] = []
            leases: list[Path] = []
            for depth in range(3):
                record = json.loads((root / f"node-1-{depth}.started").read_text())
                member = ObservedProcess(record["pid"])
                observed.append(member)
                tree.append(member)
                leases.append(root / record["lease"])
                with pytest.raises(PermissionError), leases[-1].open("ab"):
                    pass
            old_trees.append((run, tree, leases))
            run.sent_at = monotonic()
            (root / "fixture-tray-command.txt").write_text(command, encoding="utf-8")
            eventually(
                lambda root=root: (
                    (root / "control-1.received").exists()
                    and (root / "fixture-tray-handled.json").exists()
                ),
                f"{command} 托盘请求未转给子进程",
            )
            assert (root / "control-1.received").read_text() == command
            receipt = json.loads((root / "fixture-tray-handled.json").read_text())
            assert receipt["command"] == command and receipt["enabled"] is False
            print(
                f"{command} 托盘已执行；监管 PID {process.pid}；子树 {[item.pid for item in tree]}"
            )

        deadline = max(run.sent_at for run in runs) + GRACE_SECONDS + 15
        deaths: dict[int, float] = {}
        checked_before_grace: set[str] = set()
        while len(deaths) < 6 and monotonic() < deadline:
            for run, tree, leases in old_trees:
                run.check()
                for member in tree:
                    if member.pid not in deaths and not member.alive():
                        deaths[member.pid] = monotonic() - run.sent_at
                        assert deaths[member.pid] >= GRACE_SECONDS
                if monotonic() - run.sent_at < GRACE_SECONDS - 1:
                    assert all(member.alive() for member in tree)
                    assert run.launcher.poll() is None
                    assert not (run.root / "node-2-0.started").exists()
                if (
                    run.command not in checked_before_grace
                    and monotonic() - run.sent_at >= GRACE_SECONDS - 5
                ):
                    for lease in leases:
                        with pytest.raises(PermissionError), lease.open("ab"):
                            pass
                    checked_before_grace.add(run.command)
            sleep(0.05)
        assert len(deaths) == 6, f"宽限后仍有旧子树进程存活：{deaths}"
        assert checked_before_grace == {"restart", "shutdown"}

        restart, shutdown = runs
        assert shutdown.launcher.wait(timeout=10) == 0
        eventually(
            lambda: all((restart.root / f"node-2-{depth}.started").exists() for depth in range(3)),
            "重启看门狗未启动唯一新子树",
        )
        new_tree: list[ObservedProcess] = []
        for depth in range(3):
            record = json.loads((restart.root / f"node-2-{depth}.started").read_text())
            member = ObservedProcess(record["pid"])
            observed.append(member)
            new_tree.append(member)
        for run, tree, leases in old_trees:
            assert all(not member.alive() for member in tree)
            for lease in leases:
                if run is restart and lease.name == "kernel.lock":
                    with pytest.raises(PermissionError), lease.open("ab"):
                        pass
                else:
                    with lease.open("ab"):
                        pass
        until = monotonic() + 3
        while monotonic() < until:
            assert restart.launcher.poll() is None
            assert all(member.alive() for member in new_tree)
            assert (restart.root / "fixture-starts.txt").read_text() == "2"
            assert (shutdown.root / "fixture-starts.txt").read_text() == "1"
            sleep(0.05)
        (restart.root / "generation-2.exit").touch()
        assert restart.launcher.wait(timeout=10) == 0
        assert all(not member.alive() for member in observed)
        for run in runs:
            run.check()
            with (run.root / "kernel.lock").open("ab"):
                pass
        print(f"生产宽限 {GRACE_SECONDS}s；六个旧进程实际退出耗时：{list(deaths.values())}")
    finally:
        for run in runs:
            if run.launcher.poll() is None:
                run.launcher.kill()
                run.launcher.wait(timeout=10)
        for member in observed:
            member.close()
