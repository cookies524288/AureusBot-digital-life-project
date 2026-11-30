"""D229 本地插件 UI 资源服务的合成测试。"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, create_app
from tests.web.test_server import FAST_HASHER, GOOD, START, FakeHeartbeat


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
    app = create_app(
        config=config,
        auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
        sessions=sessions,
        channel=WebChannel(FakeHeartbeat()),
        timeline=timeline,
        plugins_dir=plugins,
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
    client, _plugins = plugin_client
    assert client.get("/plugins/synthetic-example/entry.js").status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    response = client.get("/plugins/synthetic-example/entry.js")
    assert response.status_code == 200
    assert response.text == "export {};"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.head("/plugins/synthetic-example/style.css").status_code == 200


def test_plugin_asset_rejects_path_escape_and_non_ui_files(
    plugin_client: tuple[TestClient, Path],
) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    outside = plugins / "outside.txt"
    outside.write_text("synthetic secret", encoding="utf-8")

    for path in (
        "../../outside.txt",
        "..%2foutside.txt",
        "..%5coutside.txt",
        "entry.js%3Astream",
        "entry.py",
    ):
        assert client.get(f"/plugins/synthetic-example/{path}").status_code == 404, path


def test_plugin_asset_rejects_symlink_escape(plugin_client: tuple[TestClient, Path]) -> None:
    client, plugins = plugin_client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    outside = plugins / "outside.js"
    outside.write_text("export const outside = true;", encoding="utf-8")
    linked = plugins / "synthetic-example" / "outside.js"
    try:
        linked.symlink_to(outside)
    except OSError as error:
        pytest.skip(f"当前 Windows 环境不允许创建符号链接：{error}")

    assert client.get("/plugins/synthetic-example/outside.js").status_code == 404
