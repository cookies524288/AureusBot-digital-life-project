"""新壳浏览器测试共用的独立 Chromium 控制代码，不提供旧壳页面。"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path
from socket import socket
from threading import Thread
from time import monotonic, sleep

import pytest
import uvicorn
from websockets.sync.client import ClientConnection


def start_browser_server_thread(server: uvicorn.Server, listener: socket) -> Thread:
    """启动合成浏览器服务线程，调用方负责等待就绪并关闭。"""

    def serve() -> None:
        if sys.platform == "win32":
            # Proactor closes its listener on WinError 64 from an interrupted accept.
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(server.serve(sockets=[listener]))
        else:
            server.run(sockets=[listener])

    thread = Thread(target=serve, daemon=True)
    thread.start()
    return thread


class Browser:
    def __init__(self, socket: ClientConnection, origin: str) -> None:
        self.socket = socket
        self.origin = origin
        self.serial = 0

    def command(self, method: str, **params: object) -> dict:
        self.serial += 1
        self.socket.send(json.dumps({"id": self.serial, "method": method, "params": params}))
        while True:
            result = json.loads(self.socket.recv(timeout=15))
            if result.get("id") == self.serial:
                assert "error" not in result, result
                return result["result"]

    def evaluate(self, expression: str) -> object:
        result = self.command(
            "Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True
        )
        assert "exceptionDetails" not in result, result.get("exceptionDetails")
        return result["result"].get("value")


def _chrome() -> str:
    for executable in ("google-chrome", "chromium", "chrome", "msedge"):
        if path := shutil.which(executable):
            return path
    for env, filename in (
        ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
        ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
    ):
        if parent := os.environ.get(env):
            path = Path(parent) / filename
            if path.is_file():
                return str(path)
    pytest.skip("浏览器验收需要 Chrome、Chromium 或 Edge")


def _debug_port(profile: Path, process: subprocess.Popen[bytes]) -> int:
    """Share one startup deadline across file creation and Windows exclusive writes."""
    port_file = profile / "DevToolsActivePort"
    deadline = monotonic() + 10
    locked: PermissionError | None = None
    while True:
        code = process.poll()
        if code is not None:
            raise AssertionError(
                f"Chromium exited with code {code} before the debug port was ready"
            )
        remaining = deadline - monotonic()
        if remaining <= 0:
            message = "Chromium still running after 10 seconds without a readable debug port"
            if locked is not None:
                locked.add_note(message)
                raise locked
            raise AssertionError(message)
        try:
            contents = port_file.read_text(encoding="utf-8")
        except FileNotFoundError as error:
            if error.filename != str(port_file):
                raise
            contents = ""
        except PermissionError as error:
            if error.filename != str(port_file):
                raise
            locked = error
            sleep(min(remaining, 0.02))
            continue
        if not contents:
            locked = None
            sleep(min(remaining, 0.05))
            continue
        first = contents.splitlines()[0]
        if first.isascii() and first.isdecimal() and len(first) <= 5:
            port = int(first)
            if 1 <= port <= 65535:
                return port
        raise ValueError("Chromium published an invalid debug port")


def _debug_socket(profile: Path, process: subprocess.Popen[bytes]) -> str:
    port = _debug_port(profile, process)
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/json/list")
        return next(
            tab["webSocketDebuggerUrl"]
            for tab in json.load(connection.getresponse())
            if tab["type"] == "page"
        )
    finally:
        connection.close()
