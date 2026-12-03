"""3.141：确认、启停和显式打开要通知后端宿主。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.common import ManualClock
from aureus.web.plugin_ui import register_plugin_manifest_routes
from tests.plugins.helpers import CLOCK, write_package


class _RecordingBackend:
    def __init__(self) -> None:
        self.enabled: list[str] = []
        self.disabled: list[str] = []
        self.ensured: list[str] = []

    def enable(self, plugin_id: str) -> bool:
        self.enabled.append(plugin_id)
        return True

    def disable(self, plugin_id: str) -> None:
        self.disabled.append(plugin_id)

    def ensure_plugin(self, plugin_id: str) -> bool:
        self.ensured.append(plugin_id)
        return True


def test_confirm_enable_disable_and_activate_notify_backend_host(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    write_package(plugins, "synthetic-web", None, [])
    backend = _RecordingBackend()
    app = FastAPI()

    async def require_ready() -> str:
        return "test-token"

    register_plugin_manifest_routes(
        app,
        plugins,
        require_ready,
        lambda _request: True,
        ManualClock(CLOCK.now()),
        backend,  # type: ignore[arg-type]
    )
    with TestClient(app) as client:
        listed = client.get("/api/plugins").json()["plugins"][0]
        body = {
            "manifest_version": listed["manifest_version"],
            "package_sha256": listed["package_sha256"],
        }
        assert client.post("/api/plugins/synthetic-web/confirm", json=body).status_code == 200
        assert backend.enabled == ["synthetic-web"]

        assert (
            client.post(
                "/api/plugins/synthetic-web/enabled",
                json={"enabled": False},
            ).status_code
            == 200
        )
        assert backend.disabled == ["synthetic-web"]

        assert (
            client.post(
                "/api/plugins/synthetic-web/enabled",
                json={"enabled": True},
            ).status_code
            == 200
        )
        assert backend.enabled == ["synthetic-web", "synthetic-web"]

        assert (
            client.post(
                "/api/plugins/synthetic-web/activate",
                json={**body, "source": "user"},
            ).status_code
            == 200
        )
        assert backend.ensured == ["synthetic-web"]
