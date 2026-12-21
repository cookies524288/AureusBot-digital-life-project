"""Prepare bounded visual inputs without changing the stored originals."""

from io import BytesIO

from PIL import Image

from aureus.common import VisionConfig

from .emoji_recognition import prepare_emoji_image, verify_static_image

DEFAULT_IMAGE_SIDE = VisionConfig().image_max_side
DEFAULT_IMAGE_THRESHOLD_MB = VisionConfig().image_compression_threshold_mb
_BYTES_PER_MB = 1024 * 1024
_MAX_IMAGE_BYTES = 8 * _BYTES_PER_MB
_MAX_IMAGE_PIXELS = 16_000_000
_MAX_STICKER_SIDE = 256


def prepare_sticker_thumbnail(data: bytes, mime: str, side: int) -> tuple[bytes, str]:
    """Apply sticker decode limits and keep GIF samples in chronological order."""
    _, data, mime = prepare_emoji_image(data, mime, upscale_frames=False)
    return _thumbnail(data, mime, min(side, _MAX_STICKER_SIDE))


def prepare_vision_image(
    data: bytes, mime: str, side: int, *, threshold_mb: float = DEFAULT_IMAGE_THRESHOLD_MB
) -> tuple[bytes, str]:
    """D486 compares original encoded bytes before base64 or model-specific conversion."""
    if mime == "image/gif":
        _, data, mime = prepare_emoji_image(data, mime, upscale_frames=False)
        return _thumbnail(data, mime, side)
    if not data or len(data) > _MAX_IMAGE_BYTES:
        raise ValueError("图片原件为空或超过大小限制。")
    verify_static_image(data, mime, _MAX_IMAGE_PIXELS)
    return _thumbnail(data, mime, side, threshold_bytes=threshold_mb * _BYTES_PER_MB)


def _thumbnail(
    data: bytes, mime: str, side: int, *, threshold_bytes: float | None = None
) -> tuple[bytes, str]:
    with Image.open(BytesIO(data)) as original:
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
