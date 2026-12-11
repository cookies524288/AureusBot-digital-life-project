"""控制台梗百科接口的启用范围及同步失败反馈。"""

from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.memory.meme_wiki import MemeWiki
from aureus.web.meme_wiki_api import register_meme_wiki_routes
from tests.plugins.helpers import CLOCK


def test_catalog_status_settings_and_update_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()

    async def ready() -> str:
        return "test"

    register_meme_wiki_routes(
        app,
        MemeWiki(tmp_path / "aureus.db"),
        CLOCK,
        ready,
        lambda req: req.headers.get("origin") == "http://testserver",
    )
    with TestClient(app) as client:
        path = "/api/memes/catalog"
        headers = {"Origin": "http://testserver"}
        assert client.get(path).json()["count"] == 0
        body = {"enabled": True, "auto_update": False}
        assert client.put(path, json=body).status_code == 403
        assert client.post(path + "/update", headers=headers).status_code == 409
        assert client.put(path, headers=headers, json=body).json()["enabled"]

        def unavailable(self: httpx.Client, url: str) -> httpx.Response:
            return httpx.Response(503, request=httpx.Request("GET", url))

        monkeypatch.setattr(httpx.Client, "get", unavailable)
        failed = client.post(path + "/update", headers=headers)
        assert failed.status_code == 502 and "503" in failed.json()["detail"]
        monkeypatch.undo()
        status = client.get(path).json()
        assert status["error"] == failed.json()["detail"] and status["version"] is None
