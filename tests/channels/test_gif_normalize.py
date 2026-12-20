"""验证 QQ 发送前动图规范化、缓存哨兵与 QQChannel._send 线程集成。"""

import threading
from base64 import b64decode
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from typing import Any, cast

import pytest
from PIL import Image

from aureus.channels import gif_normalize
from aureus.channels.gif_normalize import (
    MAX_QQ_GIF_BYTES,
    MAX_QQ_GIF_DIMENSION,
    MAX_QQ_GIF_FRAMES,
    MIN_QQ_GIF_FRAME_MS,
    AnimatedMediaCache,
    normalize_animated_for_qq,
)
from aureus.channels.qq import QQChannel
from aureus.channels.web import HeartbeatHandle
from aureus.common import QQConfig
from aureus.heartbeat import MessageKind, MessageRoute, OutgoingMessage, VisibilityScope


def _make_static_image(fmt: str, size: tuple[int, int] = (32, 32), color: str = "blue") -> bytes:
    with Image.new("RGB", size, color) as image, BytesIO() as buffer:
        image.save(buffer, format=fmt)
        return buffer.getvalue()


def _make_animated_image(
    fmt: str,
    *,
    size: tuple[int, int] = (64, 64),
    frames: int = 4,
    duration: int | list[int] = 60,
    loop: int | None = 0,
) -> bytes:
    colors = ["red", "green", "blue", "yellow"]
    imgs = [Image.new("RGBA", size, colors[i % len(colors)]) for i in range(frames)]
    kwargs: dict[str, Any] = {
        "format": fmt,
        "save_all": True,
        "append_images": imgs[1:],
        "duration": duration,
    }
    if loop is not None:
        kwargs["loop"] = loop
    try:
        with BytesIO() as buffer:
            imgs[0].save(buffer, **kwargs)
            return buffer.getvalue()
    finally:
        for img in imgs:
            img.close()


def test_static_and_compliant_gif_passthrough() -> None:
    png = _make_static_image("PNG")
    jpeg = _make_static_image("JPEG")
    single_webp = _make_static_image("WEBP")
    compliant_gif = _make_animated_image("GIF", size=(120, 120), frames=5, duration=50, loop=0)

    assert len(compliant_gif) <= MAX_QQ_GIF_BYTES
    assert normalize_animated_for_qq(png) is png
    assert normalize_animated_for_qq(jpeg) is jpeg
    assert normalize_animated_for_qq(single_webp) is single_webp
    assert normalize_animated_for_qq(compliant_gif) is compliant_gif


def test_animated_webp_converted_to_gif() -> None:
    webp = _make_animated_image("WEBP", size=(80, 80), frames=4, duration=80, loop=0)
    result = normalize_animated_for_qq(webp)

    assert result is not webp
    assert result.startswith(b"GIF89a")
    with Image.open(BytesIO(result)) as img:
        assert img.format == "GIF"
        assert getattr(img, "is_animated", False) is True
        assert getattr(img, "n_frames", 1) == 4
        assert img.info.get("loop") == 0


def test_noncompliant_gif_normalized() -> None:
    # 1. 缺失 loop=0（设置 loop=1）
    finite_loop_gif = _make_animated_image("GIF", size=(64, 64), frames=3, duration=50, loop=1)
    # 2. 帧延迟为 0
    zero_duration_gif = _make_animated_image("GIF", size=(64, 64), frames=3, duration=0, loop=0)
    # 3. 超尺寸（800x800）
    oversize_gif = _make_animated_image("GIF", size=(800, 800), frames=3, duration=50, loop=0)
    # 4. 超帧数（150 帧）
    overframe_gif = _make_animated_image("GIF", size=(32, 32), frames=150, duration=40, loop=0)

    for raw in (finite_loop_gif, zero_duration_gif, oversize_gif, overframe_gif):
        normalized = normalize_animated_for_qq(raw)
        assert normalized is not raw
        assert len(normalized) <= MAX_QQ_GIF_BYTES
        with Image.open(BytesIO(normalized)) as img:
            assert img.format == "GIF"
            assert getattr(img, "is_animated", False) is True
            assert img.width <= MAX_QQ_GIF_DIMENSION
            assert img.height <= MAX_QQ_GIF_DIMENSION
            assert getattr(img, "n_frames", 1) <= MAX_QQ_GIF_FRAMES
            assert img.info.get("loop") == 0
            for index in range(getattr(img, "n_frames", 1)):
                img.seek(index)
                assert int(img.info.get("duration", 0)) >= MIN_QQ_GIF_FRAME_MS


def test_corrupted_image_raises_value_error() -> None:
    for bad in (b"", b"not-an-image", b"GIF89a synthetic broken payload"):
        with pytest.raises(ValueError):
            normalize_animated_for_qq(bad)


def test_cache_hits_and_sentinel(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = gif_normalize.normalize_animated_for_qq

    def spy(data: bytes) -> bytes:
        nonlocal calls
        calls += 1
        return original(data)

    monkeypatch.setattr(gif_normalize, "normalize_animated_for_qq", spy)
    cache = AnimatedMediaCache(max_items=2, max_bytes=1024 * 1024)

    png = _make_static_image("PNG")
    assert cache.prepare("static-key", png) is png
    assert cache.prepare("static-key", png) is png
    assert calls == 1
    assert cache._entries["static-key"] is None

    webp = _make_animated_image("WEBP", size=(48, 48), frames=3, duration=60, loop=0)
    first = cache.prepare("webp-key", webp)
    second = cache.prepare("webp-key", webp)
    assert first == second
    assert first.startswith(b"GIF89a")
    assert calls == 2
    assert cache._entries["webp-key"] == first

    # 超过 max_items=2 时淘汰最旧条目
    png2 = _make_static_image("PNG", color="green")
    cache.prepare("static-key-2", png2)
    assert "static-key" not in cache._entries


@pytest.mark.asyncio
async def test_qq_send_normalizes_animated_webp_in_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    webp = _make_animated_image("WEBP", size=(64, 64), frames=3, duration=70, loop=0)
    digest = "a" * 64
    main_thread = threading.current_thread()
    worker_threads: list[threading.Thread] = []

    channel = QQChannel(
        QQConfig(),
        None,
        cast(HeartbeatHandle, SimpleNamespace()),
        is_owner=lambda _: True,
        read_emoji=lambda key: webp if key == digest else None,
        allows_emoji_asset=lambda key: key == digest,
    )
    original_prepare = channel._prepare_outbound_image

    def spy_prepare(data: bytes, cache_key: str | None = None) -> bytes:
        worker_threads.append(threading.current_thread())
        return original_prepare(data, cache_key=cache_key)

    monkeypatch.setattr(channel, "_prepare_outbound_image", spy_prepare)

    sent_payloads: list[dict[str, Any]] = []
    fake_socket = cast(Any, object())
    monkeypatch.setattr(channel._transport, "socket", fake_socket, raising=False)
    monkeypatch.setattr(channel, "allows_inbox_conversation", lambda _key: True)
    monkeypatch.setattr(channel, "_allows_emoji", lambda _m, _r: True)

    async def fake_call(_socket: Any, method: str, params: dict[str, Any]) -> dict[str, Any]:
        sent_payloads.append({"method": method, "params": params})
        return {"message_id": 9001}

    monkeypatch.setattr(channel._transport, "call", fake_call)

    delivered: list[str] = []
    message = OutgoingMessage(
        channel="qq",
        content="",
        visibility=VisibilityScope.PRIVATE,
        kind=MessageKind.REPLY,
        recipient_id="2000",
        sender_name="小豆",
        emoji_digest=digest,
        confirm_platform_delivery=delivered.append,
    )
    route = MessageRoute("1000", "private", "2000", "3000")

    await channel._send(fake_socket, message, route, None, None)

    assert delivered == ["9001"]
    assert len(worker_threads) == 1
    assert worker_threads[0] is not main_thread
    assert len(sent_payloads) == 1
    segment = sent_payloads[0]["params"]["message"][0]
    assert segment["type"] == "image"
    file_field = segment["data"]["file"]
    assert file_field.startswith("base64://")
    sent_bytes = b64decode(file_field.removeprefix("base64://"))
    assert sent_bytes.startswith(b"GIF89a")
    with Image.open(BytesIO(sent_bytes)) as img:
        assert img.format == "GIF"
        assert getattr(img, "is_animated", False) is True
        assert img.info.get("loop") == 0

    # The image was prepared, then banned while the last source check was pending.
    async def revoke_before_delivery() -> bool:
        monkeypatch.setattr(channel, "_allows_emoji_asset", lambda _: False)
        return True

    failures: list[str] = []
    queued = replace(
        message,
        check_qq_source=revoke_before_delivery,
        report_delivery_failure=failures.append,
    )
    await channel._send(fake_socket, queued, route, None, None)
    assert failures and len(sent_payloads) == 1 and delivered == ["9001"]
