"""Exercise the portable ZIP page against the assembled, synthetic web app."""

import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from threading import Event
from typing import Any
from zipfile import ZipFile

import pytest

from aureus.core.data_management import apply_pending_import
from aureus.core.database_operation import database_operation_lock
from aureus.identity import IdentityService
from aureus.web import data_management_api
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD

EXPORTS = "/api/data-management/exports"
INSPECT = "/api/data-management/inspect"
IMPORT = "/api/data-management/import"
ORIGIN = {"origin": "http://testserver"}
ZIP = {**ORIGIN, "content-type": "application/zip"}
DEFAULTS = {"plugins": False, "logs": False}


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    app = ConfigRig(tmp_path)
    try:
        app.log_in()
        app.paths.runtime_config_file.write_text("config_version = 1\n", encoding="utf-8")
        yield app
    finally:
        app.close()


def _export(rig: ConfigRig, **options: bool) -> dict[str, Any]:
    result = rig.client.post(EXPORTS, json={**DEFAULTS, **options}, headers=ORIGIN)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    return result.json()


def _download(rig: ConfigRig, item: dict[str, Any]) -> bytes:
    download = rig.client.get(f"{EXPORTS}/{item['id']}")
    assert download.status_code == 200
    assert download.headers["cache-control"] == "no-store"
    assert download.headers["content-type"] == "application/zip"
    assert item["filename"] in download.headers["content-disposition"]
    assert len(download.content) == item["size"]
    return download.content


def _inspect(rig: ConfigRig, package: bytes) -> dict[str, Any]:
    response = rig.client.post(INSPECT, content=package, headers=ZIP)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_require_ready_and_same_origin_for_transfer(tmp_path: Path) -> None:
    app = ConfigRig(tmp_path, password_set=False)
    try:
        for expected in (401, 403):
            assert app.client.get(EXPORTS).status_code == expected
            assert app.client.get(EXPORTS + "/unknown").status_code == expected
            assert app.client.post(EXPORTS, json=DEFAULTS, headers=ORIGIN).status_code == expected
            assert app.client.post(INSPECT, headers=ZIP).status_code == expected
            assert app.client.post(IMPORT, headers=ORIGIN).status_code == expected
            if expected == 401:
                app.log_in("admin")
    finally:
        app.close()


def test_reject_foreign_post_before_creating_files(rig: ConfigRig) -> None:
    foreign = {"origin": "http://elsewhere"}
    for path in (EXPORTS, INSPECT, IMPORT):
        response = rig.client.post(path, json=DEFAULTS, headers=foreign)
        assert response.status_code == 403
    assert rig.client.get(EXPORTS).json() == {"items": [], "pending": False}


def test_busy_export_does_not_publish_a_partial_package(rig: ConfigRig) -> None:
    with database_operation_lock(rig.paths.database_file):
        response = rig.client.post(EXPORTS, json=DEFAULTS, headers=ORIGIN)
        assert response.status_code == 409
        assert str(rig.paths.home) not in response.text
    assert not list((rig.paths.transfers_dir / "exports").iterdir())


def test_web_lifespan_cleans_archives_without_a_history_request(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _inspect(rig, _download(rig, _export(rig)))
    rig.clock.advance(timedelta(hours=24))
    swept = Event()
    history = data_management_api.TransferFiles.history

    def observe(files: data_management_api.TransferFiles) -> data_management_api.ExportHistory:
        result = history(files)
        swept.set()
        return result

    monkeypatch.setattr(data_management_api.TransferFiles, "history", observe)
    with rig.client:
        assert swept.wait(timeout=5)
    assert not list(rig.paths.transfers_dir.rglob("*.zip"))


def test_history_tracks_renewed_lifetime_and_expires_unused_uploads(rig: ConfigRig) -> None:
    first = _export(rig)
    assert first["filename"] == f"Aureus-{rig.clock.now():%Y%m%d-%H%M%S}-{first['id'][:6]}.zip"
    rig.clock.advance(timedelta(hours=1))
    second = _export(rig)
    initial = rig.client.get(EXPORTS)
    assert initial.headers["cache-control"] == "no-store"
    assert initial.json() == {"items": [second, first], "pending": False}
    _inspect(rig, _download(rig, second))
    rig.clock.advance(timedelta(hours=22))
    _download(rig, first)
    rig.clock.advance(timedelta(hours=2))
    remaining = rig.client.get(EXPORTS).json()["items"]
    assert len(remaining) == 1 and remaining[0]["id"] == first["id"]
    assert remaining[0]["created_at"] == first["created_at"]
    assert datetime.fromisoformat(remaining[0]["expires_at"]) == rig.clock.now() + timedelta(
        hours=22
    )
    assert rig.client.get(f"{EXPORTS}/{second['id']}").status_code == 404
    folder = rig.paths.transfers_dir
    assert not list((folder / "uploads").iterdir())
    rig.clock.advance(timedelta(hours=22))
    assert rig.client.get(f"{EXPORTS}/{first['id']}").status_code == 404
    assert not list((folder / "exports").iterdir())


def test_only_selectable_groups_and_confirmed_password_can_queue(rig: ConfigRig) -> None:
    for name in ("example", "alpha", "meme-wiki", "invalid_name"):
        plugin = rig.paths.plugins_dir / name
        plugin.mkdir(parents=True)
        (plugin / "entry.js").write_bytes(b"demo")
    (rig.paths.plugins_dir / "plugin-state.json").write_bytes(b"{}")
    (rig.paths.log_dir / "test.log").write_bytes(b"log")
    package = _download(rig, _export(rig))
    with ZipFile(BytesIO(package)) as archive:
        assert {"manifest.json", "data/aureus.db", "config/aureus.toml"} <= set(archive.namelist())
        assert "installed_plugins" not in json.loads(archive.read("manifest.json"))
        assert not any(
            path.startswith(("data/logs/", "plugins/", "data/transfers/"))
            or path == "config/web_password.argon2"
            for path in archive.namelist()
        )
    preview = _inspect(rig, package)
    assert set(preview["groups"]) == {"config", "data"}
    listed = _download(rig, _export(rig, plugins=True, logs=True))
    with ZipFile(BytesIO(listed)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["installed_plugins"] == ["alpha", "example"]
        assert "data/logs/test.log" in archive.namelist()
        assert not any(name.startswith("plugins/") for name in archive.namelist())
    preview = _inspect(rig, listed)
    assert set(preview["groups"]) == {"config", "data", "logs"}
    body = {**preview, "password": GOOD, "confirm": True}
    for changes in (
        {"groups": []},
        {"groups": ["plugins"]},
        {"groups": ["data", "data"]},
        {"groups": ["other"]},
        {"confirm": False},
        {"confirm": 1},
        {"password": ""},
        {"id": "../escape"},
        {"unknown": True},
    ):
        denied = rig.client.post(IMPORT, json={**body, **changes}, headers=ORIGIN)
        assert denied.status_code == 422 and GOOD not in denied.text
    wrong = rig.client.post(IMPORT, json={**body, "password": "wrong"}, headers=ORIGIN)
    assert wrong.status_code == 403 and "wrong" not in wrong.text
    assert not rig.client.get(EXPORTS).json()["pending"]
    rig.clock.advance(timedelta(hours=24))
    assert rig.client.post(IMPORT, json=body, headers=ORIGIN).status_code == 404


def test_invalid_or_oversized_upload_leaves_no_partial_file(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert rig.client.post(INSPECT, content=b"bad", headers=ORIGIN).status_code == 415
    broken = rig.client.post(INSPECT, content=b"bad", headers=ZIP)
    assert broken.status_code == 422 and str(rig.paths.home) not in broken.text
    monkeypatch.setattr(data_management_api, "_MAX_UPLOAD_BYTES", 5)
    assert rig.client.post(INSPECT, content=b"123456", headers=ZIP).status_code == 413
    assert not list((rig.paths.transfers_dir / "uploads").iterdir())


def test_confirmed_selection_is_restored_only_after_shutdown(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    config = rig.paths.runtime_config_file
    diary = rig.paths.diary_dir / "example.txt"
    try:
        rig.log_in()
        config.write_bytes(b"config_version = 1\n")
        diary.write_bytes(b"export")
        preview = _inspect(rig, _download(rig, _export(rig)))
        config.write_bytes(b'log_level = "INFO"\n')
        diary.write_bytes(b"current")
        body = {**preview, "password": GOOD, "groups": ["config"], "confirm": True}
        result = rig.client.post(IMPORT, json=body, headers=ORIGIN)
        assert result.status_code == 200 and result.json() == {"pending": True}
        assert rig.client.get(EXPORTS).json()["pending"]
        assert rig.client.post(IMPORT, json=body, headers=ORIGIN).status_code == 409
        assert config.read_bytes() == b'log_level = "INFO"\n'
    finally:
        rig.close()
    with IdentityService(rig.paths).acquire_lock():
        restored = apply_pending_import(rig.paths, rig.clock)
        assert restored is not None and restored.backup is not None
        assert config.read_bytes() == b"config_version = 1\n"
        assert diary.read_bytes() == b"current"
        assert apply_pending_import(rig.paths, rig.clock) is None
