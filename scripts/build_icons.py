"""从现有猫头矢量几何导出品牌资源；仅生成时使用本机 Chromium 和 Pillow。"""

import argparse
import subprocess
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "assets/logo"
SIZES = (16, 20, 24, 32, 48, 64, 128, 256)
SVG = "http://www.w3.org/2000/svg"


def rounded_vector() -> str:
    """保留原版轮廓，在圆角底板上添加左上高光。"""
    ET.register_namespace("", SVG)
    root = ET.parse(LOGO / "logo.svg").getroot()
    circle = root.find(f"{{{SVG}}}circle")
    assert circle is not None
    root.remove(circle)
    root.set("width", "64")
    root.set("height", "64")
    style = ET.Element(f"{{{SVG}}}style")
    style.text = (
        "@media(prefers-color-scheme:dark){.plate{fill:#2e3436}"
        "path[fill]{fill:#fdf6e3}g[stroke]{stroke:#fdf6e3}}"
    )
    root.insert(0, style)
    root.insert(
        1,
        ET.Element(
            f"{{{SVG}}}rect",
            {
                "class": "plate",
                "width": "64",
                "height": "64",
                "rx": "13",
                "fill": "#fdf6e3",
            },
        ),
    )
    root.insert(
        2,
        ET.Element(
            f"{{{SVG}}}rect",
            {
                "x": "6",
                "y": "5",
                "width": "8",
                "height": "8",
                "rx": "3",
                "fill": "white",
                "fill-opacity": ".55",
            },
        ),
    )
    return ET.tostring(root, encoding="unicode")


def encode(image: Image.Image, kind: str, **options: object) -> bytes:
    """在内存中完成编码；任何生成错误都早于覆盖仓库资源。"""
    stream = BytesIO()
    image.save(stream, format=kind, **options)
    return stream.getvalue()


def build(chrome: Path, output: Path) -> None:
    """用离线 Chromium 光栅化唯一矢量母版，再导出 ICO 的实际尺寸。"""
    vector = rounded_vector()
    light = ET.fromstring(vector)
    scheme = light.find(f"{{{SVG}}}style")
    assert scheme is not None
    light.remove(scheme)
    with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        folder = Path(temp)
        source = folder / "render.html"
        source.write_text(
            "<!doctype html><style>:root{color-scheme:light}body{margin:0}"
            "svg{display:block;width:1024px;height:1024px}</style>"
            + ET.tostring(light, encoding="unicode"),
            encoding="utf-8",
        )
        raster = folder / "master.png"
        subprocess.run(
            [
                str(chrome),
                "--headless=new",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-component-update",
                "--no-first-run",
                "--hide-scrollbars",
                "--proxy-server=http://127.0.0.1:1",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                f"--user-data-dir={folder / 'profile'}",
                "--default-background-color=00000000",
                "--force-device-scale-factor=1",
                "--window-size=1024,1024",
                f"--screenshot={raster}",
                source.as_uri(),
            ],
            check=True,
            timeout=30,
            capture_output=True,
        )
        with Image.open(raster) as master:
            assert master.size == (1024, 1024)
            frames = [
                master.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
                for size in SIZES
            ]
    ico = encode(
        frames[-1], "ICO", sizes=[frame.size for frame in frames], append_images=frames[:-1]
    )
    preview = Image.new("RGB", (sum(SIZES) + len(SIZES) * 14, 584), "#fdf6e3")
    draw = ImageDraw.Draw(preview)
    draw.rectangle((0, 292, preview.width, 584), fill="#2e3436")
    for index, frame in enumerate(frames):
        left = sum(SIZES[:index]) + index * 14 + 7
        for top, ink in ((0, "#111111"), (292, "#fdf6e3")):
            preview.paste(frame, (left, top + 8), frame)
            draw.text((left, top + 266), str(frame.width), fill=ink)
    products = {
        "assets/logo/logo-rounded-vector.svg": vector.encode(),
        "assets/logo/aureus-rounded.ico": ico,
        "assets/logo/logo-rounded-256.png": encode(frames[-1], "PNG"),
        "aureus/web/static/aureus.ico": ico,
        "assets/logo/previews/logo-rounded-sizes.png": encode(preview, "PNG"),
    }
    for name, data in products.items():
        dest = output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=dest.parent, delete=False) as stage:
            stage.write(data)
        Path(stage.name).replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.chrome, args.output)
