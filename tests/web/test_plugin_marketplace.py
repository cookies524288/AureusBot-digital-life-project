"""3.142 官方插件市场 HTTP 接口的合成测试。"""

import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.common.plugin_state import package_digest
from aureus.plugins.marketplace import PluginMarketplace
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from tests.plugins.helpers import write_description
from tests.web.app_builder import build_web_app
from tests.web.test_server import FAST_HASHER, GOOD, START, FakeHeartbeat

_ORIGIN = {"Origin": "http://testserver"}
_PLUGIN_ID = "synthetic-market"


def _package(root: Path) -> Path:
    package = root / _PLUGIN_ID
    package.mkdir(parents=True)
    (package / "manifest.json").write_text(
        json.dumps(
            {
                "id": _PLUGIN_ID,
                "name": "合成市场插件",
                "version": "1.0.0",
                "apiVersion": "1",
                "compatibility": {"aureus": "*"},
                "ui": {
                    "entry": "entry.json",
                    "host": "declarative",
                    "permissions": ["console.read"],
                },
                "backend": {
                    "entry": "backend.py",
                    "apiVersion": "1",
                    "permissions": ["storage", "schedule"],
                },
            }
        ),
        encoding="utf-8",
    )
    write_description(package)
    (package / "backend.py").write_text("def activate(context):\n    pass\n", encoding="utf-8")
    return package


def _archive(package: Path, destination: Path) -> Path:
    with zipfile.ZipFile(destination, "w") as bundle:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(package).as_posix())
    return destination


@pytest.fixture
def marketplace_client(tmp_path: Path) -> Iterator[tuple[TestClient, Path, Path, str]]:
    clock = ManualClock(START)
    config = WebConfig()
    database = tmp_path / "aureus.db"
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    passwords = PasswordStore(tmp_path / "web_password.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions.open()
    timeline.open()
    plugins = tmp_path / "home" / "plugins"
    plugin_data = tmp_path / "home" / "plugin-data"
    package = _package(tmp_path / "package")
    archive = _archive(package, tmp_path / "package.zip")
    digest = package_digest(package)
    index = tmp_path / "marketplace-index.json"
    index.write_text(
        json.dumps(
            {
                "format_version": 1,
                "plugins": [
                    {
                        "id": _PLUGIN_ID,
                        "name": "合成市场插件",
                        "summary": "只用于测试",
                        "source": "official",
                        "versions": [
                            {
                                "version": "1.0.0",
                                "compatibility": {"aureus": "*"},
                                "permissions": {
                                    "ui": ["console.read"],
                                    "backend": ["storage", "schedule"],
                                },
                                "download_url": archive.as_uri(),
                                "package_sha256": digest,
                                "size": archive.stat().st_size,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    marketplace = PluginMarketplace(
        plugins,
        plugin_data,
        index_path=index,
        clock=clock,
        allow_local_downloads=True,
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
            plugin_data_dir=plugin_data,
        ),
        services=WebServiceDeps(
            marketplace=marketplace,
        ),
    )
    try:
        with TestClient(app) as client:
            yield client, plugins, plugin_data, digest
    finally:
        sessions.close()
        timeline.close()


def _login(client: TestClient) -> None:
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200


def test_marketplace_api_requires_login_and_previews_permissions(
    marketplace_client: tuple[TestClient, Path, Path, str],
) -> None:
    client, _plugins, _plugin_data, digest = marketplace_client
    assert client.get("/api/marketplace").status_code == 401
    _login(client)

    listing = client.get("/api/marketplace")
    assert listing.status_code == 200
    assert listing.headers["cache-control"] == "no-store"
    plugin = listing.json()["plugins"][0]
    assert plugin["id"] == _PLUGIN_ID
    assert plugin["latest_version"] == "1.0.0"
    assert plugin["versions"][0]["permissions"] == {
        "ui": ["console.read"],
        "backend": ["storage", "schedule"],
    }
    assert plugin["installed"] is None

    body = {"version": "1.0.0", "package_sha256": digest}
    assert client.post(f"/api/marketplace/{_PLUGIN_ID}/install", json=body).status_code == 403
    assert (
        client.post(
            f"/api/marketplace/{_PLUGIN_ID}/install",
            json={**body, "package_sha256": "0" * 64},
            headers=_ORIGIN,
        ).status_code
        == 409
    )
    installed = client.post(f"/api/marketplace/{_PLUGIN_ID}/install", json=body, headers=_ORIGIN)
    assert installed.status_code == 200, installed.text
    assert installed.json()["enabled"] is True
    assert installed.json()["updated"] is False

    plugin_list = client.get("/api/plugins").json()["plugins"]
    package = next(item for item in plugin_list if item["manifest"]["id"] == _PLUGIN_ID)
    assert package["source"] == "user"
    assert package["backend_permissions"] == ["storage", "schedule"]
    assert package["ui_compatible"] and package["ui_error"] is None
    assert "backend" not in package["manifest"]
    assert package["trusted"] is True
    assert package["enabled"] is True
    assert package["package_sha256"] == digest
    assert client.get("/api/marketplace").json()["plugins"][0]["installed"] is not None


def test_marketplace_uninstall_revokes_activation_and_clears_plugin_data(
    marketplace_client: tuple[TestClient, Path, Path, str],
) -> None:
    client, plugins, plugin_data, digest = marketplace_client
    _login(client)
    body = {"version": "1.0.0", "package_sha256": digest}
    assert (
        client.post(
            f"/api/marketplace/{_PLUGIN_ID}/install", json=body, headers=_ORIGIN
        ).status_code
        == 200
    )
    package = next(
        item
        for item in client.get("/api/plugins").json()["plugins"]
        if item["manifest"]["id"] == _PLUGIN_ID
    )
    activation = {
        "manifest_version": package["manifest_version"],
        "package_sha256": package["package_sha256"],
        "source": "user",
    }
    activated = client.post(f"/api/plugins/{_PLUGIN_ID}/activate", json=activation, headers=_ORIGIN)
    assert activated.status_code == 200, activated.text
    assert activated.json()["package_sha256"] == digest
    assert activated.json()["description"]["commands"][0]["label"] == "插件管理"
    entry = f"/plugins/{_PLUGIN_ID}/{digest}/entry.js"
    assert client.get(entry, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 404
    data_file = plugin_data / _PLUGIN_ID / "storage.json"
    data_file.parent.mkdir(parents=True)
    data_file.write_text('{"key": "value"}', encoding="utf-8")

    removed = client.post(
        f"/api/marketplace/{_PLUGIN_ID}/uninstall",
        json={"package_sha256": digest},
        headers=_ORIGIN,
    )
    assert removed.status_code == 200, removed.text
    old = client.post(f"/api/plugins/{_PLUGIN_ID}/activate", json=activation, headers=_ORIGIN)
    assert old.status_code == 409
    assert client.get(entry).status_code == 404
    assert not (plugins / _PLUGIN_ID).exists()
    assert not data_file.parent.exists()
    assert all(
        item["manifest"]["id"] != _PLUGIN_ID
        for item in client.get("/api/plugins").json()["plugins"]
    )
    assert client.get("/api/marketplace").json()["plugins"][0]["installed"] is None


def test_marketplace_returns_unconfigured_state_when_plugins_dir_missing(tmp_path: Path) -> None:
    clock = ManualClock(START)
    config = WebConfig()
    database = tmp_path / "aureus.db"
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    passwords = PasswordStore(tmp_path / "web_password.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions.open()
    timeline.open()
    app = build_web_app(
        config=config,
        auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
        channel=WebChannel(FakeHeartbeat()),
        clock=clock,
        stores=WebStoreDeps(
            session_store=sessions,
            timeline_db=timeline,
        ),
    )
    try:
        with TestClient(app) as client:
            assert client.get("/api/marketplace").status_code == 401
            _login(client)
            listing = client.get("/api/marketplace")
            assert listing.status_code == 200
            assert listing.headers["cache-control"] == "no-store"
            assert listing.json() == {"configured": False, "plugins": []}
    finally:
        sessions.close()
        timeline.close()
