"""插件后端宿主：发现、生命周期、能力中介和审计（D275–D277）。"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

from semantic_version import Version

from aureus import __version__
from aureus.common import Clock, SystemClock
from aureus.common.plugin_manifest import (
    BUILTIN_PLUGIN_IDS,
    BUILTIN_PLUGINS_DIR,
    PLUGIN_ID_PATTERN,
    inspect_plugin,
)
from aureus.common.plugin_scope import CapabilityName, PluginPermissions
from aureus.common.plugin_state import PluginStateFile
from aureus.plugins.errors import (
    PluginBackendError,
    PluginCapabilityError,
    PluginPermissionDenied,
)
from aureus.plugins.http import PluginHttpClient
from aureus.plugins.model import ModelCaller, PluginModelBridge
from aureus.plugins.runtime import (
    DEFAULT_CALLBACK_TIMEOUT_SECONDS,
    DEFAULT_DEACTIVATE_TIMEOUT_SECONDS,
    DEFAULT_STARTUP_TIMEOUT_SECONDS,
    LocalPluginRuntime,
    PluginBackendSpec,
    SubprocessPluginRuntime,
)
from aureus.plugins.schedule import PluginScheduler
from aureus.plugins.sdk import CapabilityCaller
from aureus.plugins.storage import PluginStorage

logger = logging.getLogger(__name__)

DEFAULT_RESTART_LIMIT = 2
DEFAULT_RESTART_BACKOFF_SECONDS = 1.0
MAX_RESTART_BACKOFF_SECONDS = 30.0


@dataclass(frozen=True, slots=True, kw_only=True)
class PluginTimeouts:
    """Set lifecycle timeouts in seconds for both local and subprocess runtimes."""

    startup: float = DEFAULT_STARTUP_TIMEOUT_SECONDS
    callback: float = DEFAULT_CALLBACK_TIMEOUT_SECONDS
    deactivate: float = DEFAULT_DEACTIVATE_TIMEOUT_SECONDS


@dataclass(frozen=True, slots=True, kw_only=True)
class PluginRestartPolicy:
    """Bound automatic restarts after consecutive user plugin failures."""

    limit: int = DEFAULT_RESTART_LIMIT
    backoff_seconds: float = DEFAULT_RESTART_BACKOFF_SECONDS
    max_backoff_seconds: float = MAX_RESTART_BACKOFF_SECONDS

    def __post_init__(self) -> None:
        if self.limit < 0:
            raise ValueError("插件重启次数不能为负数。")
        if self.backoff_seconds <= 0 or self.max_backoff_seconds <= 0:
            raise ValueError("插件重启退避必须大于 0。")

    def delay_seconds(self, failures: int) -> float:
        """Double the initial delay after each additional failure until the cap."""
        return min(self.backoff_seconds * (2 ** max(0, failures - 1)), self.max_backoff_seconds)


@dataclass(frozen=True)
class PluginBackendStatus:
    """给测试和日志使用的插件后端状态。"""

    plugin_id: str
    source: str
    state: str
    error: str | None
    restarts: int
    pid: int | None
    manifest_version: str
    package_sha256: str


@dataclass
class _PluginRecord:
    spec: PluginBackendSpec
    runtime: LocalPluginRuntime | SubprocessPluginRuntime
    storage: PluginStorage
    caller: _HostCaller
    state: str = "starting"
    error: str | None = None
    restarts: int = 0
    failures: int = 0
    manual_disabled: bool = False


def _report_catalog_result(job: Future[object]) -> None:
    if not job.cancelled() and (error := job.exception()) is not None:
        logger.warning("公共梗库自动更新失败：%s", error)


class _HostCaller(CapabilityCaller):
    """One caller per runtime binds capabilities and delayed work to the same activation."""

    def __init__(self, host: PluginBackendHost, plugin_id: str) -> None:
        self._host = host
        self.plugin_id = plugin_id

    def call(self, method: str, params: dict[str, Any]) -> Any:
        return self._host._handle_capability(self, method, params)


class PluginBackendHost:
    """管理所有插件后端；能力调用必须经过这里。"""

    def __init__(
        self,
        paths: Any,
        gateway: Any | None,
        *,
        clock: Clock | None = None,
        builtin_dir: Path = BUILTIN_PLUGINS_DIR,
        builtin_ids: frozenset[str] = BUILTIN_PLUGIN_IDS,
        plugins_dir: Path | None = None,
        plugin_data_dir: Path | None = None,
        model_caller: ModelCaller | None = None,
        http_transport: Any | None = None,
        timeouts: PluginTimeouts = PluginTimeouts(),
        restart_policy: PluginRestartPolicy = PluginRestartPolicy(),
    ) -> None:
        self._clock = clock or SystemClock()
        self._builtin_dir = builtin_dir
        self._builtin_ids = builtin_ids
        self._plugins_dir = plugins_dir or paths.plugins_dir
        self._plugin_data_dir = plugin_data_dir or paths.plugin_data_dir
        self._model = PluginModelBridge(gateway, model_caller=model_caller)
        self._http = PluginHttpClient(transport=http_transport)
        self._scheduler = PluginScheduler[tuple[_HostCaller, str]]()
        self._catalog_refresh: Callable[[], object] | None = None
        self._catalog_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="meme-catalog")
        self._catalog_job: Future[object] | None = None
        self._timeouts = timeouts
        self._restart_policy = restart_policy
        self._records: dict[str, _PluginRecord] = {}
        self._lock = threading.RLock()
        self._lifecycle = threading.RLock()
        self._startup_complete = threading.Event()
        self._disabled_during_startup: set[str] = set()
        self._startup_thread: threading.Thread | None = None
        self._running = False
        self._closed = False

    def bind_catalog_refresh(self, refresh: Callable[[], object]) -> None:
        """在启动插件前绑定维护者授权的词库同步能力。"""
        self._catalog_refresh = refresh

    def bind_core_loop(self, loop: Any) -> None:
        """登记 worker 核心循环，供 model 能力回到核心。"""
        self._model.bind_loop(loop)

    def start(self) -> None:
        """启动调度器，并在后台加载内置和已确认启用的用户插件后端。"""
        with self._lock:
            if self._running or self._closed:
                return
            self._running = True
        self._scheduler.start(self._on_schedule_callback)
        self._startup_thread = threading.Thread(
            target=self._load_initial_plugins,
            name="aureus-plugin-startup",
            daemon=True,
        )
        self._startup_thread.start()

    def close(self) -> None:
        """停止所有插件和调度器；可重复调用。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._running = False
        self._scheduler.stop()
        startup_thread = self._startup_thread
        if startup_thread is not None and startup_thread is not threading.current_thread():
            startup_thread.join(timeout=1.0)
        with self._lifecycle:
            for record in list(self._records.values()):
                self._stop_record_locked(record)
        self._catalog_pool.shutdown(wait=True, cancel_futures=True)
        self._http.close()

    @contextmanager
    def state_change(self) -> Iterator[None]:
        """Serialize a controller's authorization write and host action with activation."""
        with self._lifecycle:
            yield

    def enable(self, plugin_id: str) -> bool:
        """插件被确认/启用后启动后端；找不到合法包时返回 False。"""
        with self._lifecycle:
            if not self._running or self._closed:
                return False
            spec = self._spec_for(plugin_id)
            if spec is None:
                return False
            record = self._records.get(plugin_id)
            if record is not None:
                record.manual_disabled = False
                record.failures = 0
            self._start_spec(spec, reset_failures=True)
            return True

    def ensure_plugin(self, plugin_id: str) -> bool:
        """显式打开 UI 时补启动后端；已运行则不动。"""
        with self._lifecycle:
            record = self._records.get(plugin_id)
            if record is not None and record.state in {"starting", "running"}:
                return True
        return self.enable(plugin_id)

    def disable(self, plugin_id: str) -> None:
        """停止插件后端并取消它的定时任务。"""
        with self._lifecycle:
            # Marketplace removal and updates stop the host before changing the files.
            if not self._startup_complete.is_set():
                self._disabled_during_startup.add(plugin_id)
            record = self._records.get(plugin_id)
            if record is None:
                return
            record.manual_disabled = True
            self._stop_record_locked(record)

    def uninstall(self, plugin_id: str) -> None:
        """停止插件并清理它的数据命名空间；插件包由市场/卸载流程处理。"""
        self.disable(plugin_id)
        if plugin_id not in self._builtin_ids:
            try:
                PluginStateFile(self._plugins_dir, self._clock).remove(plugin_id)
            except (OSError, ValueError) as error:
                logger.warning("插件授权记录清理失败 plugin_id=%s reason=%s", plugin_id, error)
        storage = PluginStorage(self._plugin_data_dir, plugin_id)
        storage.remove_namespace()
        with self._lock:
            self._records.pop(plugin_id, None)

    def status(self) -> list[PluginBackendStatus]:
        """返回当前已知后端状态。"""
        with self._lock:
            return [self._status_of(record) for record in self._records.values()]

    def status_for(self, plugin_id: str) -> PluginBackendStatus | None:
        """返回单个插件状态。"""
        with self._lock:
            record = self._records.get(plugin_id)
            return None if record is None else self._status_of(record)

    def wait_until_settled(self, timeout: float = 10.0) -> bool:
        """等待启动/重启结束；测试和启动诊断用。"""
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            if self._startup_complete.is_set():
                with self._lock:
                    pending = any(
                        record.state in {"starting", "restarting"}
                        for record in self._records.values()
                    )
                if not pending:
                    return True
            sleep(0.02)
        return False

    def _load_initial_plugins(self) -> None:
        try:
            for spec in self._discover_specs():
                with self._lifecycle:
                    plugin_id = spec.plugin_id
                    if plugin_id in self._disabled_during_startup or plugin_id in self._records:
                        continue
                    if spec.source == "user" and self._spec_for(plugin_id) != spec:
                        continue
                    self._start_spec(spec)
        finally:
            with self._lifecycle:
                self._disabled_during_startup.clear()
                self._startup_complete.set()

    def _discover_specs(self) -> list[PluginBackendSpec]:
        specs: list[PluginBackendSpec] = []
        for plugin_id in sorted(self._builtin_ids):
            try:
                spec = self._spec_from_path(
                    self._builtin_dir / plugin_id,
                    source="builtin",
                    expected_digest=None,
                )
            except (OSError, ValueError) as error:
                logger.warning("内置插件后端不可用 plugin_id=%s reason=%s", plugin_id, error)
                continue
            if spec is not None:
                specs.append(spec)

        try:
            states = PluginStateFile(self._plugins_dir, self._clock).read()
        except (OSError, ValueError) as error:
            logger.warning("插件状态文件读取失败，用户后端不会启动：%s", error)
            return specs
        try:
            candidates = sorted(self._plugins_dir.iterdir())
        except FileNotFoundError:
            return specs
        except OSError as error:
            logger.warning("用户插件目录读取失败，用户后端不会启动：%s", error)
            return specs
        for path in candidates:
            if (
                not path.is_dir()
                or path.name in self._builtin_ids
                or re.fullmatch(PLUGIN_ID_PATTERN, path.name) is None
            ):
                continue
            state = states.get(path.name)
            if state is None or not state.enabled:
                continue
            try:
                spec = self._spec_from_path(
                    path,
                    source="user",
                    expected_digest=state.package_sha256,
                    expected_version=state.manifest_version,
                )
            except (OSError, ValueError) as error:
                logger.warning("用户插件后端不可用 plugin_id=%s reason=%s", path.name, error)
                continue
            if spec is not None:
                specs.append(spec)
        return specs

    def _spec_for(self, plugin_id: str) -> PluginBackendSpec | None:
        if plugin_id in self._builtin_ids:
            try:
                return self._spec_from_path(
                    self._builtin_dir / plugin_id,
                    source="builtin",
                    expected_digest=None,
                )
            except (OSError, ValueError):
                return None
        try:
            state = PluginStateFile(self._plugins_dir, self._clock).read().get(plugin_id)
        except (OSError, ValueError):
            return None
        if state is None or not state.enabled:
            return None
        try:
            return self._spec_from_path(
                self._plugins_dir / plugin_id,
                source="user",
                expected_digest=state.package_sha256,
                expected_version=state.manifest_version,
            )
        except (OSError, ValueError):
            return None

    def _spec_from_path(
        self,
        path: Path,
        *,
        source: str,
        expected_digest: str | None,
        expected_version: str | None = None,
    ) -> PluginBackendSpec | None:
        if not path.is_dir():
            return None
        manifest, compatible, digest = inspect_plugin(path, Version(__version__))
        if not compatible:
            raise ValueError("插件与当前 Aureus 版本不兼容。")
        if manifest.backend is None:
            return None
        if expected_digest is not None and digest != expected_digest:
            raise ValueError("插件包已变化，必须先重新确认。")
        if expected_version is not None and manifest.version != expected_version:
            raise ValueError("插件版本已变化，必须先重新确认。")
        permissions = PluginPermissions.parse(manifest.backend.permissions)
        return PluginBackendSpec(
            plugin_id=manifest.id,
            source=source,
            path=path,
            entry=manifest.backend.entry,
            permissions=permissions,
            manifest_version=manifest.version,
            package_sha256=digest,
        )

    def _start_spec(self, spec: PluginBackendSpec, *, reset_failures: bool = False) -> None:
        with self._lifecycle:
            if not self._running or self._closed:
                return
            existing = self._records.get(spec.plugin_id)
            if existing is not None:
                if existing.spec.package_sha256 == spec.package_sha256 and existing.state in {
                    "starting",
                    "running",
                }:
                    return
                self._stop_record_locked(existing)
            storage = PluginStorage(self._plugin_data_dir, spec.plugin_id)
            caller = _HostCaller(self, spec.plugin_id)
            if spec.source == "builtin":
                runtime: LocalPluginRuntime | SubprocessPluginRuntime = LocalPluginRuntime(
                    spec,
                    caller,
                    startup_timeout=self._timeouts.startup,
                    callback_timeout=self._timeouts.callback,
                    deactivate_timeout=self._timeouts.deactivate,
                )
            else:
                runtime = SubprocessPluginRuntime(
                    spec,
                    caller.call,
                    on_failure=lambda error: self._record_failure(caller, error),
                    startup_timeout=self._timeouts.startup,
                    callback_timeout=self._timeouts.callback,
                    deactivate_timeout=self._timeouts.deactivate,
                )
            record = _PluginRecord(
                spec=spec,
                runtime=runtime,
                storage=storage,
                caller=caller,
                failures=0 if reset_failures else (existing.failures if existing else 0),
                restarts=0 if reset_failures else (existing.restarts if existing else 0),
            )
            self._records[spec.plugin_id] = record
            try:
                runtime.start()
            except BaseException as error:
                record.state = "failed"
                record.error = str(error)
                logger.warning(
                    "插件后端启动失败 plugin_id=%s source=%s error_type=%s reason=%s",
                    spec.plugin_id,
                    spec.source,
                    type(error).__name__,
                    error,
                )
                self._schedule_restart_locked(record)
            else:
                if not self._running or self._closed:
                    record.state = "stopping"
                    runtime.stop()
                    record.state = "stopped"
                    return
                record.state = "running"
                record.error = None
                logger.info(
                    "插件后端已启动 plugin_id=%s source=%s version=%s",
                    spec.plugin_id,
                    spec.source,
                    spec.manifest_version,
                )

    def _stop_record_locked(self, record: _PluginRecord) -> None:
        if record.state == "stopped":
            return
        with self._lock:
            record.state = "stopping"
            self._scheduler.cancel_plugin(record.spec.plugin_id)
        try:
            record.runtime.stop()
        except BaseException as error:
            logger.warning(
                "插件后端停止失败 plugin_id=%s error_type=%s reason=%s",
                record.spec.plugin_id,
                type(error).__name__,
                error,
            )
        record.state = "stopped"
        record.error = None
        logger.info("插件后端已停止 plugin_id=%s", record.spec.plugin_id)

    def _record_failure(self, caller: _HostCaller, error: BaseException) -> None:
        plugin_id = caller.plugin_id
        with self._lifecycle:
            record = self._records.get(plugin_id)
            if record is None or record.caller is not caller or record.manual_disabled:
                return
            if record.state not in {"starting", "running"}:
                return
            record.state = "failed"
            record.error = str(error)
            logger.warning(
                "插件后端异常 plugin_id=%s error_type=%s reason=%s",
                plugin_id,
                type(error).__name__,
                error,
            )
            self._schedule_restart_locked(record)

    def _schedule_restart_locked(self, record: _PluginRecord) -> None:
        if not self._running or self._closed or record.manual_disabled:
            return
        if record.spec.source != "user":
            return
        record.failures += 1
        if record.failures > self._restart_policy.limit:
            record.state = "failed"
            logger.error(
                "插件后端连续失败，停止自动重启 plugin_id=%s failures=%s",
                record.spec.plugin_id,
                record.failures,
            )
            return
        record.state = "restarting"
        record.restarts += 1
        delay = self._restart_policy.delay_seconds(record.failures)
        thread = threading.Thread(
            target=self._restart_after,
            args=(record.caller, delay),
            name=f"aureus-plugin-restart-{record.spec.plugin_id}",
            daemon=True,
        )
        thread.start()
        logger.info(
            "插件后端将在 %.2f 秒后重启 plugin_id=%s attempt=%s",
            delay,
            record.spec.plugin_id,
            record.failures,
        )

    def _restart_after(self, caller: _HostCaller, delay: float) -> None:
        sleep(delay)
        plugin_id = caller.plugin_id
        with self._lifecycle:
            record = self._records.get(plugin_id)
            if (
                record is None
                or record.caller is not caller
                or not self._running
                or self._closed
                or record.manual_disabled
                or record.state != "restarting"
            ):
                return
            try:
                spec = self._spec_for(plugin_id)
            except (OSError, ValueError) as error:
                record.state = "failed"
                record.error = str(error)
                return
            if spec is None:
                record.state = "stopped"
                return
            self._start_spec(spec)

    def _on_schedule_callback(self, plugin_id: str, scheduled: tuple[_HostCaller, str]) -> None:
        caller, token = scheduled
        with self._lock:
            record = self._records.get(plugin_id)
            if (
                record is None
                or record.caller is not caller
                or record.state not in {"starting", "running"}
            ):
                return
            runtime = record.runtime
        try:
            runtime.invoke_callback(token)
        except BaseException as error:
            self._record_failure(caller, error)

    def _handle_capability(
        self,
        caller: _HostCaller,
        method: str,
        params: dict[str, Any],
    ) -> Any:
        plugin_id = caller.plugin_id
        with self._lock:
            record = self._records.get(plugin_id)
            if (
                record is None
                or record.caller is not caller
                or record.state not in {"starting", "running", "stopping"}
            ):
                raise PluginBackendError(f"插件 {plugin_id} 的后端没有运行。")
            permissions = record.spec.permissions
            storage = record.storage
        if not isinstance(method, str) or not isinstance(params, dict):
            raise PluginCapabilityError("插件能力调用格式无效。")
        prefix = method.split(".", 1)[0]
        try:
            if prefix == "storage":
                _require(permissions, "storage", plugin_id)
                result = _storage_call(storage, method, params)
            elif prefix == "schedule":
                _require(permissions, "schedule", plugin_id)
                with self._lock:
                    if self._records.get(plugin_id) is not record or (
                        method == "schedule.register"
                        and record.state not in {"starting", "running"}
                    ):
                        raise PluginBackendError(f"插件 {plugin_id} 的后端没有运行。")
                    result = self._schedule_call(caller, method, params)
            elif method == "meme-catalog.refresh_if_due":
                _require(permissions, "meme-catalog", plugin_id)
                if record.spec.source != "builtin" or plugin_id != "meme-wiki":
                    raise PluginPermissionDenied("只有官方梗百科插件能更新公共镜像。")
                with self._lock:
                    if self._closed or self._catalog_refresh is None:
                        return None
                    if self._catalog_job is None or self._catalog_job.done():
                        self._catalog_job = self._catalog_pool.submit(self._catalog_refresh)
                        self._catalog_job.add_done_callback(_report_catalog_result)
                result = None
            elif prefix == "http":
                _require(permissions, "http", plugin_id)
                result = self._http_call(plugin_id, permissions, method, params)
            elif prefix == "model":
                _require(permissions, "model", plugin_id)
                result = self._model_call(method, params)
            else:
                raise PluginCapabilityError(f"未知插件能力：{method}")
        except BaseException as error:
            logger.warning(
                "插件能力被拒绝或失败 plugin_id=%s capability=%s error_type=%s reason=%s",
                plugin_id,
                method,
                type(error).__name__,
                error,
            )
            raise
        logger.info(
            "插件能力调用 plugin_id=%s capability=%s outcome=allowed",
            plugin_id,
            method,
        )
        return result

    def _schedule_call(
        self,
        caller: _HostCaller,
        method: str,
        params: dict[str, Any],
    ) -> Any:
        plugin_id = caller.plugin_id
        if method == "schedule.register":
            token = params.get("token")
            delay = params.get("delay_seconds")
            interval = params.get("interval_seconds")
            name = params.get("name", "")
            if not isinstance(token, str) or not token or not isinstance(delay, (int, float)):
                raise PluginCapabilityError("定时任务参数无效。")
            if interval is not None and not isinstance(interval, (int, float)):
                raise PluginCapabilityError("定时任务周期无效。")
            if not isinstance(name, str):
                raise PluginCapabilityError("定时任务名称无效。")
            return self._scheduler.register(
                plugin_id,
                (caller, token),
                delay_seconds=float(delay),
                interval_seconds=None if interval is None else float(interval),
                name=name,
            )
        if method == "schedule.cancel":
            handle = params.get("handle")
            if not isinstance(handle, str):
                raise PluginCapabilityError("定时任务句柄无效。")
            return self._scheduler.cancel(handle, plugin_id=plugin_id)
        raise PluginCapabilityError(f"未知 schedule 能力：{method}")

    def _http_call(
        self,
        plugin_id: str,
        permissions: PluginPermissions,
        method: str,
        params: dict[str, Any],
    ) -> Any:
        if method != "http.request":
            raise PluginCapabilityError(f"未知 http 能力：{method}")
        url = params.get("url")
        request_method = params.get("method")
        headers = params.get("headers")
        content = params.get("content")
        json_body = params.get("json")
        if not isinstance(url, str) or not isinstance(request_method, str):
            raise PluginCapabilityError("HTTP 请求参数无效。")
        if headers is not None and not isinstance(headers, dict):
            raise PluginCapabilityError("HTTP 请求头必须是对象。")
        if content is not None and not isinstance(content, (str, bytes)):
            raise PluginCapabilityError("HTTP 请求正文必须是字符串或字节。")
        result = self._http.request(
            permissions,
            request_method,
            url,
            headers=headers,
            content=content,
            json_body=json_body,
        )
        host = urlsplit(url).hostname or ""
        logger.info(
            "插件 HTTP 完成 plugin_id=%s host=%s status=%s bytes=%s",
            plugin_id,
            host,
            result.get("status"),
            result.get("bytes"),
        )
        return result

    def _model_call(self, method: str, params: dict[str, Any]) -> Any:
        if method != "model.call":
            raise PluginCapabilityError(f"未知 model 能力：{method}")
        organ_id = params.get("organ_id")
        prompt = params.get("prompt")
        system_context = params.get("system_context", "")
        if not isinstance(organ_id, str) or not isinstance(prompt, str):
            raise PluginCapabilityError("模型调用参数无效。")
        if not isinstance(system_context, str):
            raise PluginCapabilityError("模型系统上下文无效。")
        return self._model.call(organ_id, prompt, system_context=system_context)

    def _status_of(self, record: _PluginRecord) -> PluginBackendStatus:
        pid: int | None = None
        if isinstance(record.runtime, SubprocessPluginRuntime):
            pid = record.runtime.pid
        return PluginBackendStatus(
            plugin_id=record.spec.plugin_id,
            source=record.spec.source,
            state=record.state,
            error=record.error,
            restarts=record.restarts,
            pid=pid,
            manifest_version=record.spec.manifest_version,
            package_sha256=record.spec.package_sha256,
        )


def _require(permissions: PluginPermissions, capability: CapabilityName, plugin_id: str) -> None:
    if not permissions.allows(capability):
        raise PluginPermissionDenied(f"插件 {plugin_id} 未声明 {capability} 权限。")


def _storage_call(storage: PluginStorage, method: str, params: dict[str, Any]) -> Any:
    if method == "storage.get":
        key = params.get("key")
        if not isinstance(key, str):
            raise PluginCapabilityError("存储键无效。")
        return storage.get(key)
    if method == "storage.set":
        key = params.get("key")
        if not isinstance(key, str):
            raise PluginCapabilityError("存储键无效。")
        storage.set(key, params.get("value"))
        return None
    if method == "storage.delete":
        key = params.get("key")
        if not isinstance(key, str):
            raise PluginCapabilityError("存储键无效。")
        return storage.delete(key)
    if method == "storage.keys":
        return storage.keys()
    raise PluginCapabilityError(f"未知 storage 能力：{method}")
