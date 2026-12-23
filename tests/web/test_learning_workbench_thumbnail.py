"""缩略图命中直出缓存文件，未命中 202 后台生成，登录校验先于条件请求（D211）。"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

import aureus.memory.emoji_thumbnails as thumbnail_module
from aureus.common import ManualClock
from aureus.memory import EmojiStore
from aureus.memory.emoji import EmojiRecord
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


def _upload(service: LearningWorkbench, color: str, description: str) -> tuple[EmojiRecord, str]:
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), color) as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        digest, _ = service.emojis.upload(buffer.getvalue(), registration_description=description)
    entry = service.emojis.catalog_entry(f"asset:{digest}")
    assert entry is not None
    identifier = service.emojis.workbench_ids((entry.entry_key,))[entry.entry_key]
    return entry, f"/api/webui/emoji/{identifier}/thumbnail"


def _render_now(service: LearningWorkbench, digest: str) -> None:
    assert service.emojis is not None
    data = service.emojis.read_catalog_media(digest)
    assert data is not None
    service.emojis.thumbnails.render(digest, data)


def _wait_cached(service: LearningWorkbench, digest: str, timeout: float = 3.0) -> None:
    assert service.emojis is not None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if service.emojis.thumbnails.cached_path(digest) is not None:
            return
        time.sleep(0.01)
    raise AssertionError("缩略图没有在期限内生成")


def _wait_for(condition: Callable[[], bool], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("条件没有在期限内成立")


def test_thumbnail_hit_does_not_hash_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = _client(tmp_path, lambda: True)
    entry, url = _upload(service, "orange", "缩略图")
    assert entry.digest is not None
    _render_now(service, entry.digest)
    assert service.emojis is not None
    path = service.emojis.thumbnails.cached_path(entry.digest)
    assert path is not None

    with client:
        response = client.get(url)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-cache"
    expected = sha256(
        f"{path.name}:{path.stat().st_size}:{path.stat().st_mtime_ns}".encode()
    ).hexdigest()
    assert response.headers["etag"] == f'"{expected}"'
    assert response.headers["content-type"] == "image/webp"

    def forbidden(_digest: str) -> bytes | None:
        raise AssertionError("缓存命中仍读取了原图")

    monkeypatch.setattr(service.emojis, "read_catalog_media", forbidden)
    with client:
        cached = client.get(url)
    assert cached.status_code == 200 and cached.content == response.content


@pytest.mark.parametrize("format_name", ["PNG", "JPEG", "GIF", "WEBP"])
def test_original_image_matches_declared_format(tmp_path: Path, format_name: str) -> None:
    client, service = _client(tmp_path, lambda: True)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "blue") as image, BytesIO() as buffer:
        image.save(buffer, format_name)
        original = buffer.getvalue()
    digest, _ = service.emojis.upload(original, registration_description="合成图片")
    key = f"asset:{digest}"
    identifier = service.emojis.workbench_ids((key,))[key]
    path = "/api/webui/emoji/{identifier}/thumbnail"
    url = path.format(identifier=identifier) + "?original=true"
    with client:
        contract = client.get("/openapi.json").json()["paths"][path]["get"]["responses"]
        assert set(contract["200"]["content"]) == {
            "image/png",
            "image/jpeg",
            "image/gif",
            "image/webp",
        }
        assert contract["202"]["content"] == contract["304"]["content"] == {}
        response = client.get(url)
        mime = response.headers["content-type"]
        assert mime == f"image/{format_name.lower()}"
        assert contract["200"]["content"][mime]["schema"] == {"type": "string", "format": "binary"}
        assert response.content == original
        assert response.headers["cache-control"] == "private, no-cache"
        unchanged = client.get(url, headers={"If-None-Match": response.headers["etag"]})
        assert unchanged.status_code == 304 and unchanged.content == b""


def test_thumbnail_304(tmp_path: Path) -> None:
    client, service = _client(tmp_path, lambda: True)
    entry, url = _upload(service, "brown", "指纹")
    assert entry.digest is not None
    _render_now(service, entry.digest)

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
    entry, url = _upload(service, "pink", "登录")
    assert entry.digest is not None
    _render_now(service, entry.digest)

    with client:
        first = client.get(url)
        assert first.status_code == 200
        active = False
        response = client.get(url, headers={"If-None-Match": first.headers["etag"]})

    assert response.status_code == 401


def test_thumbnail_missing_original_returns_404_even_with_cache(tmp_path: Path) -> None:
    client, service = _client(tmp_path, lambda: True)
    entry, url = _upload(service, "silver", "缺图")
    assert entry.digest is not None
    _render_now(service, entry.digest)
    (tmp_path / "media" / "attachments" / entry.digest).unlink()

    with client:
        assert client.get(url).status_code == 404


def test_thumbnail_miss_returns_202_and_generates_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = _client(tmp_path, lambda: True)
    entry, url = _upload(service, "teal", "后台")
    assert entry.digest is not None and service.emojis is not None
    cache = service.emojis.thumbnails
    started = Event()
    release = Event()
    calls: list[str] = []
    original_render = cache.render

    def blocked(digest: str, source: bytes) -> tuple[bytes, bool]:
        calls.append(digest)
        started.set()
        assert release.wait(3)
        return original_render(digest, source)

    monkeypatch.setattr(cache, "render", blocked)
    try:
        with client:
            first = client.get(url)
            assert first.status_code == 202
            assert first.content == b"" and "content-type" not in first.headers
            assert first.headers["retry-after"] == "1"
            assert started.wait(3), "后台没有开始生成"
            second = client.get(url)
            assert second.status_code == 202
        release.set()
        _wait_cached(service, entry.digest)
        with client:
            ready = client.get(url)
            assert ready.status_code == 200 and ready.headers["content-type"] == "image/webp"
    finally:
        release.set()
        cache.close()

    assert calls == [entry.digest]


def test_thumbnail_generation_failure_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client, service = _client(tmp_path, lambda: True)
    entry, url = _upload(service, "maroon", "失败")
    assert entry.digest is not None and service.emojis is not None
    cache = service.emojis.thumbnails
    calls: list[str] = []

    def broken(digest: str, source: bytes) -> tuple[bytes, bool]:
        calls.append(digest)
        raise ValueError("内部细节不应进入日志")

    monkeypatch.setattr(cache, "render", broken)
    try:
        with caplog.at_level(logging.WARNING, logger=thumbnail_module.__name__):
            with client:
                assert client.get(url).status_code == 202
            _wait_for(lambda: len(calls) >= 1 and "表情缩略图生成失败" in caplog.text)
            with client:
                assert client.get(url).status_code == 202
            _wait_for(lambda: len(calls) >= 2)
    finally:
        cache.close()

    assert calls == [entry.digest, entry.digest]
    assert entry.digest[:12] in caplog.text
    assert "ValueError" in caplog.text
    assert "内部细节不应进入日志" not in caplog.text
