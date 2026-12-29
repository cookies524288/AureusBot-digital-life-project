"""Prepare bounded visual inputs without changing the stored originals.

Thumbnail policy adapted from MaiBot 1.4.8, src/chat/replyer/reply_prompt.py
(_resize_reply_image, GPL-3.0). Validation and GIF sampling remain local.
"""

from dataclasses import dataclass, field
from io import BytesIO
from typing import Literal

from PIL import Image, ImageOps

from aureus.common import VisionConfig

from .emoji_recognition import prepare_emoji_image, verify_static_image

DEFAULT_IMAGE_SIDE = VisionConfig().image_max_side
DEFAULT_IMAGE_THRESHOLD_MB = VisionConfig().image_compression_threshold_mb
_BYTES_PER_MB = 1024 * 1024
_MAX_IMAGE_BYTES = 8 * _BYTES_PER_MB
_MAX_IMAGE_PIXELS = 16_000_000
_MAX_STICKER_SIDE = 256
CHAT_THUMBNAIL_SIDE = 128
_THUMBNAIL_FRAMES = 4
_HIGH_DETAIL_FRAMES = 9


@dataclass(frozen=True)
class VisionVariant:
    """A disposable request-local image variant."""

    data: bytes = field(repr=False)
    mime: str
    tier: Literal["high", "thumbnail"]
    width: int
    height: int


def prepare_sticker_thumbnail(
    data: bytes, mime: str, side: int, *, thumbnail: bool = False
) -> tuple[bytes, str]:
    """Apply sticker decode limits and keep GIF samples in chronological order."""
    _, data, mime = prepare_emoji_image(
        data,
        mime,
        upscale_frames=False,
        max_frames=_THUMBNAIL_FRAMES if thumbnail else _HIGH_DETAIL_FRAMES,
    )
    return _thumbnail(data, mime, min(side, _MAX_STICKER_SIDE))


def prepare_vision_image(
    data: bytes, mime: str, side: int, *, threshold_mb: float = DEFAULT_IMAGE_THRESHOLD_MB
) -> tuple[bytes, str]:
    """D486 compares original encoded bytes before base64 or model-specific conversion."""
    if mime == "image/gif":
        _, data, mime = prepare_emoji_image(
            data, mime, upscale_frames=False, max_frames=_HIGH_DETAIL_FRAMES
        )
        return _thumbnail(data, mime, side)
    if not data or len(data) > _MAX_IMAGE_BYTES:
        raise ValueError("图片原件为空或超过大小限制。")
    verify_static_image(data, mime, _MAX_IMAGE_PIXELS)
    return _thumbnail(data, mime, side, threshold_bytes=threshold_mb * _BYTES_PER_MB)


def prepare_vision_thumbnail(
    data: bytes, mime: str, side: int = CHAT_THUMBNAIL_SIDE
) -> tuple[bytes, str]:
    """Prepare the disposable 128 px inline tier without the ordinary threshold."""
    if mime == "image/gif":
        _, data, mime = prepare_emoji_image(
            data, mime, upscale_frames=False, max_frames=_THUMBNAIL_FRAMES
        )
    else:
        if not data or len(data) > _MAX_IMAGE_BYTES:
            raise ValueError("Invalid image size")
        verify_static_image(data, mime, _MAX_IMAGE_PIXELS)
    return _thumbnail(data, mime, min(side, CHAT_THUMBNAIL_SIDE))


def prepare_vision_variant(
    data: bytes,
    mime: str,
    tier: Literal["high", "thumbnail"],
    side: int,
    *,
    threshold_mb: float = DEFAULT_IMAGE_THRESHOLD_MB,
    sticker: bool = False,
) -> VisionVariant:
    """Build one request-local variant and report its decoded dimensions."""
    if sticker:
        bound = side if tier == "high" else min(side, CHAT_THUMBNAIL_SIDE)
        payload, payload_mime = prepare_sticker_thumbnail(
            data, mime, bound, thumbnail=tier == "thumbnail"
        )
    elif tier == "high":
        payload, payload_mime = prepare_vision_image(data, mime, side, threshold_mb=threshold_mb)
    elif tier == "thumbnail":
        payload, payload_mime = prepare_vision_thumbnail(data, mime)
    else:
        raise ValueError(f"未知图片画质层级：{tier}")
    with Image.open(BytesIO(payload)) as image:
        width, height = image.size
    return VisionVariant(payload, payload_mime, tier, width, height)


def _thumbnail(
    data: bytes, mime: str, side: int, *, threshold_bytes: float | None = None
) -> tuple[bytes, str]:
    with Image.open(BytesIO(data)) as opened:
        if (
            threshold_bytes is None
            and max(opened.size) <= side
            and opened.getexif().get(274, 1) == 1
        ):
            opened.load()
            return data, mime
        original = ImageOps.exif_transpose(opened)
        try:
            if threshold_bytes is not None and len(data) <= threshold_bytes:
                # Header verification alone accepts some truncated images.
                original.load()
                return data, mime
            transparent = "A" in original.getbands() or "transparency" in original.info
            mode = "RGBA" if transparent else "RGB"
            if threshold_bytes is not None and mime == "image/png" and not transparent:
                # Preserve compact monochrome and palette images instead of expanding to RGB.
                mode = original.mode
            with original.convert(mode) as image:
                image.info.clear()
                png = transparent or mime == "image/png"
                image.thumbnail((side, side), Image.Resampling.LANCZOS)
                with BytesIO() as output:
                    image.save(output, format="PNG" if png else "JPEG")
                    if threshold_bytes is not None and output.tell() >= len(data):
                        return data, mime
                    return output.getvalue(), "image/png" if png else "image/jpeg"
        finally:
            if original is not opened:
                original.close()
