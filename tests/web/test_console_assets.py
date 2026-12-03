"""3.137 新壳服务端路由；不执行任何前端脚本。"""

from collections.abc import Iterator
from pathlib import Path
from typing import TypedDict

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, create_app
from tests.web.test_server import FAST_HASHER, GOOD, START, FakeHeartbeat

LEGACY_HTML = b'<script src="/assets/organ-graph.js"></script>'
CONSOLE_HTML = b'<script type="module" src="/console/assets/index-Dj2S_c3-.js"></script>'
REVALIDATE = "private, no-cache"
IMMUTABLE = "private, max-age=31536000, immutable"


class _EntryOptions(TypedDict, total=False):
    console_default: bool


@pytest.fixture
def static_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "static"
    wordmark = root / "console" / "assets" / "images"
    wordmark.mkdir(parents=True)
    legacy_index = root / "index.html"
    legacy_index.write_bytes(LEGACY_HTML)
    for name in (
        "organ-graph.js",
        "resource-management.js",
        "memory-graph.js",
        "memory-flow-transfer.js",
        "inbox-retention.js",
        "timeline-live.js",
        "memory-bundles.js",
        "organ-tile.png",
        "ark-pixel.woff2",
        "aureus.ico",
    ):
        (root / name).write_text(name, encoding="utf-8")
    (root / "console" / "index.html").write_bytes(CONSOLE_HTML)
    (wordmark.parent / "index-Dj2S_c3-.js").write_text("export {};", encoding="utf-8")
    (wordmark.parent / "index.css").write_text("body {}", encoding="utf-8")
    (wordmark / "logo-abcdEF12.svg").write_text("<svg />", encoding="utf-8")
    monkeypatch.setattr("aureus.web.server.INDEX_PAGE", legacy_index)
    return root


@pytest.fixture(params=[False, True], ids=["legacy-opt-in", "console-default"])
def console_default(request: pytest.FixtureRequest) -> bool:
    return bool(request.param)


@pytest.fixture
def client(tmp_path: Path, static_root: Path, console_default: bool) -> Iterator[TestClient]:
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
        options: _EntryOptions = {} if console_default else {"console_default": False}
        app = create_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            sessions=sessions,
            channel=WebChannel(FakeHeartbeat()),
            timeline=timeline,
            **options,
        )
        with TestClient(app) as test_client:
            yield test_client
    finally:
        sessions.close()
        timeline.close()


def test_console_entry_revalidates_on_every_known_page(
    client: TestClient, static_root: Path, console_default: bool
) -> None:
    pages = [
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
    if console_default:
        pages.append("/")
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


def test_legacy_entry_and_root_assets_keep_their_original_content(
    client: TestClient, console_default: bool
) -> None:
    legacy = client.get("/legacy")
    assert legacy.status_code == 200
    assert legacy.content == LEGACY_HTML
    assert legacy.headers["cache-control"] == "no-store"
    root = client.get("/")
    assert root.status_code == 200
    assert root.content == (CONSOLE_HTML if console_default else LEGACY_HTML)
    assert root.headers["cache-control"] == (REVALIDATE if console_default else "no-store")
    asset = client.get("/assets/organ-graph.js")
    assert asset.status_code == 200
    assert asset.text == "organ-graph.js"
    assert asset.headers["cache-control"] == "no-store"
    assert client.get("/assets/ark-pixel.woff2").headers["content-type"] == "font/woff2"
    assert client.get("/favicon.ico").content == b"aureus.ico"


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
    nested = client.get("/console/assets/images/logo-abcdEF12.svg")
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
    client: TestClient, static_root: Path, console_default: bool
) -> None:
    (static_root / "console" / "index.html").unlink()
    assert client.get("/overview").status_code == 404
    assert client.get("/").status_code == (404 if console_default else 200)
    assert client.get("/legacy").content == LEGACY_HTML
