"""Exercise ordinary-image input preparation independently of model routing.

Deferred variant tests adapted from MaiBot 1.4.8,
pytests/maisaka/test_deferred_images.py (GPL-3.0).
"""

from io import BytesIO

import pytest
from PIL import Image

from aureus.heartbeat.vision_image import (
    prepare_vision_image,
    prepare_vision_thumbnail,
    prepare_vision_variant,
)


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


def test_inline_thumbnail_is_bounded_and_keeps_source_bytes() -> None:
    data = _encoded((1200, 600))
    thumbnail, mime = prepare_vision_thumbnail(data, "image/png")
    with Image.open(BytesIO(thumbnail)) as image:
        image.load()
        assert mime == "image/png" and max(image.size) <= 128
    variant = prepare_vision_variant(data, "image/png", "thumbnail", 512)
    assert variant.tier == "thumbnail"
    assert max(variant.width, variant.height) <= 128
    assert variant.data == thumbnail
    assert data == _encoded((1200, 600))


def test_inline_thumbnail_applies_exif_orientation_once() -> None:
    with Image.new("RGB", (80, 40), "black") as source, BytesIO() as buffer:
        exif = Image.Exif()
        exif[274] = 6
        source.save(buffer, format="JPEG", exif=exif)
        data = buffer.getvalue()
    thumbnail, _ = prepare_vision_thumbnail(data, "image/jpeg")
    with Image.open(BytesIO(thumbnail)) as image:
        assert image.size == (40, 80)


@pytest.mark.parametrize("limit", [0, 1.5, 8])
def test_byte_gate_never_skips_pixel_decode(limit: float) -> None:
    damaged = _encoded((1200, 600), "JPEG")[:-64]
    with Image.open(BytesIO(damaged)) as header:
        header.verify()
    with pytest.raises(OSError):
        prepare_vision_image(damaged, "image/jpeg", 512, threshold_mb=limit)


@pytest.mark.parametrize(
    ("mode", "dimensions", "expected"),
    [
        ("RGB", (1536, 768), (128, 64)),
        ("RGBA", (768, 1536), (64, 128)),
        ("RGBA", (1, 2000), (1, 128)),
        ("RGB", (2000, 1), (128, 1)),
        ("RGB", (64, 32), (64, 32)),
    ],
)
def test_detail_variants_and_deferred_work(
    mode: str,
    dimensions: tuple[int, int],
    expected: tuple[int, int],
) -> None:
    with Image.new(mode, dimensions, (12, 24, 36, 90)) as image, BytesIO() as output:
        image.save(output, format="PNG")
        data = output.getvalue()
        thumbnail = prepare_vision_variant(data, "image/png", "thumbnail", 512)
        high = prepare_vision_variant(data, "image/png", "high", 512)
        assert high.data == data == output.getvalue()
        assert (high.width, high.height) == dimensions
        assert (thumbnail.width, thumbnail.height) == expected
        if max(dimensions) <= 128:
            assert thumbnail.data == data
        with Image.open(BytesIO(thumbnail.data)) as decoded:
            assert decoded.mode == mode and decoded.size == expected
            if mode == "RGBA":
                assert decoded.getchannel("A").getextrema() == (90, 90)


@pytest.mark.parametrize("sticker", [False, True])
def test_gif_sheet_keeps_frame_order_before_reduction(sticker: bool) -> None:
    with (
        Image.new("RGB", (160, 80), "red") as first,
        Image.new("RGB", (160, 80), "blue") as second,
        BytesIO() as output,
    ):
        first.save(output, format="GIF", save_all=True, append_images=[second])
        data = output.getvalue()
    for variant, width in (
        (
            prepare_vision_variant(data, "image/gif", "high", 512, sticker=sticker),
            160,
        ),
        (prepare_vision_variant(data, "image/gif", "thumbnail", 512, sticker=sticker), 128),
    ):
        assert variant.width == width and variant.mime == "image/jpeg"
        with Image.open(BytesIO(variant.data)) as sheet:
            assert sheet.height == width
            top, bottom = sheet.getpixel((4, width // 4)), sheet.getpixel((4, 3 * width // 4))
            assert isinstance(top, tuple) and isinstance(bottom, tuple)
            assert top[0] > 240 and bottom[2] > 240


@pytest.mark.parametrize("sticker", [False, True])
def test_invalid_thumbnail_never_bypasses_validation(sticker: bool) -> None:
    for invalid in (b"", b"x" * (8 * 1024**2 + 1), _encoded((4001, 4000), mode="1")):
        with pytest.raises(ValueError):
            prepare_vision_variant(invalid, "image/png", "thumbnail", 512, sticker=sticker)


@pytest.mark.parametrize("sticker", [False, True])
def test_gif_grid_spans_playback_at_each_chat_tier(sticker: bool) -> None:
    frames = [Image.new("RGB", (200, 200), (i * 12,) * 3) for i in range(21)]
    with BytesIO() as output:
        frames[0].save(output, "GIF", save_all=True, append_images=frames[1:], duration=40)
        data = output.getvalue()
    high = prepare_vision_variant(data, "image/gif", "high", 512, sticker=sticker)
    thumb = prepare_vision_variant(data, "image/gif", "thumbnail", 512, sticker=sticker)
    for variant, dimension, columns in ((high, 256 if sticker else 512, 3), (thumb, 128, 2)):
        assert variant.width == variant.height == dimension
        with Image.open(BytesIO(variant.data)) as sheet:
            centers = [(2 * i + 1) * dimension // (2 * columns) for i in range(columns)]
            grays = sheet.convert("L").tobytes()
            samples = [grays[y * dimension + x] for y in centers for x in centers]
            assert samples[0] == 0 and samples[-1] == 240
            assert samples == sorted(set(samples))
            if columns == 2:
                assert samples == [0, 84, 156, 240]


def test_thumbnail_samples_by_delay_instead_of_frame_number() -> None:
    frames = [Image.new("RGB", (32, 32), (i * 30,) * 3) for i in range(8)]
    with BytesIO() as output:
        frames[0].save(
            output,
            "GIF",
            save_all=True,
            append_images=frames[1:],
            duration=[20, 500, 20, 20, 20, 20, 20, 20],
        )
        data, _ = prepare_vision_thumbnail(output.getvalue(), "image/gif")
    with Image.open(BytesIO(data)) as sheet:
        assert sheet.size == (64, 64)
        assert sheet.convert("L").getpixel((16, 48)) == 60
