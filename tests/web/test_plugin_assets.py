"""D540 package introspection, immutable activation and retired asset delivery."""

import json
import sys
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import aureus.web.plugin_ui as plugin_ui
from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.common.plugin_manifest import BUILTIN_PLUGINS_DIR
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebStoreDeps
from aureus.web.plugin_state import PluginState, PluginStateFile, package_digest
from tests.web.app_builder import build_web_app
from tests.web.test_server import FAST_HASHER, GOOD, START, FakeHeartbeat

_ORIGIN = {"Origin": "http://testserver"}
_PLUGIN_API = "/api/plugins/synthetic-example"
_BUILTIN_API = "/api/plugins/welcome-panel"
_IMAGE_API = f"{_PLUGIN_API}/readme-image"
_PANEL = {
    "id": "notes",
    "slot": "plugins",
    "title": "合成记录",
    "sections": [{"type": "text", "text": "第一条"}],
}


@pytest.fixture
def plugin_client(tmp_path: Path) -> Iterator[tuple[TestClient, Path]]:
    config = WebConfig()
    clock = ManualClock(START)
    database = tmp_path / "aureus.db"
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    passwords = PasswordStore(tmp_path / "web_password.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions.open()
    timeline.open()
    plugins = tmp_path / "plugins"
    package = plugins / "synthetic-example"
    package.mkdir(parents=True)
    (package / "entry.json").write_text(
        json.dumps({"schemaVersion": 1, "panels": [_PANEL]}), encoding="utf-8"
    )
    (package / "entry.js").write_text("export {};", encoding="utf-8")
    (package / "style.css").write_text("section {}", encoding="utf-8")
    (package / "chunk.js").write_text("export const color = 'gold';", encoding="utf-8")
    (package / "manifest.json").write_text(
        '{"id":"synthetic-example","name":"Synthetic example","version":"1.0.0",'
        '"apiVersion":"1","compatibility":{"aureus":">=0.0.0 <0.1.0"},'
        '"ui":{"entry":"./entry.json","host":"declarative","permissions":["console.read"]}}',
        encoding="utf-8",
    )
    app = build_web_app(
        config=config,
        auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
        channel=WebChannel(FakeHeartbeat()),
        clock=clock,
        stores=WebStoreDeps(
            session_store=sessions,
            timeline_db=timeline,
            plugins_dir=plugins,
        ),
    )
    try:
        with TestClient(app) as client:
            yield client, plugins
    finally:
        sessions.close()
        timeline.close()


def test_activation_requires_ready_session_origin_and_exact_confirmation(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    digest = package_digest(plugins / "synthetic-example")
    body = {"manifest_version": "1.0.0", "package_sha256": digest}
    endpoint = f"{_PLUGIN_API}/activate"
    assert client.post(endpoint, json=body, headers=_ORIGIN).status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    assert client.post(endpoint, json=body, headers=_ORIGIN).status_code == 409
    assert client.post(f"{_PLUGIN_API}/confirm", json=body, headers=_ORIGIN).status_code == 200
    assert client.post(endpoint, json=body).status_code == 403
    assert client.post(endpoint, json=body, headers={"Origin": "https://other"}).status_code == 403
    assert (
        client.post(endpoint, json={**body, "source": "builtin"}, headers=_ORIGIN).status_code
        == 409
    )
    assert (
        client.post(endpoint, json={**body, "renderer": "legacy"}, headers=_ORIGIN).status_code
        == 422
    )
    _activate(client, body)
    assert client.post("/api/logout", headers=_ORIGIN).status_code == 200
    assert client.post(endpoint, json=body, headers=_ORIGIN).status_code == 401


def test_worker_never_publishes_package_assets(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    (package / "entry.py").write_text("pass", encoding="utf-8")
    digest = package_digest(package)
    assert client.get(f"/plugins/synthetic-example/{digest}/entry.js").status_code == 404
    _activate(client, _login_and_confirm(client))
    for prefix in ("/plugins/synthetic-example/", f"/plugins/synthetic-example/{digest}/"):
        for asset in (
            "entry.js",
            "entry.json",
            "chunk.js",
            "style.css",
            "entry.py",
            "manifest.json",
            "../../outside.txt",
            "..%2foutside.txt",
            "..%5coutside.txt",
            "entry.js%3Astream",
        ):
            assert client.get(prefix + asset, headers=_ORIGIN).status_code == 404
            assert client.head(prefix + asset).status_code == 404


def test_activation_rejects_directory_junction_or_symlink(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    body = _login_and_confirm(client)
    outside = plugins.parent / "outside"
    outside.mkdir()
    linked = plugins / "synthetic-example" / "link"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(outside), str(linked))
        assert linked.is_junction()
    else:
        linked.symlink_to(outside, target_is_directory=True)
    try:
        with pytest.raises(ValueError, match="符号链接或目录联接"):
            package_digest(plugins / "synthetic-example")
        assert client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN).status_code == 409
        params = {"source": "user", "package_sha256": body["package_sha256"], "path": "link/a.png"}
        assert client.get(_IMAGE_API, params=params).status_code == 409
    finally:
        if sys.platform == "win32":
            linked.rmdir()
        else:
            linked.unlink()


def test_inspection_rejects_symlink_inside_package(
    plugin_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, plugins = plugin_client
    body = _login_and_confirm(client)
    entry = plugins / "synthetic-example" / "entry.json"
    is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == entry or is_symlink(path))
    with pytest.raises(ValueError, match="符号链接或目录联接"):
        package_digest(entry.parent)
    assert client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN).status_code == 409


def _login_and_confirm(client: TestClient) -> dict[str, str]:
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    listed = client.get("/api/plugins").json()["plugins"][0]
    body = {field: listed[field] for field in ("manifest_version", "package_sha256")}
    assert client.post(f"{_PLUGIN_API}/confirm", json=body, headers=_ORIGIN).status_code == 200
    return body


def _activate(client: TestClient, body: dict[str, str]) -> None:
    response = client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "package_sha256": body["package_sha256"],
        "description": {
            "schemaVersion": 1,
            "panels": [_PANEL],
            "routes": [],
            "navigation": [],
            "commands": [],
            "settings": [],
        },
    }


def _image_bytes(image_format: str, size: tuple[int, int] = (2, 2)) -> bytes:
    buffer = BytesIO()
    with Image.new("L", size) as image:
        image.save(buffer, format=image_format)
    return buffer.getvalue()


def test_readme_image_does_not_require_plugin_trust_or_activation(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    (package / "说明").mkdir()
    path = "说明/示例 截图.png"
    content = _image_bytes("PNG")
    (package / path).write_bytes(content)
    params = {"source": "user", "package_sha256": package_digest(package), "path": path}
    assert client.get(_IMAGE_API, params=params).status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    response = client.get(_IMAGE_API, params=params)
    assert response.status_code == 200 and response.content == content
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert not (plugins / "plugin-state.json").exists()

    body = {"manifest_version": "1.0.0", "package_sha256": params["package_sha256"]}
    assert client.post(f"{_PLUGIN_API}/confirm", json=body, headers=_ORIGIN).status_code == 200
    disabled = client.post(f"{_PLUGIN_API}/enabled", json={"enabled": False}, headers=_ORIGIN)
    assert disabled.status_code == 200
    state = (plugins / "plugin-state.json").read_bytes()
    assert client.get(_IMAGE_API, params=params).content == content
    assert (plugins / "plugin-state.json").read_bytes() == state


def test_readme_image_matches_source_and_snapshot(
    plugin_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, plugins = plugin_client
    monkeypatch.setattr(plugin_ui, "BUILTIN_PLUGIN_IDS", {"synthetic-example"})
    monkeypatch.setattr(plugin_ui, "BUILTIN_PLUGINS_DIR", plugins)
    package = plugins / "synthetic-example"
    file = package / "preview"
    original = _image_bytes("JPEG")
    file.write_bytes(original)
    params = {"source": "builtin", "package_sha256": package_digest(package), "path": file.name}
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    assert client.get(_IMAGE_API, params={**params, "source": "user"}).status_code == 409
    read = Path.read_bytes
    reads = 0

    def replace_after_read(path: Path) -> bytes:
        nonlocal reads
        data = read(path)
        if path == file:
            reads += 1
            if reads == 1:
                file.write_bytes(_image_bytes("GIF"))
        return data

    monkeypatch.setattr(Path, "read_bytes", replace_after_read)
    response = client.get(_IMAGE_API, params=params)
    assert reads == 1
    assert response.status_code == 200 and response.content == original
    assert response.headers["content-type"] == "image/jpeg"
    assert client.get(_IMAGE_API, params=params).status_code == 409
    params["package_sha256"] = package_digest(package)
    assert client.get(_IMAGE_API, params=params).headers["content-type"] == "image/gif"


def test_readme_image_rejects_unsafe_paths_and_non_images(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    (package / "fake.png").write_bytes(b"<svg/>")
    (package / "broken.png").write_bytes(_image_bytes("PNG")[:40])
    (package / "broken.jpg").write_bytes(_image_bytes("JPEG")[:-8])
    (package / "image.bmp").write_bytes(_image_bytes("BMP"))
    (package / "image.webp").write_bytes(_image_bytes("WEBP"))
    # Pillow 的 JPEG 读取器还可识别 MPO 多图容器，需按实际格式拒绝。
    with Image.new("RGB", (2, 2)) as frame:
        frame.save(package / "other.jpg", format="MPO", save_all=True, append_images=[frame])
    params = {"source": "user", "package_sha256": package_digest(package)}
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    for path in (
        "",
        "../outside",
        "a/../b",
        "./image.webp",
        "a//b",
        "/absolute",
        "C:/drive",
        "file:stream",
        "https://example.invalid/image",
        "a\\b",
        "a\x00b",
        "a\x7fb",
        "a\nb",
    ):
        assert client.get(_IMAGE_API, params={**params, "path": path}).status_code == 422, path
    for path in (
        "entry.js",
        "manifest.json",
        "fake.png",
        "broken.png",
        "broken.jpg",
        "image.bmp",
        "other.jpg",
    ):
        assert client.get(_IMAGE_API, params={**params, "path": path}).status_code == 415, path
    assert client.get(_IMAGE_API, params={**params, "path": "IMAGE.webp"}).status_code == 404
    response = client.get(_IMAGE_API, params={**params, "path": "image.webp"})
    assert response.status_code == 200 and response.headers["content-type"] == "image/webp"


def test_readme_image_limits_file_and_pixel_count(plugin_client: tuple[TestClient, Path]) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    (package / "large.png").write_bytes(_image_bytes("PNG", (4001, 4000)))
    (package / "long.png").write_bytes(_image_bytes("PNG") + bytes(8 * 1024 * 1024))
    params = {"source": "user", "package_sha256": package_digest(package)}
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    for path in ("large.png", "long.png"):
        assert client.get(_IMAGE_API, params={**params, "path": path}).status_code == 413


def test_entry_replaced_after_capture_cannot_change_the_activated_description(
    plugin_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, plugins = plugin_client
    body = _login_and_confirm(client)
    entry = plugins / "synthetic-example" / "entry.json"
    read = Path.read_bytes
    reads = 0

    def replace_after_read(path: Path) -> bytes:
        nonlocal reads
        data = read(path)
        if path == entry:
            reads += 1
            path.write_bytes(b'{"schemaVersion":2}')
        return data

    monkeypatch.setattr(Path, "read_bytes", replace_after_read)
    _activate(client, body)
    assert reads == 1
    assert client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN).status_code == 409


@pytest.mark.parametrize("host", ["react", "iframe"])
def test_legacy_package_keeps_trust_but_never_activates(
    plugin_client: tuple[TestClient, Path], host: str
) -> None:
    client, plugins = plugin_client
    file = plugins / "synthetic-example" / "manifest.json"
    manifest = json.loads(file.read_bytes())
    manifest["ui"].update(host=host, entry="entry.js")
    file.write_text(json.dumps(manifest), encoding="utf-8")
    body = _login_and_confirm(client)
    before = (plugins / "plugin-state.json").read_bytes()
    item = client.get("/api/plugins").json()["plugins"][0]
    assert item["trusted"] and item["enabled"] and item["compatible"]
    assert item["ui_compatible"] is False and item["ui_error"] == "此插件界面需要适配"
    assert item["manifest"]["ui"]["host"] == host
    result = client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN)
    assert result.status_code == 409 and "此插件界面需要适配" in result.json()["detail"]
    assert (
        client.get(f"/plugins/synthetic-example/{body['package_sha256']}/entry.js").status_code
        == 404
    )
    assert before == (plugins / "plugin-state.json").read_bytes()
    assert package_digest(file.parent) == body["package_sha256"]


def test_one_bad_description_isolated_from_builtins(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    entry = plugins / "synthetic-example" / "entry.json"
    entry.write_text(
        json.dumps({"schemaVersion": 1, "panels": [{**_PANEL, "slot": "raw-secret-slot"}]}),
        encoding="utf-8",
    )
    body = _login_and_confirm(client)
    listing = client.get("/api/plugins").json()
    user, *builtins = listing["plugins"]
    assert user["compatible"] and not user["ui_compatible"] and user["enabled"]
    assert "panels[0].slot" in user["ui_error"] and "raw-secret-slot" not in user["ui_error"]
    result = client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN)
    assert result.status_code == 409
    assert (
        "synthetic-example" in result.json()["detail"]
        and "panels[0].slot" in result.json()["detail"]
    )
    assert "raw-secret-slot" not in result.text
    assert len(builtins) == 2 and all(item["ui_compatible"] for item in builtins)


def test_changed_pack_requires_reconfirmation_even_when_only_an_unused_file_changes(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    body = _login_and_confirm(client)
    _activate(client, body)
    (plugins / "synthetic-example" / "chunk.js").write_text("export {};", encoding="utf-8")
    response = client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN)
    assert response.status_code == 409
    latest = client.get("/api/plugins").json()["plugins"][0]
    assert latest["package_changed"] is True
    assert latest["enabled"] is False
    endpoint = f"{_PLUGIN_API}/enabled"
    assert client.post(endpoint, json={"enabled": True}, headers=_ORIGIN).status_code == 409
    disabled = client.post(endpoint, json={"enabled": False}, headers=_ORIGIN)
    assert disabled.status_code == 200
    assert disabled.json()["package_changed"] is True
    assert disabled.json()["trusted"] is False
    new_body = {field: latest[field] for field in ("manifest_version", "package_sha256")}
    assert client.post(f"{_PLUGIN_API}/activate", json=new_body, headers=_ORIGIN).status_code == 409
    assert client.post(f"{_PLUGIN_API}/confirm", json=new_body, headers=_ORIGIN).status_code == 200
    assert new_body["package_sha256"] != body["package_sha256"]
    _activate(client, new_body)


def test_disabled_plugin_requires_explicit_activation_after_enabling(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, _plugins = plugin_client
    body = _login_and_confirm(client)
    _activate(client, body)
    endpoint = f"{_PLUGIN_API}/enabled"
    assert client.post(endpoint, json={"enabled": False}).status_code == 403
    assert client.post(endpoint, json={"enabled": 0}, headers=_ORIGIN).status_code == 422
    wrong_package = client.post(
        endpoint,
        json={"enabled": False, "expected_package_sha256": "0" * 64},
        headers=_ORIGIN,
    )
    assert wrong_package.status_code == 409
    _activate(client, body)
    assert client.post(endpoint, json={"enabled": False}, headers=_ORIGIN).status_code == 200
    assert client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN).status_code == 409
    assert client.post(endpoint, json={"enabled": True}, headers=_ORIGIN).status_code == 200
    _activate(client, body)


def test_plugin_manifest_list_requires_authenticated_ready_session(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, _plugins = plugin_client
    assert client.get("/api/plugins").status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    response = client.get("/api/plugins")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["plugins"][0]["manifest"]["id"] == "synthetic-example"
    assert client.post("/api/plugins", json={}).status_code == 405


def test_builtin_source_activates_only_its_verified_distribution_bytes(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    listing = client.get("/api/plugins").json()
    builtin = next(item for item in listing["plugins"] if item["manifest"]["id"] == "welcome-panel")
    distribution = BUILTIN_PLUGINS_DIR / "welcome-panel"
    assert builtin["manifest"]["id"] == "welcome-panel"
    assert builtin["trusted"] is True
    assert builtin["enabled"] is True
    assert builtin["package_sha256"] == package_digest(distribution)
    body = {field: builtin[field] for field in ("source", "manifest_version", "package_sha256")}
    entry_url = f"/plugins/welcome-panel/{body['package_sha256']}/entry.js"
    assert client.get(entry_url).status_code == 404
    assert client.post(f"{_BUILTIN_API}/activate", json=body).status_code == 403
    assert (
        client.post(
            f"{_BUILTIN_API}/activate", json={**body, "source": "user"}, headers=_ORIGIN
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{_BUILTIN_API}/activate", json={**body, "package_sha256": "0" * 64}, headers=_ORIGIN
        ).status_code
        == 409
    )

    user_package = plugins / "welcome-panel"
    user_package.mkdir()
    (user_package / "manifest.json").write_bytes((distribution / "manifest.json").read_bytes())
    (user_package / "entry.js").write_bytes(b"export const decoy = true;")
    listing = client.get("/api/plugins").json()
    same_id = [item for item in listing["plugins"] if item["manifest"]["id"] == "welcome-panel"]
    assert same_id == [builtin]
    assert any(
        error["id"] == "welcome-panel" and "冲突" in error["reason"] for error in listing["errors"]
    )
    confirm_body = {field: body[field] for field in ("manifest_version", "package_sha256")}
    assert (
        client.post(f"{_BUILTIN_API}/confirm", json=confirm_body, headers=_ORIGIN).status_code
        == 403
    )
    assert (
        client.post(f"{_BUILTIN_API}/enabled", json={"enabled": False}, headers=_ORIGIN).status_code
        == 403
    )
    result = client.post(f"{_BUILTIN_API}/activate", json=body, headers=_ORIGIN)
    assert result.status_code == 200
    assert result.json()["package_sha256"] == body["package_sha256"]
    panel = result.json()["description"]["panels"][0]
    assert panel["sections"][0]["text"] == "示例观察记录：今天整理了 3 条样例笔记。"
    assert client.get(entry_url).status_code == 404
    meme = next(item for item in listing["plugins"] if item["manifest"]["id"] == "meme-wiki")
    assert meme["backend_permissions"] == ["schedule", "meme-catalog"]
    assert meme["manifest"]["category"] == "知识工具"
    assert meme["manifest"]["repository"].startswith("https://github.com/")
    assert meme["readme"].startswith("# 梗百科")
    assert meme["backend_state"] == "unknown"
    assert "backend" not in meme["manifest"]
    request = {field: meme[field] for field in body}
    response = client.post("/api/plugins/meme-wiki/activate", json=request, headers=_ORIGIN)
    assert response.status_code == 200
    description = response.json()["description"]
    route = description["routes"][0]
    assert route["path"] == "/extensions/meme-wiki/dictionary"
    assert route["id"] == description["navigation"][0]["route"]
    (section,) = route["sections"]
    assert section["type"] == "text" and "上游词库" in section["text"]
    assert not (plugins / "plugin-state.json").exists()


def test_plugin_readme_uses_package_snapshot_without_invalidating_ui(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    package = plugins / "synthetic-example"
    readme = package / "README.md"
    for data, message in [(b"x" * 65536, None), (b"x" * 65537, "64 KiB"), (b"\xff", "UTF-8")]:
        readme.write_bytes(data)
        item = client.get("/api/plugins").json()["plugins"][0]
        assert item["backend_state"] == "none" and item["ui_compatible"]
        assert item["package_sha256"] == package_digest(package)
        if message:
            assert item["readme"] is None and message in item["readme_error"]
        else:
            assert item["readme"] == data.decode() and item["readme_error"] is None


@pytest.mark.parametrize(
    "repository", ["https://github.com.evil.test/a/b", "https://github.com/demo/..", "file:///a/b"]
)
def test_plugin_repository_requires_github_project(
    plugin_client: tuple[TestClient, Path], repository: str
) -> None:
    client, plugins = plugin_client
    path = plugins / "synthetic-example" / "manifest.json"
    data = json.loads(path.read_bytes())
    data["repository"] = repository
    path.write_text(json.dumps(data), encoding="utf-8")
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    listing = client.get("/api/plugins").json()
    assert listing["errors"][0]["id"] == "synthetic-example"
    assert all(item["source"] == "builtin" for item in listing["plugins"])


def test_plugin_manifest_list_is_read_only_and_reports_incompatible_package(
    plugin_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    monkeypatch.setattr(plugin_ui, "__version__", "0.2.0")
    before = {path.name for path in plugins.iterdir()}
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    response = client.get("/api/plugins")
    item = response.json()["plugins"][0]
    assert item["compatible"] is False
    assert item["compatibility_error"] == "Aureus 版本不兼容。"
    assert item["trusted"] is False
    assert item["enabled"] is False
    assert {path.name for path in plugins.iterdir()} == before
    assert "plugin-state.json" not in {path.name for path in package.iterdir()}


def test_plugin_manifest_listing_does_not_execute_backend_declaration(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    marker = package / "backend-executed"
    (package / "backend.py").write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('backend-executed').write_text('executed', encoding='utf-8')\n",
        encoding="utf-8",
    )
    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["backend"] = {"entry": "backend.py"}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    body = _login_and_confirm(client)
    _activate(client, body)

    assert not marker.exists()
    listed = client.get("/api/plugins").json()["plugins"][0]
    assert "backend" not in listed["manifest"]


def test_plugin_manifest_list_isolates_invalid_entries_and_package_changes(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    broken = plugins / "broken"
    broken.mkdir()
    (broken / "manifest.json").write_text("{}", encoding="utf-8")
    package = plugins / "synthetic-example"
    PluginStateFile(plugins).confirm("synthetic-example", "1.0.0")
    (package / "entry.js").write_text("export const changed = true;", encoding="utf-8")
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    response = client.get("/api/plugins")
    payload = response.json()
    assert [item["source"] for item in payload["plugins"]] == ["user", "builtin", "builtin"]
    assert payload["plugins"][0]["package_changed"] is True
    assert payload["plugins"][0]["trusted"] is False
    assert payload["plugins"][0]["enabled"] is False
    assert {error["id"] for error in payload["errors"]} == {"broken"}


@pytest.mark.parametrize(
    "entry", ["../outside.json", "folder/../entry.json", "././entry.json", "entry.js"]
)
def test_plugin_manifest_rejects_dot_segments(
    plugin_client: tuple[TestClient, Path], entry: str
) -> None:
    client, plugins = plugin_client
    manifest_path = plugins / "synthetic-example" / "manifest.json"
    manifest = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(manifest.replace("./entry.json", entry), encoding="utf-8")
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    response = client.get("/api/plugins")
    assert [item["source"] for item in response.json()["plugins"]] == ["builtin", "builtin"]
    assert response.json()["errors"][0]["id"] == "synthetic-example"


def test_plugin_confirmation_requires_ready_session_and_same_origin(
    plugin_client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, plugins = plugin_client
    endpoint = "/api/plugins/synthetic-example/confirm"
    body = {"manifest_version": "1.0.0", "package_sha256": "0" * 64}
    headers = {"Origin": "http://testserver"}
    assert client.post(endpoint, json=body, headers=headers).status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    assert client.post(endpoint, json=body).status_code == 403
    wrong_origin = client.post(endpoint, json=body, headers={"Origin": "https://testserver"})
    assert wrong_origin.status_code == 403
    monkeypatch.setattr(PasswordStore, "is_default", lambda _self: True)
    needs_password = client.post(endpoint, json=body, headers=headers)
    assert needs_password.status_code == 403
    assert "默认密码" in needs_password.json()["detail"]
    assert not (plugins / "plugin-state.json").exists()


def test_plugin_confirmation_records_the_listed_version_and_digest(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    listed = client.get("/api/plugins").json()["plugins"][0]
    body = {field: listed[field] for field in ("manifest_version", "package_sha256")}
    assert body == {
        "manifest_version": "1.0.0",
        "package_sha256": package_digest(plugins / "synthetic-example"),
    }
    response = client.post(
        "/api/plugins/synthetic-example/confirm",
        json=body,
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "plugin_id": "synthetic-example",
        **body,
        "trusted": True,
        "enabled": True,
        "package_changed": False,
        "confirmed_at": START.isoformat(),
    }
    state = PluginStateFile(plugins).read()["synthetic-example"]
    assert state.manifest_version == body["manifest_version"]
    assert state.package_sha256 == body["package_sha256"]
    listed = client.get("/api/plugins").json()["plugins"][0]
    assert listed["trusted"] is True
    assert listed["enabled"] is True


def test_plugin_confirmation_rejects_a_different_version_or_digest_without_writing(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    endpoint = "/api/plugins/synthetic-example/confirm"
    headers = {"Origin": "http://testserver"}
    listed = client.get("/api/plugins").json()["plugins"][0]
    body = {field: listed[field] for field in ("manifest_version", "package_sha256")}
    missing_digest = client.post(endpoint, json={"manifest_version": "1.0.0"}, headers=headers)
    assert missing_digest.status_code == 422
    wrong_version = client.post(
        endpoint, json={**body, "manifest_version": "1.0.1"}, headers=headers
    )
    assert wrong_version.status_code == 409
    state_path = plugins / "plugin-state.json"
    assert not state_path.exists()
    assert client.post(endpoint, json=body, headers=headers).status_code == 200
    original = state_path.read_bytes()

    (plugins / "synthetic-example" / "entry.js").write_text(
        "export const changed = true;", encoding="utf-8"
    )
    response = client.post(endpoint, json=body, headers=headers)
    assert response.status_code == 409
    assert "重新读取清单" in response.json()["detail"]
    assert state_path.read_bytes() == original


def test_plugin_confirmation_does_not_rehash_after_verification(
    plugin_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    listed = client.get("/api/plugins").json()["plugins"][0]
    body = {field: listed[field] for field in ("manifest_version", "package_sha256")}
    record = PluginStateFile.record_verified_confirmation

    def replace_then_record(
        self: PluginStateFile, plugin_id: str, manifest_version: str, digest: str
    ) -> PluginState:
        (plugins / plugin_id / "entry.js").write_text(
            "export const replaced = true;", encoding="utf-8"
        )
        return record(self, plugin_id, manifest_version, digest)

    monkeypatch.setattr(PluginStateFile, "record_verified_confirmation", replace_then_record)
    response = client.post(
        "/api/plugins/synthetic-example/confirm",
        json=body,
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 200
    state = PluginStateFile(plugins).read()["synthetic-example"]
    assert state.package_sha256 == body["package_sha256"]
    listed = client.get("/api/plugins").json()["plugins"][0]
    assert listed["package_sha256"] != state.package_sha256
    assert listed["package_changed"] is True
    assert listed["trusted"] is False
    assert listed["enabled"] is False
