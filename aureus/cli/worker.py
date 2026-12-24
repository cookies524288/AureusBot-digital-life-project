"""worker 入口：独占核心、数据库、迁移、后台任务和内部 API/WS。"""

import argparse
import asyncio
import base64
import hmac
import ipaddress
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from anyio import CancelScope
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from loguru import logger

from aureus import __version__
from aureus.channels import CHANNEL_NAME, TerminalChannel
from aureus.common import AureusPaths, ConfigError, HomePathError, SystemClock, watch_loop
from aureus.common.async_cleanup import finish_after
from aureus.common.vault import VaultError
from aureus.core.crash_report import mark_crash_task
from aureus.core.migrations import DatabaseVersionError, MigrationError, current_version
from aureus.core.runtime import Core, open_core
from aureus.host.proxy import HOST_TOKEN_HEADER
from aureus.host.supervisor import (
    WORKER_BIND_EXIT_CODE,
    WORKER_CONFIG_EXIT_CODE,
    WORKER_DATABASE_EXIT_CODE,
    WORKER_FATAL_PREFIX,
    WORKER_LISTENING_PREFIX,
    WORKER_RESTART_EXIT_CODE,
)
from aureus.identity import IdentityError
from aureus.web.assemble import open_web
from aureus.web.core_bridge import Bridge, CoreBridge, CoreNotRunning
from aureus.web.runner import LOOPBACK_HOST, WebServer, WebServerError

EXIT_OK = 0
EXIT_UNEXPECTED = 70


class HostTokenMiddleware:
    """只接受 host 带来的内部令牌；浏览器拿不到这个令牌。"""

    def __init__(self, app: Any, *, token: str) -> None:
        self._app = app
        self._token = token.encode("utf-8")

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Any,
        send: Any,
    ) -> None:
        """校验 host 令牌，通过后交给原应用。"""
        if scope["type"] in {"http", "websocket"}:
            supplied = b""
            for name, value in scope.get("headers", []):
                if name.lower() == HOST_TOKEN_HEADER.lower().encode("ascii"):
                    supplied = value
                    break
            if not supplied or not hmac.compare_digest(supplied, self._token):
                if scope["type"] == "http":
                    response = JSONResponse({"detail": "worker 只接受 host 的内部请求。"}, 403)
                    await response(scope, receive, send)
                else:
                    await send({"type": "websocket.close", "code": 1008, "reason": "拒绝直连"})
                return
            forwarded = b""
            for name, value in scope.get("headers", []):
                if name.lower() == b"x-forwarded-for":
                    forwarded = value
                    break
            if forwarded:
                try:
                    address = ipaddress.ip_address(forwarded.decode("ascii").strip())
                except (UnicodeDecodeError, ValueError):
                    pass
                else:
                    scope["client"] = (str(address), 0)
        await self._app(scope, receive, send)


@dataclass
class _WorkerState:
    """worker 内部健康与退出意图；只在 worker 进程里使用。"""

    ready: bool = False
    started: bool = False
    restart_requested: bool = False
    schema_version: str | None = None


class _SchedulerStatusSource(Protocol):
    """worker 健康接口读取的调度器状态。"""

    @property
    def started(self) -> bool:
        """调度线程是否仍在运行。"""
        ...

    @property
    def error(self) -> BaseException | None:
        """调度线程异常退出时的原始异常。"""
        ...


class _JobCountsSource(Protocol):
    """worker 健康接口读取的任务计数。"""

    def counts(self) -> dict[str, int]:
        """按状态统计任务数。"""
        ...


class _ReadModelStatusSource(Protocol):
    """worker 健康接口读取的读模型状态。"""

    def status(self) -> list[dict[str, object]]:
        """返回不含 payload 的读模型状态。"""
        ...


class _TerminalBridge:
    """把 worker 的终端通道桥到本机 CLI 的 WebSocket。"""

    def __init__(
        self,
        core: Core,
        bridge: Bridge,
        *,
        request_stop: Any,
        request_restart: Any,
    ) -> None:
        self._core = core
        self._bridge = bridge
        self._request_stop = request_stop
        self._request_restart = request_restart
        self._active = False

    async def serve(self, socket: WebSocket) -> None:
        """一次只服务一个本机终端，重复连接明确拒绝。"""
        if self._active:
            await socket.close(code=1008, reason="已有终端连接。")
            return
        self._active = True
        loop = asyncio.get_running_loop()
        output: asyncio.Queue[str] = asyncio.Queue()

        def write_line(line: str) -> None:
            if self._active:
                loop.call_soon_threadsafe(output.put_nowait, line)

        channel = TerminalChannel(
            self._core.heartbeat,
            read_line=lambda: "",
            write_line=write_line,
            close_on_interrupt=False,
            request_restart=self._request_restart,
            request_stop=self._request_stop,
        )
        heartbeat = self._core.heartbeat
        attached = False

        def attach() -> None:
            nonlocal attached
            heartbeat.attach_channel(CHANNEL_NAME, channel.show)
            attached = True
            if heartbeat.downtime is not None:
                write_line(f"{heartbeat.bot_pronoun}醒来了。{heartbeat.downtime.describe()}")
            channel.handle_line("/help")

        def detach() -> None:
            if attached:
                heartbeat.detach_channel(CHANNEL_NAME)

        async def send_output() -> None:
            while True:
                line = await output.get()
                await socket.send_text(line)

        try:
            await socket.accept()
            await self._bridge.run(attach, name="terminal.attach")
            sender = asyncio.create_task(send_output(), name="aureus-worker-terminal-output")
            try:
                while True:
                    line = await socket.receive_text()
                    await self._bridge.run(
                        lambda current_line=line: channel.handle_line(current_line),
                        name="terminal.line",
                    )
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
        except WebSocketDisconnect:
            pass
        finally:
            try:
                with CancelScope(shield=True), suppress(CoreNotRunning):
                    await self._bridge.run(detach, name="terminal.detach")
            finally:
                self._active = False


def _scheduler_state(scheduler: _SchedulerStatusSource | None, *, enabled: bool) -> str:
    if scheduler is None:
        return "missing" if enabled else "disabled"
    if scheduler.error is not None:
        return "failed"
    return "ready" if scheduler.started else "stopped"


def _queue_summary(jobs: _JobCountsSource | None) -> dict[str, int]:
    counts = jobs.counts() if jobs is not None else {}
    queued = counts.get("queued", 0)
    running = counts.get("running", 0)
    return {
        "length": queued + running,
        "queued": queued,
        "running": running,
        "failed": counts.get("failed", 0),
        "succeeded": counts.get("succeeded", 0),
        "cancelled": counts.get("cancelled", 0),
    }


def _read_model_summary(read_models: _ReadModelStatusSource | None) -> dict[str, object]:
    items = read_models.status() if read_models is not None else []
    built = [str(item["built_at"]) for item in items if item.get("built_at")]
    return {
        "count": len(items),
        "built_at": max(built) if built else None,
        "stale": any(bool(item.get("stale")) for item in items),
        "failed": sum(1 for item in items if item.get("status") == "failed"),
        "items": [
            {
                "name": item.get("name"),
                "status": item.get("status"),
                "built_at": item.get("built_at"),
                "stale": item.get("stale"),
            }
            for item in items
        ],
    }


def _health_payload(
    state: _WorkerState,
    *,
    scheduler: _SchedulerStatusSource | None,
    scheduler_enabled: bool,
    jobs: _JobCountsSource | None,
    read_models: _ReadModelStatusSource | None,
) -> JSONResponse:
    scheduler_state = _scheduler_state(scheduler, enabled=scheduler_enabled)
    if scheduler_state == "failed":
        worker_state = "failed"
        error = "后台调度器异常退出。"
    elif state.ready and scheduler_state in ("ready", "disabled"):
        worker_state = "ready"
        error = None
    else:
        worker_state = "starting"
        error = None
    payload = {
        "status": worker_state,
        "role": "worker",
        "state": worker_state,
        "version": __version__,
        "schema_version": state.schema_version,
        "scheduler": scheduler_state,
        "worker": worker_state,
        "error": error,
        "queue": _queue_summary(jobs),
        "read_models": _read_model_summary(read_models),
    }
    return JSONResponse(payload, status_code=200 if worker_state == "ready" else 503)


def _install_worker_routes(
    app: FastAPI,
    *,
    state: _WorkerState,
    core: Core,
    request_stop: Any,
    request_restart: Any,
    terminal: _TerminalBridge,
    bridge: Bridge,
) -> None:
    @app.get("/api/health")
    async def health() -> JSONResponse:
        scheduler_enabled = core.settings.runtime.background.enabled
        try:
            return await asyncio.to_thread(
                _health_payload,
                state,
                scheduler=core.background,
                scheduler_enabled=scheduler_enabled,
                jobs=core.background.jobs if core.background is not None else None,
                read_models=core.read_models,
            )
        except (OSError, sqlite3.Error) as error:
            logger.warning(
                "worker 健康状态读取失败 role=worker error_type={}",
                type(error).__name__,
            )
            return JSONResponse(
                {
                    "status": "failed",
                    "role": "worker",
                    "state": "failed",
                    "version": __version__,
                    "schema_version": state.schema_version,
                    "scheduler": _scheduler_state(core.background, enabled=scheduler_enabled),
                    "worker": "failed",
                    "error": "后台状态暂时无法读取。",
                    "queue": None,
                    "read_models": None,
                },
                status_code=503,
            )

    @app.post("/control/shutdown")
    async def shutdown() -> dict[str, bool]:
        await bridge.run(request_stop, name="worker.shutdown")
        return {"ok": True}

    @app.post("/control/restart")
    async def restart() -> dict[str, bool]:
        await bridge.run(request_restart, name="worker.restart")
        return {"ok": True}

    @app.websocket("/ws/terminal")
    async def terminal_socket(socket: WebSocket) -> None:
        await terminal.serve(socket)


def _emit_fatal(category: str, message: str, *, token: str) -> None:
    clean = message.replace(token, "***") if token else message
    payload = json.dumps(
        {"category": category, "message": clean},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    print(f"{WORKER_FATAL_PREFIX}{base64.b64encode(payload).decode('ascii')}", flush=True)


async def _open_terminal(
    terminal_url: str,
    token: str,
) -> asyncio.subprocess.Process:
    environment = os.environ.copy()
    environment["AUREUS_TERMINAL_TOKEN"] = token
    creation_flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if sys.platform == "win32" else 0
    python = Path(sys.executable).with_name("python.exe")
    executable = python if python.is_file() else Path(sys.executable)
    return await asyncio.create_subprocess_exec(
        str(executable),
        "-X",
        "utf8",
        "-u",
        "-m",
        "aureus.cli.host",
        "--attach-terminal",
        terminal_url,
        env=environment,
        creationflags=creation_flags,
    )


async def _serve_worker(
    core: Core,
    web: WebServer,
    state: _WorkerState,
) -> None:
    loop = asyncio.get_running_loop()
    web.bind_core_loop(loop)
    plugin_backends = getattr(core, "plugin_backends", None)
    if plugin_backends is not None:
        plugin_backends.bind_core_loop(loop)
        try:
            plugin_backends.start()
        except Exception:
            logger.exception("插件后端宿主启动失败，worker 继续运行")
    heartbeat = core.heartbeat
    web.set_crash_handler(lambda _error: heartbeat.request_stop())
    with watch_loop(
        asyncio.get_running_loop(),
        name="worker",
        stall_seconds=core.settings.runtime.web.loop_stall_log_seconds,
    ):

        def mark_ready() -> None:
            state.ready = True

        async def stop_web() -> None:
            if not await asyncio.to_thread(web.stop):
                raise RuntimeError("worker 内部网页线程没有按时退出")

        async with (
            finish_after(heartbeat.finalize_shutdown),
            core.qq or nullcontext(),
            finish_after(stop_web),
        ):
            web.start()
            print(f"{WORKER_LISTENING_PREFIX}{web.port}", flush=True)
            beating = asyncio.create_task(
                heartbeat.run(finalize=False, on_started=mark_ready), name="aureus-heartbeat"
            )
            # Runtime error classification starts before recovery makes the worker ready.
            state.started = True
            try:
                await beating
            except asyncio.CancelledError:
                raise
            except BaseException as error:
                mark_crash_task(error, "aureus-heartbeat")
                raise
            finally:
                state.ready = False
            if web.error is not None:
                raise web.error


def _run_worker(args: argparse.Namespace, token: str, *, state: _WorkerState | None = None) -> int:
    paths = AureusPaths(Path(args.home).resolve())
    state = _WorkerState() if state is None else state
    clock = SystemClock()

    def request_stop() -> None:
        logger.info("worker 收到正常停止请求 role=worker")
        core_holder[0].heartbeat.request_stop()

    def request_restart() -> None:
        logger.info("worker 收到重启请求 role=worker")
        state.restart_requested = True
        request_stop()

    core_holder: list[Core] = []
    with open_core(
        paths,
        fake_organs=args.fake,
        qq_test_group=args.qq_test_group,
        to_console=False,
    ) as core:
        core_holder.append(core)
        state.schema_version = current_version(paths)
        logger.info(
            "worker 启动 role=worker version={} schema_version={}",
            __version__,
            state.schema_version,
        )

        async def open_terminal() -> None:
            await _open_terminal(f"ws://{LOOPBACK_HOST}:{args.port}/ws/terminal", token)

        bridge = CoreBridge()
        with open_web(
            core,
            clock,
            open_terminal=open_terminal,
            bridge=bridge,
            request_restart=request_restart,
            request_shutdown=request_stop,
            listen_host=LOOPBACK_HOST,
            listen_port=args.port,
            publish_address=False,
            serve_static=False,
            force_enabled=True,
        ) as web:
            if web is None:
                raise ConfigError("worker 没有组装出内部网页服务。")
            terminal = _TerminalBridge(
                core,
                bridge,
                request_stop=request_stop,
                request_restart=request_restart,
            )
            _install_worker_routes(
                web.app,
                state=state,
                core=core,
                request_stop=request_stop,
                request_restart=request_restart,
                terminal=terminal,
                bridge=bridge,
            )
            web.app.add_middleware(HostTokenMiddleware, token=token)
            asyncio.run(_serve_worker(core, web, state))

        logger.info(
            "worker 已关闭 role=worker restart={} schema_version={}",
            state.restart_requested,
            state.schema_version,
        )
    return WORKER_RESTART_EXIT_CODE if state.restart_requested else EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Worker 进程入口；明确退出码供 host 区分可重试和不可恢复错误。"""
    parser = argparse.ArgumentParser(prog="aureus-worker")
    parser.add_argument("--home", required=True)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--fake", action="store_true")
    parser.add_argument("--qq-test-group", default=None)
    args = parser.parse_args(argv)
    token = os.environ.get("AUREUS_WORKER_TOKEN", "")
    if not token:
        _emit_fatal("config", "worker 缺少 host 令牌，拒绝启动。", token="")
        return WORKER_CONFIG_EXIT_CODE
    state = _WorkerState()
    try:
        return _run_worker(args, token, state=state)
    except DatabaseVersionError as error:
        _emit_fatal("database", f"数据库版本不兼容，启动已停止：{error}", token=token)
        return WORKER_DATABASE_EXIT_CODE
    except MigrationError as error:
        _emit_fatal("database", f"数据库迁移失败，启动已停止：{error}", token=token)
        return WORKER_DATABASE_EXIT_CODE
    except WebServerError as error:
        _emit_fatal("bind", str(error), token=token)
        return WORKER_BIND_EXIT_CODE
    except (ConfigError, HomePathError, IdentityError, VaultError) as error:
        _emit_fatal("config", str(error), token=token)
        return WORKER_CONFIG_EXIT_CODE
    except OSError as error:
        if not state.started:
            _emit_fatal("config", str(error), token=token)
            return WORKER_CONFIG_EXIT_CODE
        logger.opt(exception=(type(error), error, error.__traceback__)).exception(
            "worker 运行期 I/O 异常退出 role=worker error_type={}", type(error).__name__
        )
        _emit_fatal("runtime", f"worker 异常退出：{type(error).__name__}", token=token)
        return EXIT_UNEXPECTED
    except KeyboardInterrupt:
        return EXIT_OK
    except BaseException as error:
        logger.opt(exception=(type(error), error, error.__traceback__)).exception(
            "worker 异常退出 role=worker error_type={}", type(error).__name__
        )
        _emit_fatal("runtime", f"worker 异常退出：{type(error).__name__}", token=token)
        return EXIT_UNEXPECTED


if __name__ == "__main__":
    raise SystemExit(main())
