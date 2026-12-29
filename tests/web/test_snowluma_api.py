"""Management is a local host privilege, with no caller-supplied process details."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from aureus.common import AureusPaths, QQConfig
from aureus.core.snowluma import SnowLuma, SnowLumaStatus
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD

URL = "/api/snowluma"
ORIGIN = "http://127.0.0.1"
HEADERS = {"Origin": ORIGIN}


def test_control_permissions_and_strict_switch(tmp_path: Path) -> None:
    manager = Mock(spec=SnowLuma)
    manager.status.return_value = SnowLumaStatus(False, False, None, "已关闭", False)
    manager.set_enabled.return_value = SnowLumaStatus(True, True, None, "启动中", True)
    rig = ConfigRig(tmp_path, snowluma=manager)
    try:
        client = TestClient(rig.app, base_url=ORIGIN, client=("127.0.0.1", 50000))
        body = {"enabled": True}
        assert client.get(URL).status_code == 401
        assert client.put(URL, headers=HEADERS, json=body).status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        status = client.get(URL)
        assert status.headers["cache-control"] == "no-store"
        assert status.json() == {
            "enabled": False,
            "running": False,
            "console_url": None,
            "message": "已关闭",
            "restart_required": False,
        }
        assert client.put(URL, json=body).status_code == 403
        assert client.put(URL, headers={"Origin": "http://localhost"}, json=body).status_code == 403
        for invalid in ({"enabled": 1}, {**body, "path": "other"}, {**body, "console_url": "bad"}):
            assert client.put(URL, headers=HEADERS, json=invalid).status_code == 422
        remote = TestClient(rig.app, base_url=ORIGIN, client=("192.0.2.10", 50000))
        assert remote.post("/api/login", json={"password": GOOD}).status_code == 200
        assert remote.get(URL).status_code == 200
        manager.status.assert_called_with(local=False)
        assert remote.put(URL, headers=HEADERS, json=body).status_code == 403
        manager.set_enabled.assert_not_called()
        assert client.put(URL, headers=HEADERS, json=body).json()["restart_required"]
        manager.set_enabled.assert_called_once_with(True)
    finally:
        rig.close()


def test_installation_error_is_visible_without_local_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_SNOWLUMA_DIR", str(tmp_path / "missing-install"))
    manager = SnowLuma(AureusPaths(tmp_path), QQConfig())
    rig = ConfigRig(tmp_path, snowluma=manager)
    try:
        client = TestClient(rig.app, base_url=ORIGIN, client=("127.0.0.1", 50000))
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        response = client.put(URL, headers=HEADERS, json={"enabled": True})
        assert response.status_code == 409 and "安装" in response.json()["detail"]
        assert "missing-install" not in response.text
        assert not client.get(URL).json()["enabled"]
    finally:
        rig.close()
