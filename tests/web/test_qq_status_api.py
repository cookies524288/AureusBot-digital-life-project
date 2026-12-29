"""QQ 状态接口只暴露经核验连接状态和固定脱敏错误类别。"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.web.config_rig import ConfigRig


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    made = ConfigRig(
        tmp_path,
        qq_status=lambda: {
            "enabled": True,
            "connected": False,
            "account_id": "9000",
            "allowed_group_id": None,
            "last_error": "account_mismatch",
        },
    )
    made.log_in()
    yield made
    made.close()


def test_qq_status_requires_login(rig: ConfigRig) -> None:
    rig.client.cookies.clear()
    assert rig.client.get("/api/qq/status").status_code == 401


def test_qq_status_is_read_only_private_and_uncached(rig: ConfigRig) -> None:
    response = rig.client.get("/api/qq/status")

    assert response.status_code == 200
    assert response.json() == {
        "enabled": True,
        "connected": False,
        "account_id": "9000",
        "allowed_group_id": None,
        "last_error": "account_mismatch",
    }
    assert response.headers["cache-control"] == "no-store"
    assert rig.client.post("/api/qq/status").status_code == 405


def test_qq_status_without_qq_channel_is_unavailable(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        rig.log_in()
        response = rig.client.get("/api/qq/status")

        assert response.status_code == 200
        assert response.json() == {
            "available": False,
            "enabled": False,
            "connected": False,
            "last_error": None,
        }
    finally:
        rig.close()
