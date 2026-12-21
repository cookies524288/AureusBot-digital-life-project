"""Prepare bounded visual inputs without changing the stored originals."""

from io import BytesIO

from PIL import Image

from aureus.common import VisionConfig

from .emoji_recognition import prepare_emoji_image, verify_static_image

DEFAULT_IMAGE_SIDE = VisionConfig().image_max_side
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_IMAGE_PIXELS = 16_000_000
_MAX_STICKER_SIDE = 256


def prepare_sticker_thumbnail(data: bytes, mime: str, side: int) -> tuple[bytes, str]:
    """Apply sticker decode limits and keep GIF samples in chronological order."""
    _, data, mime = prepare_emoji_image(data, mime, upscale_frames=False)
    return _thumbnail(data, mime, min(side, _MAX_STICKER_SIDE))


def prepare_vision_image(
    data: bytes, mime: str, side: int, *, preserve_small: bool = False
) -> tuple[bytes, str]:
    """Keep GIF frame limits and validate small originals before passing them through."""
    if mime == "image/gif":
        _, data, mime = prepare_emoji_image(data, mime, upscale_frames=False)
    else:
        if not data or len(data) > _MAX_IMAGE_BYTES:
            raise ValueError("图片原件为空或超过大小限制。")
        verify_static_image(data, mime, _MAX_IMAGE_PIXELS)
    return _thumbnail(data, mime, side, preserve_small=preserve_small)


def _thumbnail(
    data: bytes, mime: str, side: int, *, preserve_small: bool = False
) -> tuple[bytes, str]:
    with Image.open(BytesIO(data)) as original:
        if preserve_small and max(original.size) <= side:
            original.load()
            return data, mime
        transparent = "A" in original.getbands() or "transparency" in original.info
        with original.convert("RGBA" if transparent else "RGB") as image:
            image.thumbnail((side, side), Image.Resampling.LANCZOS)
            image.info.clear()
            png = transparent or mime == "image/png"
            with BytesIO() as output:
                image.save(output, format="PNG" if png else "JPEG")
                return output.getvalue(), "image/png" if png else "image/jpeg"
