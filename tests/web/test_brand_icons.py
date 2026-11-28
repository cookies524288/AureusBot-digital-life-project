"""启动器、托盘与浏览器使用相同的多帧矢量派生图标。"""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import IcoImagePlugin, Image

from scripts import build_icons

ROOT = Path(__file__).resolve().parents[2]
SIZES = (16, 20, 24, 32, 48, 64, 128, 256)


def test_vector_preserves_cat_geometry_on_rounded_plate() -> None:
    ns = {"svg": "http://www.w3.org/2000/svg"}
    original = ET.parse(ROOT / "assets/logo/logo.svg").getroot()
    vector = (ROOT / "assets/logo/logo-rounded-vector.svg").read_text(encoding="utf-8")
    assert build_icons.rounded_vector() == vector
    rounded = ET.fromstring(vector)
    assert rounded.get("viewBox") == "0 0 64 64"
    [plate] = rounded.findall("svg:rect", ns)
    assert [plate.get(key) for key in ("width", "height", "rx")] == ["64", "64", "13"]
    [gloss] = rounded.findall("svg:path[@class='gloss']", ns)
    assert gloss.get("fill") == "none" and gloss.get("stroke") == "url(#gloss)"
    assert 2 <= float(gloss.attrib["stroke-width"]) <= 3
    rounded.remove(gloss)
    assert [path.attrib for path in rounded.findall(".//svg:path", ns)] == [
        path.attrib for path in original.findall(".//svg:path", ns)
    ]


def test_brand_icons_share_all_eight_frames_and_highlight() -> None:
    source = ROOT / "assets/logo/aureus-rounded.ico"
    assert source.read_bytes() == (ROOT / "aureus/web/static/aureus.ico").read_bytes()
    with Image.open(source) as icon:
        assert isinstance(icon, IcoImagePlugin.IcoImageFile)
        assert icon.ico.sizes() == {(size, size) for size in SIZES}
        for size in SIZES:
            frame = icon.ico.getimage((size, size)).convert("RGBA")
            corner = frame.getpixel((0, 0))
            plate = frame.getpixel((size // 2, size - 3))
            assert isinstance(corner, tuple) and corner[3] < 32
            assert isinstance(plate, tuple) and min(plate[:3]) > 210
            assert min(frame.getchannel("R").tobytes()) < 150
        with Image.open(ROOT / "assets/logo/logo-rounded-256.png") as png:
            assert png.size == (256, 256)
            assert png.tobytes() == icon.ico.getimage(png.size).tobytes()
    launcher = (ROOT / "scripts/build-launcher.ps1").read_text(encoding="utf-8-sig")
    assert "assets\\logo\\aureus-rounded.ico" in launcher
    assert "/resource:$icon,Aureus.Tray.ico" in launcher and "/win32icon:$icon" in launcher


def test_preview_shows_localized_edge_gloss_in_both_schemes() -> None:
    with Image.open(ROOT / "assets/logo/previews/logo-rounded-sizes.png") as preview:
        assert preview.size == (700, 584)
        for top, plate_blue, minimum_lift in ((8, 227, 7), (300, 54, 25)):
            left = 7
            for size in SIZES:
                blue = preview.crop((left, top, left + size, top + size)).getchannel("B").tobytes()
                sample = range(max(1, size * 3 // 64), size * 10 // 64 + 1)
                lift = max(
                    blue[row * size + col] - blue[row * size + size - 1 - col]
                    for row in sample
                    for col in sample
                )
                assert minimum_lift <= lift < 90, (size, top)
                inset = (size * 9 // 64) * size + size * 10 // 64
                assert abs(blue[inset] - plate_blue) < 5, (size, top)
                left += size + 14


def test_failed_publication_keeps_previous_icons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "output"
    output.mkdir()
    (output / "first.ico").write_bytes(b"old")
    replace = Path.replace

    def locked(source: Path, target: Path) -> Path:
        if target == output / "locked.ico":
            raise PermissionError("locked")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(PermissionError, match="locked"):
        build_icons.publish(
            output, {name: b"new" for name in ("first.ico", "new.png", "locked.ico")}
        )
    assert list(output.iterdir()) == [output / "first.ico"]
    assert (output / "first.ico").read_bytes() == b"old"
