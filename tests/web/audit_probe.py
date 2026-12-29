"""Geometry and pixel checks for the isolated console audit."""

from pathlib import Path
from typing import cast

from PIL import Image, ImageChops, ImageDraw

from tests.web.browser_harness import Browser

_PROBE = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")


def inspect_layout(browser: Browser) -> list[dict[str, object]]:
    """Measure a settled scene without changing focus, scrolling or collecting text."""
    return cast(list[dict[str, object]], browser.evaluate(_PROBE))


def compare_images(actual: Path, reference: Path, diff: Path) -> dict[str, object]:
    """Count differing pixels, including regions present in only one capture."""
    with Image.open(actual) as current, Image.open(reference) as approved:
        width = max(current.width, approved.width)
        height = max(current.height, approved.height)
        common = (0, 0, min(current.width, approved.width), min(current.height, approved.height))
        delta = ImageChops.difference(
            current.crop(common).convert("RGBA"), approved.crop(common).convert("RGBA")
        )
        mask = Image.new("L", (width, height))
        mask.paste(255, (0, 0, *current.size))
        mask.paste(255, (0, 0, *approved.size))
        red, green, blue, alpha = delta.split()
        level = ImageChops.lighter(ImageChops.lighter(red, green), ImageChops.lighter(blue, alpha))
        mask.paste(level.point(lambda value: value * 255), common)
        changed = mask.histogram()[255]
        if changed:
            preview = Image.new("RGB", mask.size, "#222")
            preview.paste(current.convert("L"))
            preview.paste("#ff0077", (0, 0, width, height), mask)
            diff.parent.mkdir(parents=True, exist_ok=True)
            preview.save(diff)
        return {"changed": changed, "actual": list(current.size), "reference": list(approved.size)}


def contact_sheet(images: list[Path], output: Path) -> None:
    """Arrange screenshots with their stable scene names for visual review."""
    columns = min(4, len(images))
    cell_width, cell_height = 400, 300
    rows = (len(images) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell_width, rows * cell_height), "#484848")
    draw = ImageDraw.Draw(sheet)
    for index, source in enumerate(images):
        x, y = index % columns * cell_width, index // columns * cell_height
        draw.text((x + 8, y + 4), source.stem, fill="white")
        with Image.open(source) as image:
            image.thumbnail((cell_width - 16, cell_height - 30), Image.Resampling.LANCZOS)
            sheet.paste(image, (x + (cell_width - image.width) // 2, y + 22))
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output)
