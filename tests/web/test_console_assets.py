"""新壳服务端路由；旧壳已移除，只保留书签跳转和新壳共用资源。"""

import asyncio
import gzip
from collections.abc import Iterator
from os import stat_result
from pathlib import Path
from stat import S_IFLNK

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebStoreDeps
from tests.web.app_builder import build_web_app
from tests.web.test_server import FAST_HASHER, GOOD, START, FakeHeartbeat

CONSOLE_HTML = b'<script type="module" src="/console/assets/index-Dj2S_c3-.js"></script>'
REVALIDATE = "private, no-cache"
IMMUTABLE = "private, max-age=31536000, immutable"
SCRIPT_NAME = "index-Dj2S_c3-.js"
SCRIPT_URL = f"/console/assets/{SCRIPT_NAME}"
SCRIPT_BODY = b"export {};"


@pytest.fixture
def static_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "static"
    assets = root / "console" / "assets"
    assets.mkdir(parents=True)
    (root / "console" / "index.html").write_bytes(CONSOLE_HTML)
    (assets / SCRIPT_NAME).write_bytes(SCRIPT_BODY)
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
        app = build_web_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=sessions,
                timeline_db=timeline,
            ),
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
        "/data-management",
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
        "memory-graph.js",
        "organ-graph.js",
        "resource-management.js",
        "memory-flow-transfer.js",
        "inbox-retention.js",
        "timeline-live.js",
        "memory-bundles.js",
        "index.html",
    ):
        assert client.get(f"/assets/{name}").status_code == 404, name
        assert client.head(f"/assets/{name}").status_code == 404, name
    assert client.get("/favicon.ico").content == b"icon"


@pytest.mark.parametrize(
    ("url", "filename", "media_type", "content"),
    [
        ("/console/source.zip", "aureus-source.zip", "application/zip", b"PK\x03\x04\x00\xff"),
        ("/console/notices.txt", "console-NOTICES.txt", "text/plain; charset=utf-8", b"MIT\n"),
    ],
)
def test_console_release_downloads_are_fixed_attachments(
    client: TestClient,
    static_root: Path,
    url: str,
    filename: str,
    media_type: str,
    content: bytes,
) -> None:
    path = static_root / filename
    for request in (client.get, client.head):
        missing = request(url)
        assert missing.status_code == 404
        assert missing.headers["cache-control"] == "no-store"
    path.write_bytes(content)
    response = client.get(url, params={"path": "memory-graph.js", "filename": "other.txt"})
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == media_type
    assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert int(response.headers["content-length"]) == len(content)
    head = client.head(url)
    assert head.status_code == 200
    assert head.headers == response.headers
    assert not head.content
    assert client.post(url).status_code == 405
    for other in (f"/assets/{filename}", f"/console/{filename}", f"{url}/other.txt"):
        assert client.get(other).status_code == 404
    path.unlink()
    path.mkdir()
    assert client.head(url).status_code == 404


def test_console_release_rejects_links_outside_event_loop(
    client: TestClient, static_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = static_root / "aureus-source.zip"
    source.write_bytes(b"not a release")
    original = Path.lstat

    def linked(path: Path) -> stat_result:
        info = original(path)
        if path != source:
            return info
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        return stat_result((S_IFLNK, *info[1:]))

    monkeypatch.setattr(Path, "lstat", linked)
    assert client.get("/console/source.zip").status_code == 404
    monkeypatch.setattr(Path, "lstat", original)
    monkeypatch.setattr(Path, "is_junction", lambda path: path == static_root)
    assert client.head("/console/source.zip").status_code == 404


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


@pytest.fixture
def gzip_assets(static_root: Path) -> Path:
    assets = static_root / "console" / "assets"
    (assets / f"{SCRIPT_NAME}.gz").write_bytes(gzip.compress(SCRIPT_BODY, mtime=0))
    return assets


@pytest.mark.parametrize(
    ("accept_encoding", "compressed"),
    [
        (None, False),
        ("", False),
        ("identity", False),
        ("br, GZip; q=0.5", True),
        ("*;q=0.5", True),
        ("gzip;q=1, *;q=0", True),
        ("gzip;q=0, *;q=1", False),
        ("gzip;q=0.5, identity;q=1", False),
        ("gzip;q=1, identity;q=0.5", True),
    ],
)
def test_console_negotiates_gzip_on_the_same_url(
    client: TestClient, gzip_assets: Path, accept_encoding: str | None, compressed: bool
) -> None:
    client.headers.pop("Accept-Encoding")
    headers = {} if accept_encoding is None else {"Accept-Encoding": accept_encoding}
    with client.stream("GET", SCRIPT_URL, headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["vary"] == "Accept-Encoding"
        assert response.headers["content-type"].startswith("text/javascript")
        assert response.headers["cache-control"] == IMMUTABLE
        assert response.headers["x-content-type-options"] == "nosniff"
        raw = b"".join(response.iter_raw())
        assert int(response.headers["content-length"]) == len(raw)
        if compressed:
            assert response.headers["content-encoding"] == "gzip"
            assert raw == (gzip_assets / f"{SCRIPT_NAME}.gz").read_bytes()
            assert gzip.decompress(raw) == SCRIPT_BODY
        else:
            assert "content-encoding" not in response.headers
            assert raw == SCRIPT_BODY


def test_console_gzip_etags_head_and_range(client: TestClient, gzip_assets: Path) -> None:
    css = gzip_assets / "style-abcdEF12.css"
    css.write_bytes(b"body {}")
    css.with_suffix(".css.gz").write_bytes(gzip.compress(css.read_bytes(), mtime=0))
    url = f"/console/assets/{css.name}"
    gzip_headers = {"Accept-Encoding": "gzip"}
    identity_headers = {"Accept-Encoding": "identity"}
    compressed = client.get(url, headers=gzip_headers)
    original = client.get(url, headers=identity_headers)
    assert compressed.headers["content-type"].startswith("text/css")
    assert compressed.headers["content-encoding"] == "gzip"
    assert compressed.content == original.content == b"body {}"
    assert compressed.headers["etag"] != original.headers["etag"]

    for selected, other, headers in (
        (compressed, original, gzip_headers),
        (original, compressed, identity_headers),
    ):
        head = client.head(url, headers=headers)
        assert head.status_code == 200
        assert not head.content
        assert head.headers == selected.headers
        cached = client.get(url, headers={**headers, "If-None-Match": selected.headers["etag"]})
        assert cached.status_code == 304
        assert not cached.content
        assert cached.headers["etag"] == selected.headers["etag"]
        assert cached.headers["cache-control"] == IMMUTABLE
        assert cached.headers["vary"] == "Accept-Encoding"
        assert (
            client.get(url, headers={**headers, "If-None-Match": other.headers["etag"]}).status_code
            == 200
        )

    by_date = client.get(
        url, headers={**gzip_headers, "If-Modified-Since": compressed.headers["last-modified"]}
    )
    assert by_date.status_code == 304
    assert by_date.headers["vary"] == "Accept-Encoding"

    byte_range = client.get(
        url, headers={**gzip_headers, "Range": "bytes=0-3", "If-Range": original.headers["etag"]}
    )
    assert byte_range.status_code == 206
    assert "content-encoding" not in byte_range.headers
    assert byte_range.headers["content-range"] == "bytes 0-3/7"
    assert byte_range.content == b"body"


def test_console_gzip_keeps_old_bundles_and_hides_sidecars(
    client: TestClient, gzip_assets: Path
) -> None:
    headers = {"Accept-Encoding": "gzip"}
    assert client.get(f"{SCRIPT_URL}.gz", headers=headers).status_code == 404
    assert client.head(f"{SCRIPT_URL}.GZ", headers=headers).status_code == 404
    (gzip_assets / "index.css.gz").write_bytes(gzip.compress(b"body {}", mtime=0))
    unversioned = client.get("/console/assets/index.css", headers=headers)
    assert unversioned.status_code == 200
    assert "content-encoding" not in unversioned.headers

    (gzip_assets / SCRIPT_NAME).unlink()
    assert client.get(SCRIPT_URL, headers=headers).status_code == 404
    (gzip_assets / SCRIPT_NAME).write_bytes(SCRIPT_BODY)
    (gzip_assets / f"{SCRIPT_NAME}.gz").unlink()
    old_bundle = client.get(SCRIPT_URL, headers=headers)
    assert old_bundle.status_code == 200
    assert "content-encoding" not in old_bundle.headers
    assert old_bundle.content == SCRIPT_BODY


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
        "/memory/transfer",
        "/data-management/unknown",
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
