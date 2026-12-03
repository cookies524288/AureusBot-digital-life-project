"""新壳浏览器测试共用的独立 Chromium 控制代码，不提供旧壳页面。"""

import json
import os
import shutil
from http.client import HTTPConnection
from pathlib import Path
from time import monotonic, sleep

import pytest
from websockets.sync.client import ClientConnection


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


def _debug_socket(profile: Path) -> str:
    port_file = profile / "DevToolsActivePort"
    deadline = monotonic() + 10
    while not port_file.exists():
        assert monotonic() < deadline, "独立浏览器未启动调试端口"
        sleep(0.05)
    port = int(port_file.read_text(encoding="utf-8").splitlines()[0])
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
