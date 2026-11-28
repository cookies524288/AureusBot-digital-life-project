"""启动器、托盘与浏览器使用相同的多帧矢量派生图标。"""

from pathlib import Path

from PIL import IcoImagePlugin, Image

ROOT = Path(__file__).resolve().parents[2]


def test_brand_icons_share_all_eight_frames_and_highlight() -> None:
    source = ROOT / "assets/logo/aureus-rounded.ico"
    assert source.read_bytes() == (ROOT / "aureus/web/static/aureus.ico").read_bytes()
    sizes = [16, 20, 24, 32, 48, 64, 128, 256]
    with Image.open(source) as icon:
        assert isinstance(icon, IcoImagePlugin.IcoImageFile)
        assert icon.ico.sizes() == {(size, size) for size in sizes}
        for size in sizes:
            frame = icon.ico.getimage((size, size)).convert("RGBA")
            corner = frame.getpixel((0, 0))
            plate = frame.getpixel((size // 2, size - 3))
            assert isinstance(corner, tuple) and corner[3] < 32
            assert isinstance(plate, tuple) and min(plate[:3]) > 210
            shine = frame.getpixel((size * 10 // 64, size * 9 // 64))
            assert isinstance(shine, tuple) and shine[2] > 232
            assert min(frame.getchannel("R").tobytes()) < 150
    launcher = (ROOT / "scripts/build-launcher.ps1").read_text(encoding="utf-8-sig")
    assert "assets\\logo\\aureus-rounded.ico" in launcher
    assert "/resource:$icon,Aureus.Tray.ico" in launcher and "/win32icon:$icon" in launcher
