"""worker 子进程监管：回环随机端口、一次性令牌、健康等待和退避重启。"""

import base64
import contextlib
import json
import os
import socket
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep
from typing import IO, Literal, Protocol

import httpx
from loguru import logger

from aureus.common import AureusPaths

from .config import LOOPBACK_HOST, HostConfig

WORKER_FATAL_PREFIX = "AUREUS_WORKER_FATAL="
WORKER_LISTENING_PREFIX = "AUREUS_WORKER_LISTENING="
WORKER_RESTART_EXIT_CODE = 75
WORKER_DATABASE_EXIT_CODE = 78
WORKER_CONFIG_EXIT_CODE = 79
WORKER_BIND_EXIT_CODE = 80

_STARTUP_ATTEMPTS = 3
_PORT_BIND_RETRIES = 3
_HEALTH_POLL_SECONDS = 0.05
_HEALTH_REQUEST_SECONDS = 0.5
_HEALTH_PROBE_CACHE_SECONDS = 1.0
_BACKOFF_BASE_SECONDS = 1.0
_BACKOFF_CAP_SECONDS = 30.0
_STABLE_RESET_SECONDS = 60.0
_MAX_CRASHES = 5
_CONTROL_TIMEOUT_SECONDS = 3.0
_PROCESS_EXIT_TIMEOUT_SECONDS = 5.0

WorkerState = Literal["starting", "ready", "restarting", "failed", "stopped"]


@dataclass(frozen=True)
class WorkerHealth:
    """host 对外展示的 worker 状态；不含任何凭据。"""

    state: WorkerState
    version: str | None = None
    error: str | None = None
    schema_version: str | None = None
    scheduler: str | None = None
    restarts: int = 0


@dataclass(frozen=True)
class WorkerHealthDetails:
    """worker 健康接口里 host 需要缓存的非敏感字段。"""

    version: str
    schema_version: str | None = None
    scheduler: str | None = None


class ProcessHandle(Protocol):
    """监管器用到的最小进程接口；测试可替换成假进程。"""

    pid: int
    stdout: IO[str] | None

    def poll(self) -> int | None:
        """返回退出码；仍在运行时为 None。"""
        ...

    def wait(self, timeout: float | None = None) -> int:
        """等待进程退出并返回退出码。"""
        ...

    def terminate(self) -> None:
        """请求进程结束。"""
        ...

    def kill(self) -> None:
        """强制结束进程。"""
        ...


class WorkerSupervisor:
    """启动并监管唯一的 worker 进程。"""

    def __init__(
        self,
        config: HostConfig,
        *,
        home: Path,
        fake_organs: bool = False,
        qq_test_group: str | None = None,
        process_factory: Callable[[tuple[str, ...], dict[str, str]], ProcessHandle] | None = None,
        health_probe: Callable[[str, str], WorkerHealthDetails] | None = None,
        sleep_function: Callable[[float], None] = sleep,
        monotonic_function: Callable[[], float] = monotonic,
    ) -> None:
        self._config = config
        self._home = home
        self._fake_organs = fake_organs
        self._qq_test_group = qq_test_group
        self._process_factory = process_factory or self._start_process
        self._health_probe = health_probe or self._read_health_details
        self._sleep = sleep_function
        self._monotonic = monotonic_function
        self._lock = threading.RLock()
        self._state: WorkerState = "stopped"
        self._version: str | None = None
        self._error: str | None = None
        self._schema_version: str | None = None
        self._scheduler: str | None = None
        self._port: int | None = None
        self._process: ProcessHandle | None = None
        self._reader: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._output: deque[str] = deque(maxlen=30)
        self._fatal_category: str | None = None
        self._fatal_message: str | None = None
        self._listening = threading.Event()
        self._stop_requested = threading.Event()
        self._stopped = threading.Event()
        self._restart_requested = threading.Event()
        self._ready_since: float | None = None
        self._crash_count = 0
        self._restart_count = 0
        self._health_cache: WorkerHealth | None = None
        self._health_cache_at = 0.0

    @property
    def health(self) -> WorkerHealth:
        """当前 worker 状态快照。"""
        with self._lock:
            return WorkerHealth(
                self._state,
                self._version,
                self._error,
                self._schema_version,
                self._scheduler,
                self._restart_count,
            )

    def probe_health(self) -> WorkerHealth:
        """轻量探测 worker 当前健康；未 ready 时直接返回缓存状态。"""
        with self._lock:
            state = self._state
            url = f"http://{LOOPBACK_HOST}:{self._port}" if self._port is not None else None
            token = self._config.token
            restarts = self._restart_count
            cached = WorkerHealth(
                state,
                self._version,
                self._error,
                self._schema_version,
                self._scheduler,
                restarts,
            )
            cache = self._health_cache
            cache_at = self._health_cache_at
        if state != "ready" or url is None:
            return cached
        if cache is not None and self._monotonic() - cache_at < _HEALTH_PROBE_CACHE_SECONDS:
            return cache
        try:
            payload = self._fetch_health_payload(url, token, running=cached)
        except (httpx.HTTPError, OSError, ValueError):
            logger.warning("worker 健康探测失败 role=host error_type=health_probe")
            return WorkerHealth(
                "failed",
                error="核心健康检查失败，请查看日志。",
                restarts=restarts,
            )
        worker_state = _worker_state(payload.get("state") or payload.get("status"))
        version = payload.get("version")
        schema_version = payload.get("schema_version")
        scheduler = payload.get("scheduler")
        result = WorkerHealth(
            worker_state,
            version=version if isinstance(version, str) else None,
            error=None if worker_state == "ready" else "核心当前未就绪，请查看日志。",
            schema_version=schema_version if isinstance(schema_version, str) else None,
            scheduler=scheduler if isinstance(scheduler, str) else None,
            restarts=restarts,
        )
        with self._lock:
            if self._state == "ready":
                self._health_cache = result
                self._health_cache_at = self._monotonic()
        return result

    @property
    def worker_url(self) -> str | None:
        """Worker 的回环基地址；尚未分配端口时为 None。"""
        with self._lock:
            return f"http://{LOOPBACK_HOST}:{self._port}" if self._port is not None else None

    @property
    def token(self) -> str:
        """Host 访问 worker 的内部令牌；页面和日志都不得输出。"""
        return self._config.token

    @property
    def stopped(self) -> threading.Event:
        """Worker 正常退出（例如网页点了退出）时置位。"""
        return self._stopped

    def start(self) -> None:
        """启动首个 worker 并等待健康；失败时保留可展示的原因。"""
        with self._lock:
            if self._state not in {"stopped", "failed"}:
                raise RuntimeError("worker 监管器已经启动")
            if self._monitor is not None and self._monitor.is_alive():
                raise RuntimeError("worker 监管器仍在退出")
            self._stop_requested.clear()
            self._stopped.clear()
            self._restart_requested.clear()
            self._state = "starting"
            self._error = None
            self._version = None
            self._schema_version = None
            self._scheduler = None
            self._crash_count = 0
            self._restart_count = 0
            self._health_cache = None
        if not self._start_worker_with_retries():
            return
        with self._lock:
            if self._stop_requested.is_set():
                return
            self._state = "ready"
            self._ready_since = self._monotonic()
            self._health_cache = None
        logger.info(
            "worker 启动完成 role=worker version={} schema_version={} scheduler={}",
            self.health.version,
            self.health.schema_version,
            self.health.scheduler,
        )
        self._monitor = threading.Thread(
            target=self._monitor_worker, name="aureus-host-worker-monitor", daemon=True
        )
        self._monitor.start()

    def restart(self) -> None:
        """请求当前 worker 正常重启；监管线程会立即拉起重启。"""
        with self._lock:
            process = self._process
            online = self._state == "ready" and process is not None and process.poll() is None
        if not online:
            logger.warning("worker 尚未就绪，忽略重启请求")
            return
        logger.info("worker 重启请求 role=host")
        self._restart_requested.set()
        self._request_control("restart")

    def stop(self, timeout: float) -> bool:
        """停止 worker 并等待核心收尾；超时后结束进程树，避免留下孤儿。"""
        self._stop_requested.set()
        graceful = True
        with self._lock:
            process = self._process
        if process is not None and process.poll() is None:
            logger.info("worker 停止请求 role=host")
            self._request_control("shutdown")
            try:
                process.wait(timeout)
            except subprocess.TimeoutExpired:
                graceful = False
                logger.error("worker 未在 {} 秒内退出，结束进程", timeout)
                self._terminate_process(process)
        monitor = self._monitor
        if monitor is not None and monitor is not threading.current_thread():
            monitor.join(_PROCESS_EXIT_TIMEOUT_SECONDS)
            graceful = graceful and not monitor.is_alive()
        with self._lock:
            self._state = "stopped"
            self._error = None
            self._schema_version = None
            self._scheduler = None
            self._ready_since = None
            self._health_cache = None
            self._stopped.set()
        return graceful

    def _start_worker_with_retries(self) -> bool:
        """启动 worker；仅对回环端口竞争做少量重试。"""
        last_error = ""
        for attempt in range(_STARTUP_ATTEMPTS):
            if self._stop_requested.is_set():
                with self._lock:
                    self._state = "stopped"
                return False
            if not self._spawn_and_wait():
                self._reader_join()
                fatal = self._take_fatal()
                if fatal is not None:
                    return False
                with self._lock:
                    process = self._process
                if process is not None and process.poll() == WORKER_BIND_EXIT_CODE:
                    last_error = "worker 没能在回环端口启动，正在重试。"
                    logger.warning("worker 回环端口启动失败 role=worker attempt={}", attempt + 1)
                    self._discard_process()
                    continue
                if self._stop_requested.is_set():
                    return False
                last_error = self._startup_failure_message()
                break
            return True
        with self._lock:
            self._state = "failed"
            self._error = last_error or "worker 连续启动失败。"
            self._version = None
            self._schema_version = None
            self._scheduler = None
            self._health_cache = None
        logger.error("worker 启动失败 role=worker error_type=startup")
        return False

    def _spawn_and_wait(self) -> bool:
        port = self._allocate_port()
        with self._lock:
            self._port = port
            self._fatal_category = None
            self._fatal_message = None
            self._output.clear()
            self._listening.clear()
        command, environment = self._worker_invocation(port)
        try:
            process = self._process_factory(command, environment)
        except OSError as error:
            with self._lock:
                if not self._stop_requested.is_set():
                    self._state = "failed"
                    self._error = f"无法启动 worker：{error}"
            return False
        with self._lock:
            stopping = self._stop_requested.is_set()
            if not stopping:
                self._process = process
        if stopping:
            # 停机前未登记的进程不会被 stop 看到，由创建方负责回收。
            try:
                self._terminate_process(process)
            finally:
                if process.stdout is not None:
                    process.stdout.close()
            return False
        self._reader = threading.Thread(
            target=self._read_output,
            args=(process,),
            name="aureus-host-worker-output",
            daemon=True,
        )
        self._reader.start()
        details = self._wait_for_health(process, port)
        if details is None:
            return False
        with self._lock:
            if self._stop_requested.is_set():
                return False
            self._version = details.version
            self._schema_version = details.schema_version
            self._scheduler = details.scheduler
            self._error = None
            self._state = "ready"
            self._ready_since = self._monotonic()
            self._health_cache = None
        return True

    def _wait_for_health(self, process: ProcessHandle, port: int) -> WorkerHealthDetails | None:
        paths = AureusPaths(self._home)
        restoring = paths.pending_import_dir.exists() or paths.applying_import_dir.exists()
        deadline = self._monotonic() + self._config.startup_timeout
        while self._monotonic() < deadline or (restoring and paths.applying_import_dir.exists()):
            if self._stop_requested.is_set() or process.poll() is not None:
                return None
            # The offline restore includes a verified backup. Never kill it mid-placement.
            if restoring and paths.applying_import_dir.exists():
                deadline = self._monotonic() + self._config.startup_timeout
            if not self._listening.is_set():
                remaining = max(0.0, deadline - self._monotonic())
                self._listening.wait(min(_HEALTH_POLL_SECONDS, remaining))
                continue
            try:
                return self._health_probe(f"http://{LOOPBACK_HOST}:{port}", self._config.token)
            except (httpx.HTTPError, OSError, ValueError):
                self._sleep(_HEALTH_POLL_SECONDS)
        logger.error(
            "worker 在限定时间内没有就绪 role=worker timeout_seconds={}",
            self._config.startup_timeout,
        )
        self._terminate_process(process)
        return None

    def _monitor_worker(self) -> None:
        while not self._stop_requested.is_set():
            with self._lock:
                process = self._process
            if process is None:
                return
            code = process.wait()
            self._reader_join()
            if self._stop_requested.is_set():
                break
            if code == 0:
                with self._lock:
                    self._state = "stopped"
                    self._version = None
                    self._schema_version = None
                    self._scheduler = None
                    self._ready_since = None
                    self._health_cache = None
                logger.info("worker 正常退出 role=worker")
                self._stopped.set()
                return
            if code == WORKER_RESTART_EXIT_CODE or self._restart_requested.is_set():
                self._restart_requested.clear()
                with self._lock:
                    self._state = "restarting"
                    self._error = None
                    self._version = None
                    self._schema_version = None
                    self._scheduler = None
                    self._health_cache = None
                if not self._restart_after_delay(0.0):
                    return
                continue
            fatal = self._take_fatal()
            if fatal is not None:
                return
            with self._lock:
                ready_since = self._ready_since
                stable = (
                    ready_since is not None
                    and self._monotonic() - ready_since >= _STABLE_RESET_SECONDS
                )
                if stable:
                    self._crash_count = 0
                self._crash_count += 1
                crashes = self._crash_count
            if crashes >= _MAX_CRASHES:
                with self._lock:
                    self._state = "failed"
                    self._version = None
                    self._schema_version = None
                    self._scheduler = None
                    self._health_cache = None
                    self._error = (
                        f"核心连续异常退出 {crashes} 次，已停止自动重启。最后一次退出码 {code}。"
                    )
                logger.error("worker 连续异常退出 role=worker error_type=crash_limit")
                return
            delay = _backoff_delay(crashes)
            with self._lock:
                self._state = "restarting"
                self._version = None
                self._schema_version = None
                self._scheduler = None
                self._health_cache = None
                self._error = f"核心异常退出（退出码 {code}），{delay:g} 秒后重启。"
            logger.error(
                "worker 异常退出 role=worker exit_code={} restart_in={} restarts={}",
                code,
                delay,
                self.health.restarts,
            )
            if not self._restart_after_delay(delay):
                return

    def _restart_after_delay(self, delay: float) -> bool:
        deadline = self._monotonic() + delay
        while self._monotonic() < deadline:
            if self._stop_requested.wait(min(0.05, max(0.0, deadline - self._monotonic()))):
                return False
        self._discard_process()
        if self._stop_requested.is_set():
            return False
        if not self._spawn_and_wait():
            if self._stop_requested.is_set():
                return False
            fatal = self._take_fatal()
            if fatal is not None:
                return False
            with self._lock:
                self._state = "failed"
                self._error = self._startup_failure_message()
                self._version = None
                self._schema_version = None
                self._scheduler = None
                self._health_cache = None
            logger.error("worker 重启失败 role=worker error_type=startup")
            return False
        with self._lock:
            if self._stop_requested.is_set():
                return False
            self._restart_count += 1
            self._state = "ready"
            self._error = None
            self._ready_since = self._monotonic()
            self._health_cache = None
        logger.info(
            "worker 重启完成 role=worker restart_count={} version={} schema_version={}",
            self.health.restarts,
            self.health.version,
            self.health.schema_version,
        )
        return True

    def _take_fatal(self) -> str | None:
        with self._lock:
            category = self._fatal_category
            message = self._fatal_message
            if category is None and message is None:
                return None
            if category == "bind":
                return None
            self._state = "failed"
            self._version = None
            self._schema_version = None
            self._scheduler = None
            self._health_cache = None
            self._error = message or _default_fatal_message(category)
            result = self._error
        logger.error("worker 不可恢复失败 role=worker category={}", category or "unknown")
        return result

    def _read_output(self, process: ProcessHandle) -> None:
        stdout = process.stdout
        if stdout is None:
            return
        for raw_line in stdout:
            line = raw_line.rstrip("\r\n")
            if line.startswith(WORKER_FATAL_PREFIX):
                self._record_fatal(line[len(WORKER_FATAL_PREFIX) :])
            elif line.startswith(WORKER_LISTENING_PREFIX):
                self._listening.set()
            elif line:
                with self._lock:
                    self._output.append(line)
        with contextlib.suppress(OSError):
            stdout.close()

    def _record_fatal(self, encoded: str) -> None:
        try:
            payload = json.loads(base64.b64decode(encoded).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict):
            return
        category = payload.get("category")
        message = payload.get("message")
        if not isinstance(category, str) or not isinstance(message, str):
            return
        with self._lock:
            self._fatal_category = category
            self._fatal_message = message

    def _startup_failure_message(self) -> str:
        with self._lock:
            process = self._process
            output = list(self._output)
            fatal = self._fatal_message
        if fatal:
            return fatal
        code = process.poll() if process is not None else None
        last_line = output[-1] if output else ""
        if code is None:
            suffix = f"最后输出：{last_line}" if last_line else ""
            return f"worker 启动后没有通过健康检查。{suffix}"
        suffix = f"：{last_line}" if last_line else "。"
        return f"worker 启动失败（退出码 {code}）{suffix}"

    def _request_control(self, action: str) -> None:
        url = self.worker_url
        if url is None:
            return
        logger.info("host 向 worker 发送控制请求 action={}", action)
        try:
            httpx.post(
                f"{url}/control/{action}",
                headers={"X-Aureus-Host-Token": self._config.token},
                timeout=_CONTROL_TIMEOUT_SECONDS,
                trust_env=False,
            )
        except (httpx.HTTPError, OSError):
            logger.warning("worker 控制请求 {} 没有送达", action)

    def _worker_invocation(self, port: int) -> tuple[tuple[str, ...], dict[str, str]]:
        command = (
            *self._config.worker_command,
            "--home",
            str(self._home),
            "--port",
            str(port),
        )
        if self._fake_organs:
            command += ("--fake",)
        if self._qq_test_group is not None:
            command += ("--qq-test-group", self._qq_test_group)
        environment = os.environ.copy()
        environment["AUREUS_WORKER_TOKEN"] = self._config.token
        return command, environment

    def _start_process(
        self, command: tuple[str, ...], environment: dict[str, str]
    ) -> ProcessHandle:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=Path(__file__).resolve().parents[2],
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
        )
        return process

    @staticmethod
    def _allocate_port() -> int:
        last_error: OSError | None = None
        for _ in range(_PORT_BIND_RETRIES):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind((LOOPBACK_HOST, 0))
                port = int(listener.getsockname()[1])
            if port:
                return port
            last_error = OSError("没有分到可用端口")
        raise last_error or OSError("没有分到可用端口")

    @staticmethod
    def _read_health_details(url: str, token: str) -> WorkerHealthDetails:
        payload = WorkerSupervisor._fetch_health_payload(url, token)
        if payload.get("status") != "ready":
            raise ValueError("worker 健康检查没有报告 ready")
        version = payload.get("version")
        if not isinstance(version, str) or not version:
            raise ValueError("worker 健康检查缺少版本")
        schema_version = payload.get("schema_version")
        scheduler = payload.get("scheduler")
        if schema_version is not None and not isinstance(schema_version, str):
            raise ValueError("worker 健康检查的迁移版本格式无效")
        if scheduler is not None and not isinstance(scheduler, str):
            raise ValueError("worker 健康检查的调度器状态格式无效")
        return WorkerHealthDetails(
            version,
            schema_version=schema_version,
            scheduler=scheduler,
        )

    @staticmethod
    def _fetch_health_payload(
        url: str, token: str, *, running: WorkerHealth | None = None
    ) -> dict[str, object]:
        response = httpx.get(
            f"{url}/api/health",
            headers={"X-Aureus-Host-Token": token},
            timeout=_HEALTH_REQUEST_SECONDS,
            trust_env=False,
        )
        if response.status_code == 503 and running is not None:
            # Only forward known state labels. Keep the versions verified at startup.
            payload = response.json()
            if isinstance(payload, dict) and payload.get("role") == "worker":
                state = payload.get("state")
                scheduler = payload.get("scheduler")
                if (
                    state in ("starting", "failed")
                    and state == payload.get("status") == payload.get("worker")
                    and scheduler in ("ready", "disabled", "missing", "stopped", "failed")
                ):
                    return {
                        "state": state,
                        "scheduler": scheduler,
                        "version": running.version,
                        "schema_version": running.schema_version,
                    }
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("worker 健康检查返回的不是 JSON 对象")
        return payload

    def _discard_process(self) -> None:
        with self._lock:
            process = self._process
            self._process = None
            self._port = None
        if process is not None and process.poll() is None:
            self._terminate_process(process)

    def _terminate_process(self, process: ProcessHandle) -> None:
        try:
            process.terminate()
            process.wait(_PROCESS_EXIT_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(_PROCESS_EXIT_TIMEOUT_SECONDS)
        except OSError:
            logger.debug("结束 worker 进程时它已经退出")

    def _reader_join(self) -> None:
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(0.2)


def _default_fatal_message(category: str | None) -> str:
    if category == "database":
        return "数据库迁移或版本检查失败，worker 已停止。"
    if category == "config":
        return "配置或身份文件有问题，worker 已停止。"
    return "worker 遇到不可恢复错误，已停止。"


def _worker_state(value: object) -> WorkerState:
    if value == "starting":
        return "starting"
    if value == "ready":
        return "ready"
    if value == "restarting":
        return "restarting"
    if value == "stopped":
        return "stopped"
    return "failed"


def _backoff_delay(crashes: int) -> float:
    """第 n 次连续崩溃后的等待：1、2、4…秒，封顶 30 秒。"""
    return min(_BACKOFF_BASE_SECONDS * (2 ** (crashes - 1)), _BACKOFF_CAP_SECONDS)
