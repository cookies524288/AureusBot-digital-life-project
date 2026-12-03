"""host 入口：公开静态网页并监管唯一的 worker；同时提供终端附着模式。"""

import argparse
import base64
import contextlib
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from loguru import logger
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI
from websockets.sync.client import ClientConnection, connect

from aureus.common import (
    AureusPaths,
    WebConfig,
    configure_logging,
    home_is_default,
    resolve_home,
    shutdown_logging,
)
from aureus.common.paths import PROJECT_ROOT, HomePathError
from aureus.host.app import create_host_app
from aureus.host.config import HostConfig, HostConfigError, load_host_config
from aureus.host.supervisor import WorkerHealth, WorkerSupervisor
from aureus.web.runner import WebServer, WebServerError, running_web_instance

EXIT_OK = 0
EXIT_FAILURE = 1
_ATTACH_RETRY_SECONDS = 0.05
_TERMINAL_TOKEN_ENV = "AUREUS_TERMINAL_TOKEN"
_HOME_POINTER = "aureus-home.txt"
_HOST_LOG_FILE_NAME = "host.log"


class HostRuntime:
    """一个 host 进程内的监督器和公开网页服务。"""

    def __init__(
        self,
        paths: AureusPaths,
        config: HostConfig,
        *,
        fake_organs: bool,
        owner_pid: int | None = None,
        qq_test_group: str | None = None,
    ) -> None:
        self.paths = paths
        self.config = config
        self.supervisor = WorkerSupervisor(
            config,
            home=paths.home,
            fake_organs=fake_organs,
            qq_test_group=qq_test_group,
        )
        self.app = create_host_app(self.supervisor)
        self._server = WebServer(
            self.app,
            WebConfig(port=config.public_port, allow_remote=config.allow_remote),
            home=paths.home,
        )
        self._owner_pid = owner_pid
        self._server_started = False

    @property
    def public_url(self) -> str:
        """公开网页地址。"""
        return self.config.public_url

    @property
    def public_started(self) -> bool:
        """公开网页是否已经监听。"""
        return self._server_started

    def start(
        self,
        *,
        tray: bool,
        opening_browser: bool,
        require_public: bool,
    ) -> WebServerError | None:
        """启动公开网页和 worker。

        Returns:
            公开端口没能绑定时的错误；未要求公开网页或成功时为 None。
        """
        public_error: WebServerError | None = None
        if self.config.web_enabled:
            try:
                self._server.start(
                    on_started=lambda: _announce_public_url(
                        self.public_url,
                        tray=tray,
                        opening_browser=opening_browser,
                    ),
                    owner_pid=self._owner_pid,
                )
                self._server_started = True
            except WebServerError as error:
                public_error = error
                if require_public:
                    raise
        self.supervisor.start()
        health = self.supervisor.health
        if health.state == "ready":
            logger.info(
                "host 就绪 role=host worker={} schema_version={} scheduler={} restarts={}",
                health.state,
                health.schema_version,
                health.scheduler,
                health.restarts,
            )
        else:
            logger.error(
                "host 未就绪 role=host worker={} restarts={}",
                health.state,
                health.restarts,
            )
        return public_error

    def stop(self) -> None:
        """先停止公开入口，再让 worker 正常收尾。"""
        if self._server_started:
            if not self._server.stop():
                print("网页线程没有在限定时间内退出，仍继续关闭 worker。", file=sys.stderr)
            self._server_started = False
        self.supervisor.stop(timeout=180.0)
        logger.info("host 停止 role=host worker={}", self.supervisor.health.state)


def _announce_public_url(url: str, *, tray: bool, opening_browser: bool) -> None:
    if tray:
        print(f"AUREUS_WEB_URL={url}", flush=True)
    if opening_browser and not tray:
        os.startfile(url)


def _host_home() -> Path:
    """按环境变量、项目迁移指针、默认数据根的优先级找到 home。"""
    if not home_is_default():
        return resolve_home()
    pointer = PROJECT_ROOT / _HOME_POINTER
    try:
        home = Path(pointer.read_text(encoding="utf-8-sig").strip())
    except FileNotFoundError:
        return resolve_home()
    except UnicodeDecodeError as error:
        raise HomePathError(f"请将 {pointer} 保存为 UTF-8 文本。") from error
    if not home.is_absolute() or not home.is_dir():
        raise HomePathError(f"请在 {pointer} 中填写现有数据根目录的绝对路径。")
    return home


def _open_existing(paths: AureusPaths, *, tray: bool) -> bool:
    instance = running_web_instance(paths.home)
    if instance is None:
        return False
    url, owner = instance
    try:
        response = httpx.get(url, timeout=1.0, trust_env=False)
    except (httpx.HTTPError, OSError):
        return False
    if response.status_code != 200:
        return False
    if tray:
        print(f"AUREUS_WEB_ATTACH={owner} {url}", flush=True)
    else:
        os.startfile(url)
    return True


def _report_failure(message: str, *, tray: bool) -> None:
    if tray:
        encoded = base64.b64encode(message.encode("utf-8")).decode("ascii")
        print(f"AUREUS_WEB_ERROR={encoded}", flush=True)
    else:
        print(message, file=sys.stderr)


def _wait_for_host_exit(runtime: HostRuntime) -> bool:
    stopping = threading.Event()
    restart_requested = False

    def read_control() -> None:
        nonlocal restart_requested
        try:
            while True:
                command = os.read(sys.stdin.fileno(), 1)
                if not command:
                    break
                if command == b"R":
                    restart_requested = True
                    break
        finally:
            stopping.set()

    if sys.stdin is not None:
        threading.Thread(
            target=read_control,
            name="aureus-host-control",
            daemon=True,
        ).start()
    try:
        while not stopping.is_set() and not runtime.supervisor.stopped.is_set():
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    stopping.set()
    return restart_requested


def run_host(
    paths: AureusPaths,
    *,
    fake_organs: bool,
    tray: bool,
    opening_browser: bool,
    owner_pid: int | None,
) -> int:
    """运行 host，直到托盘请求退出或 worker 正常停止。"""
    if _open_existing(paths, tray=tray):
        return EXIT_OK
    configure_logging(
        paths.log_dir,
        "INFO",
        to_console=not tray,
        file_name=_HOST_LOG_FILE_NAME,
    )
    try:
        try:
            config = load_host_config(paths.home)
        except HostConfigError as error:
            _report_failure(str(error), tray=tray)
            return EXIT_FAILURE
        if not config.web_enabled:
            _report_failure("aureus.toml 的 [web] enabled 已关闭，host 无法提供网页。", tray=tray)
            return EXIT_FAILURE
        runtime = HostRuntime(paths, config, fake_organs=fake_organs, owner_pid=owner_pid)
        try:
            runtime.start(tray=tray, opening_browser=opening_browser, require_public=True)
        except WebServerError as error:
            # 另一个 host 可能刚好先绑定了端口；再按实例地址附着一次。
            runtime.stop()
            if _open_existing(paths, tray=tray):
                return EXIT_OK
            _report_failure(str(error), tray=tray)
            return EXIT_FAILURE
        except BaseException:
            runtime.stop()
            raise
        if runtime.supervisor.health.state == "failed":
            # host 和加载/错误页保留，让维护者看到原因；C# 不会循环重启 host。
            _report_failure(runtime.supervisor.health.error or "核心启动失败。", tray=tray)
        try:
            restart_requested = _wait_for_host_exit(runtime)
        finally:
            runtime.stop()
        return 75 if restart_requested else EXIT_OK
    finally:
        shutdown_logging()


def run_chat_host(
    paths: AureusPaths,
    *,
    fake_organs: bool,
    qq_test_group: str | None = None,
    read_line: Callable[[], str],
    write_line: Callable[[str], None],
) -> int:
    """启动同一 host/worker 运行时，并把自己的终端接到 worker。"""
    existing = _existing_terminal(paths)
    if existing is not None:
        public_url = existing
        return _terminal_loop(
            endpoint=lambda: public_url.replace("http://", "ws://", 1) + "/terminal/ws",
            token="",
            read_line=read_line,
            write_line=write_line,
            supervisor_stopped=None,
            health=lambda: _public_worker_health(public_url),
            reconnect=True,
        )
    configure_logging(paths.log_dir, "INFO", to_console=False, file_name=_HOST_LOG_FILE_NAME)
    try:
        try:
            config = load_host_config(paths.home)
        except HostConfigError as error:
            print(f"错误：{error}", file=sys.stderr)
            return EXIT_FAILURE
        runtime = HostRuntime(
            paths,
            config,
            fake_organs=fake_organs,
            qq_test_group=qq_test_group,
        )
        public_error: WebServerError | None = None
        try:
            public_error = runtime.start(
                tray=False,
                opening_browser=False,
                require_public=False,
            )
            if public_error is not None:
                write_line(f"网页没有开启：{public_error}")
            if runtime.supervisor.health.state == "failed":
                print(f"错误：{runtime.supervisor.health.error}", file=sys.stderr)
                return EXIT_FAILURE

            def endpoint() -> str | None:
                if runtime.public_started:
                    return runtime.public_url.replace("http://", "ws://", 1) + "/terminal/ws"
                return _terminal_url(runtime.supervisor)

            token = "" if runtime.public_started else runtime.supervisor.token
            return _terminal_loop(
                endpoint=endpoint,
                token=token,
                read_line=read_line,
                write_line=write_line,
                supervisor_stopped=runtime.supervisor.stopped,
                health=lambda: runtime.supervisor.health,
                reconnect=True,
            )
        finally:
            runtime.stop()
    finally:
        shutdown_logging()


def _terminal_url(supervisor: WorkerSupervisor) -> str | None:
    base = supervisor.worker_url
    if base is None or supervisor.health.state != "ready":
        return None
    return base.replace("http://", "ws://", 1) + "/ws/terminal"


def _existing_terminal(paths: AureusPaths) -> str | None:
    instance = running_web_instance(paths.home)
    if instance is None:
        return None
    url, _owner = instance
    try:
        response = httpx.get(f"{url}/", timeout=1.0, trust_env=False)
    except (httpx.HTTPError, OSError):
        return None
    return url if response.status_code == 200 else None


def _public_worker_health(url: str) -> object:
    try:
        response = httpx.get(f"{url}/host/status", timeout=1.0, trust_env=False)
    except (httpx.HTTPError, OSError):
        return WorkerHealth("stopped")
    if response.status_code != 200:
        return WorkerHealth("stopped")
    payload = response.json()
    if not isinstance(payload, dict):
        return WorkerHealth("failed", error="host 状态格式无效。")
    state = payload.get("state")
    version = payload.get("version")
    error = payload.get("error")
    if state not in {"starting", "ready", "restarting", "failed", "stopped"}:
        return WorkerHealth("failed", error="host 状态格式无效。")
    return WorkerHealth(
        state,
        version=version if isinstance(version, str) else None,
        error=error if isinstance(error, str) else None,
    )


def _terminal_loop(
    *,
    endpoint: Callable[[], str | None],
    token: str,
    read_line: Callable[[], str],
    write_line: Callable[[str], None],
    supervisor_stopped: threading.Event | None,
    health: Callable[[], object] | None,
    reconnect: bool,
) -> int:
    inputs: queue.Queue[str | None] = queue.Queue()
    input_finished = threading.Event()

    def read_input() -> None:
        while True:
            try:
                line = read_line()
                if line:
                    inputs.put(line)
                else:
                    time.sleep(0.01)
            except (EOFError, KeyboardInterrupt):
                input_finished.set()
                inputs.put(None)
                return
            except Exception:
                input_finished.set()
                inputs.put(None)
                return

    threading.Thread(target=read_input, name="aureus-terminal-input", daemon=True).start()
    connection: ClientConnection | None = None
    quit_sent = False
    restart_pending = False
    try:
        while True:
            if supervisor_stopped is not None and supervisor_stopped.is_set():
                return EXIT_OK
            current_health = health() if health is not None else None
            if current_health is not None and getattr(current_health, "state", "") == "stopped":
                return EXIT_OK
            if current_health is not None and getattr(current_health, "state", "") == "failed":
                reason = getattr(current_health, "error", None) or "核心启动失败。"
                print(f"错误：{reason}", file=sys.stderr)
                return EXIT_FAILURE
            if connection is None:
                url = endpoint()
                if url is not None:
                    try:
                        connection = connect(
                            url,
                            additional_headers={"X-Aureus-Host-Token": token},
                            open_timeout=2,
                            close_timeout=2,
                            max_size=None,
                            proxy=None,
                            legacy=True,
                        )
                    except (OSError, TimeoutError, InvalidHandshake, InvalidURI):
                        connection = None
                if connection is None:
                    if not reconnect:
                        print("错误：无法连接核心终端。", file=sys.stderr)
                        return EXIT_FAILURE
                    if input_finished.is_set() and inputs.empty():
                        return EXIT_OK
                    time.sleep(_ATTACH_RETRY_SECONDS)
                    continue
            try:
                message = connection.recv(timeout=0.05)
                write_line(message.decode("utf-8") if isinstance(message, bytes) else message)
                continue
            except TimeoutError:
                pass
            except ConnectionClosed:
                connection = None
                restart_pending = False
                if not reconnect:
                    return EXIT_OK
                continue
            if restart_pending:
                continue
            received, line = _take_input(inputs, 0.0)
            if received:
                if line is None:
                    try:
                        connection.send("/quit")
                        quit_sent = True
                    except ConnectionClosed:
                        connection = None
                else:
                    try:
                        connection.send(line)
                        if line.strip().lower() == "/restart":
                            restart_pending = True
                    except ConnectionClosed:
                        connection = None
                        restart_pending = False
                        write_line("核心连接中断，正在等待重启。")
            elif input_finished.is_set() and supervisor_stopped is not None:
                # 输入已结束，/quit 已经送出；等 worker 写完时间线后由 stopped 事件收尾。
                continue
            elif input_finished.is_set() and supervisor_stopped is None and not quit_sent:
                try:
                    connection.send("/quit")
                    quit_sent = True
                except ConnectionClosed:
                    return EXIT_OK
    finally:
        if connection is not None:
            with contextlib.suppress(ConnectionClosed, OSError):
                connection.close()


def _take_input(inputs: queue.Queue[str | None], timeout: float) -> tuple[bool, str | None]:
    try:
        return True, inputs.get(timeout=timeout)
    except queue.Empty:
        return False, None


def run_terminal_attachment(url: str, token: str, read_line: Callable[[], str]) -> int:
    """只连接 worker 的终端通道；用于从网页打开独立 CLI 窗口。"""
    return _terminal_loop(
        endpoint=lambda: url,
        token=token,
        read_line=read_line,
        write_line=print,
        supervisor_stopped=None,
        health=None,
        reconnect=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Host 进程入口；兼容 C# 启动器现有参数和输出约定。"""
    parser = argparse.ArgumentParser(prog="aureus-host")
    parser.add_argument("--home", help=argparse.SUPPRESS)
    parser.add_argument("--fake", action="store_true")
    parser.add_argument("--tray", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--restarted", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--owner-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--single-process", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--attach-terminal", metavar="URL", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.attach_terminal is not None:
        token = os.environ.get(_TERMINAL_TOKEN_ENV, "")
        if not token:
            print("错误：终端连接缺少内部令牌。", file=sys.stderr)
            return EXIT_FAILURE
        return run_terminal_attachment(args.attach_terminal, token, input)
    if args.single_process:
        from aureus.cli import windows_launcher

        legacy_argv = [value for value in (argv or sys.argv[1:]) if value != "--single-process"]
        old_argv = sys.argv
        try:
            sys.argv = [old_argv[0], *legacy_argv]
            return windows_launcher.main()
        finally:
            sys.argv = old_argv
    try:
        home = Path(args.home).resolve() if args.home else _host_home()
        paths = AureusPaths(home)
    except (OSError, ValueError) as error:
        _report_failure(str(error), tray=args.tray)
        return EXIT_FAILURE
    try:
        return run_host(
            paths,
            fake_organs=args.fake,
            tray=args.tray,
            opening_browser=not args.restarted,
            owner_pid=args.owner_pid,
        )
    except BaseException as error:
        message = f"host 异常退出：{type(error).__name__}"
        _report_failure(message, tray=args.tray)
        if not args.tray:
            raise
        return EXIT_FAILURE


if __name__ == "__main__":
    raise SystemExit(main())
