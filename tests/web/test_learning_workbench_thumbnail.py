"""缩略图缓存命中不读原图，并按内容指纹支持 ETag 与登录校验。"""

from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

from aureus.common import ManualClock
from aureus.memory import EmojiStore
from aureus.web.learning_workbench_api import register_learning_workbench_routes
from aureus.web.learning_workbench_service import LearningWorkbench


def _client(
    tmp_path: Path, session_is_active: Callable[[], bool]
) -> tuple[TestClient, LearningWorkbench]:
    clock = ManualClock(datetime(2026, 11, 24, tzinfo=UTC))
    emojis = EmojiStore(tmp_path / "emoji.db", tmp_path / "media", clock)
    emojis.open()
    service = LearningWorkbench(None, emojis, clock, lambda: {})

    async def ready(request: Request) -> str:
        if request.cookies.get("session") != "fixture":
            raise HTTPException(401)
        return "fixture"

    def origin(request: Request) -> bool:
        return request.headers.get("origin") == "http://testserver"

    def active(token: str) -> bool:
        return token == "fixture" and session_is_active()

    app = FastAPI()
    register_learning_workbench_routes(app, service, ready, origin, active)
    client = TestClient(app)
    client.cookies.set("session", "fixture")
    client.headers["Origin"] = "http://testserver"
    return client, service


def test_emoji_thumbnail_cache_hit_skips_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = True
    client, service = _client(tmp_path, lambda: active)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "orange") as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        digest, _ = service.emojis.upload(buffer.getvalue(), registration_description="缩略图")
    entry = service.emojis.catalog_entry(f"asset:{digest}")
    assert entry is not None
    identifier = service.emojis.workbench_ids((entry.entry_key,))[entry.entry_key]
    url = f"/api/webui/emoji/{identifier}/thumbnail"

    with client:
        first = client.get(url)
        assert first.status_code == 200
        assert first.headers["cache-control"] == "private, no-cache"
        etag = first.headers["etag"]
        assert etag == f'"{sha256(first.content).hexdigest()}"'

        def forbidden(digest: str) -> bytes | None:
            raise AssertionError(f"缓存命中仍读取了原图：{digest}")

        monkeypatch.setattr(service.emojis, "read_catalog_media", forbidden)
        cached = client.get(url)
        assert cached.status_code == 200 and cached.content == first.content


def test_emoji_thumbnail_etag_304(tmp_path: Path) -> None:
    client, service = _client(tmp_path, lambda: True)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "brown") as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        digest, _ = service.emojis.upload(buffer.getvalue(), registration_description="指纹")
    entry = service.emojis.catalog_entry(f"asset:{digest}")
    assert entry is not None
    identifier = service.emojis.workbench_ids((entry.entry_key,))[entry.entry_key]
    url = f"/api/webui/emoji/{identifier}/thumbnail"

    with client:
        first = client.get(url)
        assert first.status_code == 200
        etag = first.headers["etag"]
        unchanged = client.get(url, headers={"If-None-Match": etag})

    assert unchanged.status_code == 304
    assert unchanged.headers["etag"] == etag
    assert unchanged.headers["cache-control"] == "private, no-cache"
    assert unchanged.content == b""


def test_emoji_thumbnail_requires_session_before_304(tmp_path: Path) -> None:
    active = True
    client, service = _client(tmp_path, lambda: active)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "pink") as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        digest, _ = service.emojis.upload(buffer.getvalue(), registration_description="登录")
    entry = service.emojis.catalog_entry(f"asset:{digest}")
    assert entry is not None
    identifier = service.emojis.workbench_ids((entry.entry_key,))[entry.entry_key]
    url = f"/api/webui/emoji/{identifier}/thumbnail"

    with client:
        first = client.get(url)
        assert first.status_code == 200
        active = False
        response = client.get(url, headers={"If-None-Match": first.headers["etag"]})

    assert response.status_code == 401


def test_emoji_thumbnail_missing_original_returns_404_even_with_cache(tmp_path: Path) -> None:
    client, service = _client(tmp_path, lambda: True)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "silver") as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        digest, _ = service.emojis.upload(buffer.getvalue(), registration_description="缺图")
    entry = service.emojis.catalog_entry(f"asset:{digest}")
    assert entry is not None
    identifier = service.emojis.workbench_ids((entry.entry_key,))[entry.entry_key]
    url = f"/api/webui/emoji/{identifier}/thumbnail"

    with client:
        assert client.get(url).status_code == 200
        assert service.emojis.thumbnails.cached(digest) is not None
        (tmp_path / "media" / "attachments" / digest).unlink()
        assert client.get(url).status_code == 404
