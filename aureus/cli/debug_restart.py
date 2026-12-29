"""Open the published console or request a verified Windows restart or shutdown."""

import argparse
import sys
import time
import webbrowser
from pathlib import Path

import httpx

from aureus.common.paths import HomePathError
from aureus.web.runner import running_web_url

from . import debug_pipe, debug_processes
from .debug_chain import InstanceChain
from .debug_chain import ProcessRef as ProcessRef
from .debug_pipe import ControlError
from .windows_launcher import _launcher_home

# D186 gives the C# watchdog 180 seconds and CLI verification another ten.
_NORMAL_WAIT_SECONDS = 190.0
# --force shortens the normal wait while retaining both confirmations.
_FORCE_WAIT_SECONDS = 5.0
_WAIT_POLL_SECONDS = 1.0
_HEALTH_TIMEOUT_SECONDS = 3.0
# This window covers tree exit after taskkill, independent of startup.
_FORCE_EXIT_WAIT_SECONDS = 30.0


def _healthy(url: str) -> bool:
    try:
        return httpx.get(url, trust_env=False, timeout=_HEALTH_TIMEOUT_SECONDS).status_code == 200
    except (httpx.HTTPError, httpx.InvalidURL):
        return False


def _wait_for_restart(
    home: Path, chain: InstanceChain, wait_seconds: float
) -> InstanceChain | None:
    """Wait for a newer runtime under the original launcher and Job Object (D204)."""
    deadline = time.monotonic() + wait_seconds
    while True:
        if debug_processes.processes_gone(chain, include_launcher=False):
            current = debug_processes.find_instance_chain(home)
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
    """Wait for the launcher and all original processes to exit."""
    deadline = time.monotonic() + wait_seconds
    while True:
        if debug_processes.processes_gone(chain, include_launcher=True):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_WAIT_POLL_SECONDS)


def _wait_for_new_launcher(
    home: Path, previous: InstanceChain, wait_seconds: float
) -> InstanceChain | None:
    """Require a new launcher and a healthy published instance after forced restart."""
    deadline = time.monotonic() + wait_seconds
    while True:
        current = debug_processes.find_instance_chain(home)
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
    """Allow runtime changes only when the original launcher is still verified."""
    current = debug_processes.find_instance_chain(home)
    if current is not None and (
        current.launcher_pid != chain.launcher_pid or current.started[0] != chain.started[0]
    ):
        return False
    return debug_processes.launcher_is_current(chain)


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
    current = debug_processes.find_instance_chain(home)
    if current is None:
        print("当前未发现完整且核对通过的进程链。")
        return
    _report_chain(current, home)


def _prepare_control(home: Path, action: str) -> InstanceChain | None:
    """Show the target and verify it again after confirmation."""
    if not _interactive_terminal():
        print("需要可交互的终端，已退出；未发送控制命令。")
        return None
    chain = debug_processes.find_instance_chain(home)
    if chain is None:
        if debug_processes.terminal_instance(home):
            print("检测到终端实例；请使用 /restart 或 /quit。未结束任何进程。")
        else:
            print("找不到完整且核对通过的 Windows 启动器进程链；未结束任何进程。")
        return None
    if not debug_pipe.wait_for_pipe(chain):
        print(
            "当前启动器可能是旧版 exe，不包含本地控制入口；"
            "请先部署新的 Aureus.exe。未结束任何进程。"
        )
        return None
    _report_chain(chain, home)
    if not _confirm(f"确认{action}该实例？输入 yes 继续：", "yes"):
        print("已取消；未发送控制命令。")
        return None
    if debug_processes.find_instance_chain(home) != chain:
        print("目标实例在确认后发生变化；未发送控制命令。")
        return None
    return chain


def _restart(home: Path, *, force_wait: float) -> int:
    """Request restart once and require FORCE after timeout before terminating the tree."""
    chain = _prepare_control(home, "重启")
    if chain is None:
        return 1
    try:
        debug_pipe.send_control(chain, "restart")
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
    if not debug_processes.taskkill_launcher(chain):
        print("结束顶层启动器失败；未启动新实例。")
        return 1
    if not _wait_for_tree_exit(chain, _FORCE_EXIT_WAIT_SECONDS):
        print("顶层启动器结束后仍有旧进程未退出；未启动新实例。")
        return 1
    if not debug_processes.start_launcher(chain):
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
    """Request shutdown once and require FORCE after timeout without starting a replacement."""
    chain = _prepare_control(home, "关闭")
    if chain is None:
        return 1
    try:
        debug_pipe.send_control(chain, "shutdown")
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
    if not debug_processes.taskkill_launcher(chain):
        print("结束顶层启动器失败；未确认完整进程链退出。")
        return 1
    if not _wait_for_tree_exit(chain, _FORCE_EXIT_WAIT_SECONDS):
        print("顶层启动器结束后仍有旧进程未退出；请手动检查。")
        return 1
    print("已确认完整进程链退出；未启动新实例。")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Open the console by default and shorten only the normal wait with --force."""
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
