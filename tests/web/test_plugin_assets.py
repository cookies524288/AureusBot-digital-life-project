"""D229 本地插件 UI 资源服务的合成测试。"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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
    (package / "entry.js").write_text("export {};", encoding="utf-8")
    (package / "style.css").write_text("section {}", encoding="utf-8")
    (package / "chunk.js").write_text("export const color = 'gold';", encoding="utf-8")
    (package / "manifest.json").write_text(
        '{"id":"synthetic-example","name":"Synthetic example","version":"1.0.0",'
        '"apiVersion":"1","compatibility":{"aureus":">=0.0.0 <0.1.0"},'
        '"ui":{"entry":"entry.js","host":"react","permissions":["console.read"]}}',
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


def test_plugin_asset_requires_authenticated_ready_session(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    digest = package_digest(plugins / "synthetic-example")
    entry = f"/plugins/synthetic-example/{digest}/entry.js"
    mutable_entry = "/plugins/synthetic-example/entry.js"
    mutable_style = "/plugins/synthetic-example/style.css"
    assert client.get(entry).status_code == 401
    body = _login_and_confirm(client)
    assert client.get(entry).status_code == 404
    assert client.get(mutable_entry).status_code == 404
    assert client.post(f"{_PLUGIN_API}/activate", json=body).status_code == 403
    assert _activate(client, body) == entry
    assert client.get(mutable_entry).status_code == 404
    assert client.head(mutable_style).status_code == 404
    response = client.get(entry, headers={"Sec-Fetch-Site": "same-origin"})
    assert response.status_code == 200
    assert response.text == "export {};"
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert client.get(entry, headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.get(entry, headers={"Origin": "https://testserver"}).status_code == 403
    stylesheet = client.head(entry.replace("entry.js", "style.css"))
    assert stylesheet.status_code == 200
    assert stylesheet.headers["content-length"] == str(len(b"section {}"))


def test_plugin_asset_rejects_path_escape_and_non_ui_files(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    package = plugins / "synthetic-example"
    (package / "entry.py").write_text("pass", encoding="utf-8")
    outside = plugins / "outside.txt"
    outside.write_text("synthetic secret", encoding="utf-8")
    entry = _activate(client, _login_and_confirm(client))
    prefix = entry.removesuffix("entry.js")

    for path in (
        "../../outside.txt",
        "..%2foutside.txt",
        "..%5coutside.txt",
        "entry.js%3Astream",
        "entry.py",
    ):
        assert client.get(f"{prefix}{path}").status_code == 404, path


def test_plugin_asset_rejects_symlink_escape(plugin_client: tuple[TestClient, Path]) -> None:
    client, plugins = plugin_client
    body = _login_and_confirm(client)
    outside = plugins / "outside.js"
    outside.write_text("export const outside = true;", encoding="utf-8")
    linked = plugins / "synthetic-example" / "outside.js"
    try:
        linked.symlink_to(outside)
    except OSError as error:
        pytest.skip(f"当前 Windows 环境不允许创建符号链接：{error}")

    response = client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN)
    assert response.status_code == 409


def _login_and_confirm(client: TestClient) -> dict[str, str]:
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    listed = client.get("/api/plugins").json()["plugins"][0]
    body = {field: listed[field] for field in ("manifest_version", "package_sha256")}
    assert client.post(f"{_PLUGIN_API}/confirm", json=body, headers=_ORIGIN).status_code == 200
    return body


def _activate(client: TestClient, body: dict[str, str]) -> str:
    response = client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN)
    assert response.status_code == 200, response.text
    return str(response.json()["entry_url"])


def test_changed_pack_keeps_existing_snapshot_bytes_and_requires_reconfirmation(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    body = _login_and_confirm(client)
    chunk_path = plugins / "synthetic-example" / "chunk.js"
    old_entry = _activate(client, body)
    chunk_path.write_text("export const color = 'green';", encoding="utf-8")
    old_chunk = client.get(old_entry.replace("entry.js", "chunk.js"))
    assert old_chunk.text == "export const color = 'gold';"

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
    assert client.get(old_entry).status_code == 404
    new_body = {field: latest[field] for field in ("manifest_version", "package_sha256")}
    assert client.post(f"{_PLUGIN_API}/activate", json=new_body, headers=_ORIGIN).status_code == 409
    assert client.post(f"{_PLUGIN_API}/confirm", json=new_body, headers=_ORIGIN).status_code == 200
    new_entry = _activate(client, new_body)
    assert new_entry != old_entry
    assert client.get(old_entry).status_code == 404
    assert client.get(new_entry.replace("entry.js", "chunk.js")).text == chunk_path.read_text(
        encoding="utf-8"
    )


def test_disabled_plugin_loses_snapshot_and_requires_explicit_activation_after_enabling(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, _plugins = plugin_client
    body = _login_and_confirm(client)
    entry = _activate(client, body)
    endpoint = f"{_PLUGIN_API}/enabled"
    assert client.post(endpoint, json={"enabled": False}).status_code == 403
    assert client.post(endpoint, json={"enabled": 0}, headers=_ORIGIN).status_code == 422
    wrong_package = client.post(
        endpoint,
        json={"enabled": False, "expected_package_sha256": "0" * 64},
        headers=_ORIGIN,
    )
    assert wrong_package.status_code == 409
    assert client.get(entry).status_code == 200
    assert client.post(endpoint, json={"enabled": False}, headers=_ORIGIN).status_code == 200
    assert client.get(entry).status_code == 404
    assert client.post(f"{_PLUGIN_API}/activate", json=body, headers=_ORIGIN).status_code == 409
    assert client.post(endpoint, json={"enabled": True}, headers=_ORIGIN).status_code == 200
    assert client.get(entry).status_code == 404
    assert _activate(client, body) == entry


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
    assert result.json() == {"entry_url": entry_url}
    assert client.get(entry_url).content == (distribution / "entry.js").read_bytes()
    assert not (plugins / "plugin-state.json").exists()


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


@pytest.mark.parametrize("entry", ["../outside.js", "folder/../entry.js", "././entry.js"])
def test_plugin_manifest_rejects_dot_segments(
    plugin_client: tuple[TestClient, Path], entry: str
) -> None:
    client, plugins = plugin_client
    manifest_path = plugins / "synthetic-example" / "manifest.json"
    manifest = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(manifest.replace("entry.js", entry), encoding="utf-8")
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
