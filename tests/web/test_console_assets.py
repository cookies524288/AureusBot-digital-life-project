"""新壳服务端路由；旧壳已移除，只保留书签跳转和新壳共用资源。"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, create_app
from tests.web.test_server import FAST_HASHER, GOOD, START, FakeHeartbeat

CONSOLE_HTML = b'<script type="module" src="/console/assets/index-Dj2S_c3-.js"></script>'
REVALIDATE = "private, no-cache"
IMMUTABLE = "private, max-age=31536000, immutable"


@pytest.fixture
def static_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "static"
    assets = root / "console" / "assets"
    assets.mkdir(parents=True)
    (root / "console" / "index.html").write_bytes(CONSOLE_HTML)
    (assets / "index-Dj2S_c3-.js").write_text("export {};", encoding="utf-8")
    (assets / "index.css").write_text("body {}", encoding="utf-8")
    (assets / "logo-abcdEF12.svg").write_text("<svg />", encoding="utf-8")
    (root / "memory-graph.js").write_text("window.createMemoryGraphCanvas = () => {};")
    (root / "ark-pixel.woff2").write_bytes(b"font")
    (root / "organ-tile.png").write_bytes(b"tile")
    (root / "aureus.ico").write_bytes(b"icon")
    monkeypatch.setattr("aureus.web.server.STATIC_ROOT", root)
    return root


@pytest.fixture
def client(tmp_path: Path, static_root: Path) -> Iterator[TestClient]:
    config = WebConfig()
    clock = ManualClock(START)
    path = tmp_path / "aureus.db"
    sessions = SessionStore(path, clock, config.session_days)
    timeline = TimelineDatabase(path, clock)
    passwords = PasswordStore(tmp_path / "web_password.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions.open()
    timeline.open()
    try:
        app = create_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            sessions=sessions,
            channel=WebChannel(FakeHeartbeat()),
            timeline=timeline,
        )
        with TestClient(app) as test_client:
            yield test_client
    finally:
        sessions.close()
        timeline.close()


def test_console_entry_revalidates_on_every_known_page(
    client: TestClient, static_root: Path
) -> None:
    pages = [
        "/",
        "/auth",
        "/overview",
        "/timeline",
        "/chat",
        "/people",
        "/memory",
        "/memory/profiles",
        "/memory/images",
        "/memory/text",
        "/memory/graph",
        "/memory/transfer",
        "/memory/flow",
        "/memory/operations",
        "/monitor",
        "/monitor/logs",
        "/inbox",
        "/persona",
        "/keys",
        "/prompts",
        "/models",
        "/organs",
        "/learning",
        "/plugins",
        "/extensions/synthetic",
        "/extensions/synthetic/home",
    ]
    for page in pages:
        response = client.get(page, params={"example": "1"})
        assert response.status_code == 200, page
        assert response.content == CONSOLE_HTML
        assert response.headers["content-type"].startswith("text/html")
        assert response.headers["cache-control"] == REVALIDATE
        etag = response.headers["etag"]
        not_modified = client.get(page, headers={"If-None-Match": etag})
        assert not_modified.status_code == 304
        assert not not_modified.content
        assert not_modified.headers["etag"] == etag
        assert not_modified.headers["cache-control"] == REVALIDATE
        head = client.head(page)
        assert head.status_code == 200
        assert not head.content
        assert head.headers["etag"] == etag

    old_etag = client.get("/overview").headers["etag"]
    new_html = CONSOLE_HTML + b"<!-- next build -->"
    (static_root / "console" / "index.html").write_bytes(new_html)
    changed = client.get("/overview", headers={"If-None-Match": old_etag})
    assert changed.status_code == 200
    assert changed.content == new_html
    assert changed.headers["etag"] != old_etag


def test_legacy_redirects_and_shared_assets_remain(client: TestClient) -> None:
    legacy = client.get("/legacy", follow_redirects=False)
    assert legacy.status_code == 307
    assert legacy.headers["location"] == "/"
    assert legacy.headers["cache-control"] == "no-store"
    assert client.head("/legacy", follow_redirects=False).status_code == 307

    for name, content_type, expected_cache in (
        ("memory-graph.js", "text/javascript", "no-store"),
        ("ark-pixel.woff2", "font/woff2", REVALIDATE),
        ("organ-tile.png", "image/png", REVALIDATE),
    ):
        response = client.get(f"/assets/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-type"].startswith(content_type)
        assert response.headers["cache-control"] == expected_cache
        assert client.head(f"/assets/{name}").status_code == 200
        if expected_cache == REVALIDATE:
            etag = response.headers["etag"]
            assert etag
            not_modified = client.get(f"/assets/{name}", headers={"If-None-Match": etag})
            assert not_modified.status_code == 304
            assert not not_modified.content
            assert not_modified.headers["cache-control"] == REVALIDATE

    for name in (
        "organ-graph.js",
        "resource-management.js",
        "memory-flow-transfer.js",
        "inbox-retention.js",
        "timeline-live.js",
        "memory-bundles.js",
        "index.html",
    ):
        assert client.get(f"/assets/{name}").status_code == 404, name
    assert client.get("/favicon.ico").content == b"icon"


def test_console_only_marks_hashed_assets_immutable(client: TestClient) -> None:
    script_path = "/console/assets/index-Dj2S_c3-.js"
    script = client.get(script_path)
    assert script.status_code == 200
    assert script.text == "export {};"
    assert script.headers["content-type"].startswith("text/javascript")
    assert script.headers["cache-control"] == IMMUTABLE
    not_modified = client.get(script_path, headers={"If-None-Match": script.headers["etag"]})
    assert not_modified.status_code == 304
    assert not not_modified.content
    assert not_modified.headers["cache-control"] == IMMUTABLE
    nested = client.get("/console/assets/logo-abcdEF12.svg")
    assert nested.status_code == 200
    assert nested.headers["cache-control"] == IMMUTABLE
    unversioned = client.get("/console/assets/index.css")
    assert unversioned.status_code == 200
    assert unversioned.headers["cache-control"] == REVALIDATE


def test_console_does_not_replace_http_or_websocket_routes(client: TestClient) -> None:
    assert client.get("/api/status").status_code == 401
    origin = {"Origin": "http://testserver"}
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect("/ws?events=1", headers=origin),
    ):
        pass
    assert refused.value.code == 1008
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    assert client.get("/api/status").json()["must_change_password"] is False
    with client.websocket_connect("/ws?events=1", headers=origin) as socket:
        socket.send_json({"text": "合成消息", "request_id": 1})
        assert socket.receive_json()["type"] == "accepted"

    for path in (
        "/missing-page",
        "/timeline/unknown",
        "/chat/unknown",
        "/people/unknown",
        "/inbox/unknown",
        "/memory/unknown",
        "/memory/profiles/unknown",
        "/memory/images/unknown",
        "/memory/text/unknown",
        "/memory/graph/unknown",
        "/memory/transfer/unknown",
        "/memory/flow/unknown",
        "/memory/operations/unknown",
        "/images",
        "/legacy/missing",
        "/assets/missing.js",
        "/console/assets/missing.js",
        "/console/index.html",
        "/learning-workbench/missing.js",
        "/plugins/missing.js",
        "/extensions/synthetic/missing.js",
        "/extensions/synthetic/Invalid",
        "/api/missing",
        "/ws",
        "/ws/missing",
    ):
        assert client.get(path).status_code == 404, path


def test_asset_path_must_stay_in_the_build_assets_directory(client: TestClient) -> None:
    for asset in (
        "%2e%2e%2findex.html",
        "%2e%2e%5cindex.html",
        "images/%2e%2e%2findex.css",
        "images/%2e%2e%20/index.css",
        "%2findex.css",
        "index.css%3Ametadata",
    ):
        assert client.get(f"/console/assets/{asset}").status_code == 404, asset


def test_console_does_not_mask_missing_entry_with_legacy(
    client: TestClient, static_root: Path
) -> None:
    (static_root / "console" / "index.html").unlink()
    assert client.get("/overview").status_code == 404
    assert client.get("/").status_code == 404
    assert client.get("/legacy", follow_redirects=False).status_code == 307
