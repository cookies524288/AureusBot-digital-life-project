"""合成登录验证 D111 工作台静态入口、离线依赖和路径边界。"""

import re
from pathlib import Path

from aureus.web.learning_assets import WORKBENCH_ROOT
from tests.web.config_rig import ConfigRig

ENTRY_FILES = ("index.html", "workbench.js", "workbench.css")


def _hashed_asset() -> str:
    return f"/learning-workbench/assets/{next((WORKBENCH_ROOT / 'assets').iterdir()).name}"


def test_entry_files_revalidate(tmp_path: Path) -> None:
    """入口文件按 ETag 协商，内容未变时返回 304 而不重下（D212）。"""
    rig = ConfigRig(tmp_path)
    try:
        rig.log_in()
        for asset in ENTRY_FILES:
            path = f"/learning-workbench/{asset}"
            response = rig.client.get(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "private, no-cache"
            assert response.headers["etag"]
            assert response.headers["x-content-type-options"] == "nosniff"
            assert "connect-src 'self'" in response.headers["content-security-policy"]
            again = rig.client.get(path, headers={"If-None-Match": response.headers["etag"]})
            assert again.status_code == 304
            assert again.content == b""
            assert again.headers["etag"] == response.headers["etag"]
            assert again.headers["cache-control"] == "private, no-cache"
    finally:
        rig.close()


def test_hashed_assets_immutable(tmp_path: Path) -> None:
    """assets/ 下带内容哈希的文件长期缓存（D212）。"""
    rig = ConfigRig(tmp_path)
    try:
        rig.log_in()
        path = _hashed_asset()
        response = rig.client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert response.headers["etag"]
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "connect-src 'self'" in response.headers["content-security-policy"]
        again = rig.client.get(path, headers={"If-None-Match": response.headers["etag"]})
        assert again.status_code == 304
        assert again.headers["cache-control"] == "private, max-age=31536000, immutable"
    finally:
        rig.close()


def test_assets_require_login(tmp_path: Path) -> None:
    """缓存策略不绕过登录检查。"""
    rig = ConfigRig(tmp_path)
    try:
        for path in ("/learning-workbench/", "/learning-workbench/workbench.js", _hashed_asset()):
            assert rig.client.get(path).status_code == 401
        rig.log_in()
        assert rig.client.get(_hashed_asset()).status_code == 200
    finally:
        rig.close()


def test_learning_workbench_requires_existing_login_and_serves_local_assets(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        path = "/learning-workbench/"
        assert rig.client.get(path).status_code == 401
        rig.log_in()
        response = rig.client.get(path)
        assert response.status_code == 200
        assert "Aureus 学习工作台" in response.text
        assert "connect-src 'self'" in response.headers["content-security-policy"]
        assets = re.findall(r'(?:src|href)="([^"]+)"', response.text)
        assert assets
        for asset in assets:
            assert asset.startswith(path)
            loaded = rig.client.get(asset)
            assert loaded.status_code == 200
            assert loaded.headers["cache-control"] == "private, no-cache"
        missing = rig.client.get(path + "missing.js")
        traversal = rig.client.get(path + "%2e%2e%2findex.html")
        assert missing.status_code == traversal.status_code == 404
    finally:
        rig.close()
