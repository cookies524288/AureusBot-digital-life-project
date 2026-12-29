"""host 反向代理：HTTP 流、上传、cookie、状态码和 WebSocket。"""

import hashlib
import json
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aureus.host.app import create_host_app
from aureus.host.config import HostConfig
from aureus.host.supervisor import WorkerHealth, WorkerSupervisor

FAKE_WORKER = Path(__file__).with_name("fake_worker.py")
TOKEN = "synthetic-proxy-token"


@pytest.fixture
def worker(tmp_path: Path) -> Iterator[WorkerSupervisor]:
    (tmp_path / "home").mkdir()
    config = HostConfig(
        public_host="127.0.0.1",
        public_port=28976,
        worker_command=(sys.executable, str(FAKE_WORKER)),
        token=TOKEN,
        startup_timeout=8.0,
    )
    supervisor = WorkerSupervisor(config, home=tmp_path / "home")
    supervisor.start()
    assert supervisor.health.state == "ready"
    try:
        yield supervisor
    finally:
        supervisor.stop(timeout=8)


@pytest.fixture
def client(worker: WorkerSupervisor, tmp_path: Path) -> Iterator[TestClient]:
    static = tmp_path / "static"
    (static / "console" / "assets").mkdir(parents=True)
    (static / "console" / "index.html").write_text("<p>新壳</p>", encoding="utf-8")
    with TestClient(create_host_app(worker, static_root=static)) as host:
        yield host


def test_host_never_proxies_a_legacy_workers_package_files(client: TestClient) -> None:
    assert client.get("/plugins").status_code == 200
    for asset in ("entry.js", "chunk.mjs", "style.css", "entry.json", "backend.py"):
        path = f"/plugins/example/{'a' * 64}/{asset}"
        assert client.get(path).status_code == 404
        assert client.head(path).status_code == 404


def test_host_proxy_http_ws_upload_cookie(client: TestClient) -> None:
    response = client.post(
        "/api/echo?x=1&x=2",
        content="你好，代理".encode(),
        headers={"Cookie": "aureus_session=synthetic", "Origin": "http://testserver"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["method"] == "POST"
    assert payload["query"] == [["x", "1"], ["x", "2"]]
    assert payload["body"] == "你好，代理"
    assert payload["cookie"] == "aureus_session=synthetic"
    assert payload["host"] == "testserver"
    assert payload["origin"] == "http://testserver"
    assert payload["has_internal_token"] is True
    assert TOKEN not in response.text

    cookies = client.get("/api/cookies")
    assert cookies.status_code == 200
    assert cookies.headers.get_list("set-cookie") == [
        "one=1; Path=/; HttpOnly; SameSite=Strict",
        "two=2; Path=/",
    ]
    client.cookies.clear()
    assert client.get("/api/echo").json()["cookie"] is None
    assert client.get("/api/unauthorized").status_code == 401
    assert client.get("/api/error").status_code == 503

    content = b"x" * (2 * 1024 * 1024)
    upload = client.post("/api/upload", content=content)
    assert upload.status_code == 200
    assert upload.json()["size"] == len(content)
    assert upload.json()["sha256"] == hashlib.sha256(content).hexdigest()

    stream = client.get("/api/stream")
    assert stream.status_code == 200
    assert stream.headers["x-stream"] == "yes"
    assert stream.content == b"first\nsecond\nthird\n"

    origin = {"origin": "http://testserver"}
    with client.websocket_connect("/ws?events=1", headers=origin) as socket:
        messages = [f"消息-{index}" for index in range(20)]
        for message in messages:
            socket.send_text(message)
        assert [socket.receive_text() for _ in messages] == [
            f"echo:{message}" for message in messages
        ]
        socket.send_text("close:4001")
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
        assert closed.value.code == 4001

    durations: list[float] = []
    for _ in range(30):
        started = time.perf_counter()
        assert client.get("/api/echo").status_code == 200
        durations.append(time.perf_counter() - started)
    p95 = sorted(durations)[int(len(durations) * 0.95) - 1]
    assert p95 < 0.05

    health = client.get("/api/health")
    assert health.status_code == 200
    metrics = health.json()["proxy"]
    assert metrics["requests"] >= 36
    assert metrics["failures"] >= 1
    assert metrics["max_ms"] >= metrics["average_ms"] >= 0
    assert TOKEN not in health.text


def test_host_proxies_theme_asset_and_preserves_headers(client: TestClient) -> None:
    response = client.get("/themes/synthetic/icon.svg")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/svg+xml"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert response.headers["Cache-Control"] == "private, no-cache"
    assert response.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"


def test_host_proxy_websocket_forwards_browser_origin_and_host(client: TestClient) -> None:
    """浏览器 Host 走 X-Forwarded-Host；上游 Host 保持 worker 自己的地址。"""
    with client.websocket_connect(
        "/ws?headers=1", headers={"origin": "http://testserver"}
    ) as socket:
        payload = json.loads(socket.receive_text())
    assert payload["origin"] == "http://testserver"
    assert payload["x_forwarded_host"] == "testserver"
    assert payload["host"] != "testserver"


def test_host_proxy_refuses_cross_origin_or_originless_websocket(client: TestClient) -> None:
    for headers in ({"origin": "http://evil.example"}, {}):
        with (
            pytest.raises(WebSocketDisconnect) as closed,
            client.websocket_connect("/ws", headers=headers),
        ):
            pass
        assert closed.value.code == 1008


def test_host_does_not_own_auth(client: TestClient) -> None:
    response = client.get("/api/unauthorized", headers={"Cookie": "aureus_session=wrong"})
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    page = client.get("/")
    assert "aureus_session" not in page.text
    assert TOKEN not in page.text


def test_proxy_returns_503_while_worker_not_ready(tmp_path: Path) -> None:
    class StartingSupervisor:
        health = WorkerHealth("starting")
        worker_url = None
        token = TOKEN

    static = tmp_path / "static"
    (static / "console" / "assets").mkdir(parents=True)
    (static / "console" / "index.html").write_text("<p>新壳</p>", encoding="utf-8")
    app = create_host_app(StartingSupervisor(), static_root=static)
    with TestClient(app) as host:
        response = host.get("/api/status")
        assert response.status_code == 503
        assert "核心正在启动" in response.json()["detail"]
