"""Exercise ordinary-image input preparation independently of model routing."""

from io import BytesIO

import pytest
from PIL import Image

from aureus.heartbeat.vision_image import prepare_vision_image


def _encoded(
    size: tuple[int, int], kind: str = "PNG", *, mode: str = "RGB", **options: object
) -> bytes:
    with Image.new(mode, size, "black") as image, BytesIO() as buffer:
        image.save(buffer, format=kind, **options)
        return buffer.getvalue()


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
def test_compact_4k_picture_preserves_bytes_and_mime(kind: str) -> None:
    data = _encoded((3840, 2160), kind)
    mime = "image/" + kind.lower()
    assert prepare_vision_image(data, mime, 512) == (data, mime)


def test_original_byte_boundary_and_oversized_encoded_input() -> None:
    data = _encoded((1200, 600), compress_level=0)
    assert len(data) > 1.5 * 1024**2
    threshold = len(data) / 1024**2
    assert prepare_vision_image(data, "image/png", 512, threshold_mb=threshold) == (
        data,
        "image/png",
    )
    for limit in (1.5, threshold - 1 / 1024**2, 0):
        resized, mime = prepare_vision_image(data, "image/png", 512, threshold_mb=limit)
        assert mime == "image/png" and len(resized) < len(data)
        with Image.open(BytesIO(resized)) as result:
            result.load()
            assert result.size == (512, 256)


@pytest.mark.parametrize("limit", [0, 1.5])
def test_large_png_below_side_limit_is_compressed_without_upscaling(limit: float) -> None:
    data = _encoded((1200, 600), compress_level=0)
    assert len(data) > 1.5 * 1024**2
    compressed, mime = prepare_vision_image(data, "image/png", 2048, threshold_mb=limit)
    assert mime == "image/png" and len(compressed) < len(data)
    with Image.open(BytesIO(compressed)) as image:
        image.load()
        assert image.size == (1200, 600)


def test_resizing_does_not_inflate_a_compact_monochrome_original() -> None:
    data = _encoded((2048, 1024), mode="1")
    resized, mime = prepare_vision_image(data, "image/png", 1024, threshold_mb=0)
    with Image.open(BytesIO(resized)) as image:
        image.load()
        assert mime == "image/png" and image.size == (1024, 512)
    assert len(resized) < len(data)


def test_reencoding_keeps_the_original_when_it_is_smaller() -> None:
    data = _encoded((128, 64), "JPEG", quality=10, optimize=True)
    assert prepare_vision_image(data, "image/jpeg", 512, threshold_mb=0) == (data, "image/jpeg")


@pytest.mark.parametrize("limit", [0, 1.5, 8])
def test_byte_gate_never_skips_pixel_decode(limit: float) -> None:
    damaged = _encoded((1200, 600), "JPEG")[:-64]
    with Image.open(BytesIO(damaged)) as header:
        header.verify()
    with pytest.raises(OSError):
        prepare_vision_image(damaged, "image/jpeg", 512, threshold_mb=limit)
