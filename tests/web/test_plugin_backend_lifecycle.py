"""3.141：确认、启停和显式打开要通知后端宿主。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.common import AureusPaths, ManualClock
from aureus.common.plugin_state import PluginStateFile
from aureus.plugins import PluginBackendHost
from aureus.plugins.runtime import PluginBackendSpec, SubprocessPluginRuntime
from aureus.web.plugin_ui import register_plugin_manifest_routes
from tests.plugins.helpers import CLOCK, make_host, write_package


class _RecordingBackend:
    state_change = staticmethod(nullcontext)

    def __init__(self) -> None:
        self.enabled: list[str] = []
        self.disabled: list[str] = []
        self.ensured: list[str] = []

    def status_for(self, plugin_id: str) -> None:
        return None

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


_PLUGIN = "startup-race"
_BACKEND = "def activate(context):\n    context.schedule.after(60, lambda: None)\n"


def _client(paths: AureusPaths, host: PluginBackendHost) -> TestClient:
    app = FastAPI()

    async def require_ready() -> str:
        return "test-token"

    register_plugin_manifest_routes(
        app,
        paths.plugins_dir,
        require_ready,
        lambda _request: True,
        CLOCK,
        host,
        paths.plugin_data_dir,
    )
    return TestClient(app)


def _listed(client: TestClient) -> dict[str, Any] | None:
    plugins = client.get("/api/plugins").json()["plugins"]
    return next((item for item in plugins if item["manifest"]["id"] == _PLUGIN), None)


@pytest.mark.parametrize("host", ["react", "iframe", "declarative"])
def test_unavailable_ui_keeps_independent_enabled_backend(tmp_path: Path, host: str) -> None:
    paths = AureusPaths(tmp_path)
    package = write_package(paths.plugins_dir, _PLUGIN, _BACKEND, ["schedule", "storage"])
    if host == "declarative":
        (package / "entry.json").write_bytes(b'{"schemaVersion":2}')
    else:
        manifest = json.loads((package / "manifest.json").read_bytes())
        manifest["ui"].update(host=host, entry="entry.js")
        (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (package / "entry.js").write_bytes(b"export {};")
    states = PluginStateFile(paths.plugins_dir, CLOCK)
    before = states.confirm(_PLUGIN, "1.0.0")
    runtime = make_host(paths, builtin_ids=frozenset(), clock=CLOCK)
    try:
        runtime.start()
        assert runtime.wait_until_settled(5)
        status = runtime.status_for(_PLUGIN)
        assert status and status.state == "running"
        assert len(runtime._scheduler._jobs) == 1
        with _client(paths, runtime) as client:
            listing = _listed(client)
            assert listing and listing["enabled"] and listing["trusted"]
            assert listing["compatible"] and not listing["ui_compatible"]
            assert listing["backend_permissions"] == ["schedule", "storage"]
            assert listing["backend_state"] == "running"
            body = {"manifest_version": "1.0.0", "package_sha256": before.package_sha256}
            result = client.post(f"/api/plugins/{_PLUGIN}/activate", json=body)
            assert result.status_code == 409
            assert runtime.status_for(_PLUGIN) == status
            assert len(runtime._scheduler._jobs) == 1
            assert states.read()[_PLUGIN] == before
            (package / "README.md").write_text("新版说明", encoding="utf-8")
            updated = _listed(client)
            assert updated and updated["backend_state"] == "unknown" and updated["package_changed"]
    finally:
        runtime.close()


@contextmanager
def _paused_startup(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[PluginBackendHost, Event, list[SubprocessPluginRuntime]]]:
    host = make_host(paths, builtin_ids=frozenset(), clock=CLOCK)
    discovered, resume = Event(), Event()
    discover = host._discover_specs
    starts: list[SubprocessPluginRuntime] = []
    start = SubprocessPluginRuntime.start

    def paused_discovery() -> list[PluginBackendSpec]:
        candidates = discover()
        assert [spec.plugin_id for spec in candidates] == [_PLUGIN]
        discovered.set()
        assert resume.wait(10)
        return candidates

    def record_start(runtime: SubprocessPluginRuntime) -> None:
        starts.append(runtime)
        start(runtime)

    monkeypatch.setattr(host, "_discover_specs", paused_discovery)
    monkeypatch.setattr(SubprocessPluginRuntime, "start", record_start)
    try:
        host.start()
        assert discovered.wait(5)
        yield host, resume, starts
    finally:
        resume.set()
        host.close()


@pytest.mark.parametrize("change", ["disable", "uninstall", "replace", "revoke"])
def test_startup_obeys_current_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    paths = AureusPaths(tmp_path)
    package = write_package(paths.plugins_dir, _PLUGIN, _BACKEND, ["schedule"])
    states = PluginStateFile(paths.plugins_dir, CLOCK)
    original = states.confirm(_PLUGIN, "1.0.0")
    endpoint = f"/api/plugins/{_PLUGIN}"
    with (
        _paused_startup(paths, monkeypatch) as (host, resume, starts),
        _client(paths, host) as client,
    ):
        if change == "disable":
            response = client.post(f"{endpoint}/enabled", json={"enabled": False})
            assert response.status_code == 200 and not response.json()["enabled"]
        elif change == "uninstall":
            remove = PluginStateFile.remove

            def resume_before_removal(state_file: PluginStateFile, plugin_id: str) -> bool:
                assert state_file.read()[plugin_id].enabled
                resume.set()
                assert host.wait_until_settled(5)
                return remove(state_file, plugin_id)

            monkeypatch.setattr(PluginStateFile, "remove", resume_before_removal)
            response = client.post(
                f"/api/marketplace/{_PLUGIN}/uninstall",
                json={"package_sha256": original.package_sha256},
            )
            assert response.status_code == 200 and not package.exists()
        elif change == "replace":
            (package / "backend.py").write_text(_BACKEND + "# replacement\n", encoding="utf-8")
            assert client.post(f"{endpoint}/enabled", json={"enabled": True}).status_code == 409
        else:
            assert states.remove(_PLUGIN)
        resume.set()
        assert host.wait_until_settled(5)
        listed = _listed(client)
        if change == "uninstall":
            assert listed is None
        else:
            assert listed is not None and not listed["enabled"]
            assert listed["trusted"] == (change == "disable")
            assert listed["package_changed"] == (change == "replace")
        assert not starts and not host.status() and not host._scheduler._jobs

    reopened = make_host(paths, builtin_ids=frozenset(), clock=CLOCK)
    try:
        reopened.start()
        assert reopened.wait_until_settled(5)
        with _client(paths, reopened) as client:
            assert _listed(client) == listed
            assert not starts and not reopened.status() and not reopened._scheduler._jobs
            if change == "uninstall":
                return
            assert listed is not None
            if change == "disable":
                response = client.post(f"{endpoint}/enabled", json={"enabled": True})
            else:
                response = client.post(
                    f"{endpoint}/confirm",
                    json={"manifest_version": "1.0.0", "package_sha256": listed["package_sha256"]},
                )
            assert response.status_code == 200 and response.json()["enabled"]
            assert len(starts) == 1 and len(reopened._scheduler._jobs) == 1
            process = starts[0]._process
            assert process is not None and process.poll() is None
            assert client.post(f"{endpoint}/enabled", json={"enabled": False}).status_code == 200
            status = reopened.status_for(_PLUGIN)
            assert status is not None and status.state == "stopped"
            assert process.poll() is not None and not reopened._scheduler._jobs
    finally:
        reopened.close()


def test_startup_preserves_explicit_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path)
    package = write_package(paths.plugins_dir, _PLUGIN, _BACKEND, ["schedule"])
    PluginStateFile(paths.plugins_dir, CLOCK).confirm(_PLUGIN, "1.0.0")
    with (
        _paused_startup(paths, monkeypatch) as (host, resume, starts),
        _client(paths, host) as client,
    ):
        (package / "backend.py").write_text(_BACKEND + "# replacement\n", encoding="utf-8")
        listed = _listed(client)
        assert listed is not None and listed["package_changed"]
        response = client.post(
            f"/api/plugins/{_PLUGIN}/confirm",
            json={"manifest_version": "1.0.0", "package_sha256": listed["package_sha256"]},
        )
        assert response.status_code == 200 and response.json()["enabled"]
        current = host.status_for(_PLUGIN)
        assert current is not None and current.state == "running" and current.pid is not None
        assert current.package_sha256 == listed["package_sha256"]
        resume.set()
        assert host.wait_until_settled(5)
        assert host.status_for(_PLUGIN) == current
        assert len(starts) == 1 and len(host._scheduler._jobs) == 1
