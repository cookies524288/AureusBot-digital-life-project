"""从现有猫头矢量几何导出品牌资源；仅生成时使用本机 Chromium 和 Pillow。"""

import argparse
import subprocess
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "assets/logo"
SIZES = (16, 20, 24, 32, 48, 64, 128, 256)
SVG = "http://www.w3.org/2000/svg"
MASTER_SIZE = 1024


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
        'path[fill="#000"]{fill:#fdf6e3}g[stroke]{stroke:#fdf6e3}.gloss{opacity:.45}}'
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
    defs = ET.Element(f"{{{SVG}}}defs")
    gradient = ET.SubElement(
        defs,
        f"{{{SVG}}}linearGradient",
        {
            "id": "gloss",
            "gradientUnits": "userSpaceOnUse",
            "x1": "5",
            "y1": "5",
            "x2": "9",
            "y2": "9",
        },
    )
    for offset, opacity in (("0", ".70"), ("1", "0")):
        ET.SubElement(
            gradient,
            f"{{{SVG}}}stop",
            {"offset": offset, "stop-color": "white", "stop-opacity": opacity},
        )
    root.insert(1, defs)
    root.insert(
        3,
        ET.Element(
            f"{{{SVG}}}path",
            {
                "class": "gloss",
                "d": "M15 3H11C6.6 3 3 6.6 3 11v4",
                "fill": "none",
                "stroke": "url(#gloss)",
                "stroke-width": "2.4",
                "stroke-linecap": "round",
            },
        ),
    )
    return ET.tostring(root, encoding="unicode")


def encode(image: Image.Image, kind: str, **options: object) -> bytes:
    """在内存中完成编码；任何生成错误都早于覆盖仓库资源。"""
    stream = BytesIO()
    image.save(stream, format=kind, **options)
    return stream.getvalue()


def render_frames(chrome: Path, vector: str) -> tuple[list[Image.Image], list[Image.Image]]:
    """外链 SVG 继承各自 img 的配色方案，在同一张离线截图中分别渲染。"""
    with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        folder = Path(temp)
        (folder / "icon.svg").write_text(vector, encoding="utf-8")
        source = folder / "render.html"
        source.write_text(
            "<!doctype html><style>body{margin:0;display:flex}"
            f"img{{width:{MASTER_SIZE}px;height:{MASTER_SIZE}px}}</style>"
            '<img style="color-scheme:light" src="icon.svg">'
            '<img style="color-scheme:dark" src="icon.svg">',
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
                f"--window-size={2 * MASTER_SIZE},{MASTER_SIZE}",
                f"--screenshot={raster}",
                source.as_uri(),
            ],
            check=True,
            timeout=30,
            capture_output=True,
        )
        with Image.open(raster) as master:
            assert master.size == (2 * MASTER_SIZE, MASTER_SIZE)

            def frames(left: int) -> list[Image.Image]:
                square = master.crop((left, 0, left + MASTER_SIZE, MASTER_SIZE)).convert("RGBA")
                return [square.resize((size, size), Image.Resampling.LANCZOS) for size in SIZES]

            return frames(0), frames(MASTER_SIZE)


def publish(output: Path, products: dict[str, bytes]) -> None:
    """先暂存整套资源；目标文件被占用时还原此前已替换的文件。"""
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        folder = Path(temp)
        replaced: list[str] = []
        for name, data in products.items():
            target = output / name
            stage = folder / name
            stage.parent.mkdir(parents=True, exist_ok=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            stage.write_bytes(data)
            if target.exists():
                copyfile(target, stage.with_name(stage.name + ".bak"))
        try:
            for name in products:
                (folder / name).replace(output / name)
                replaced.append(name)
        except OSError:
            for name in reversed(replaced):
                backup = folder / (name + ".bak")
                if backup.exists():
                    backup.replace(output / name)
                else:
                    (output / name).unlink()
            raise


def build(chrome: Path, output: Path) -> None:
    """用离线 Chromium 光栅化唯一矢量母版，再导出 ICO 的实际尺寸。"""
    vector = rounded_vector()
    frames, dark_frames = render_frames(chrome, vector)
    ico = encode(
        frames[-1], "ICO", sizes=[frame.size for frame in frames], append_images=frames[:-1]
    )
    preview = Image.new("RGB", (sum(SIZES) + len(SIZES) * 14, 584), "#fdf6e3")
    draw = ImageDraw.Draw(preview)
    draw.rectangle((0, 292, preview.width, 584), fill="#2e3436")
    for row, top, ink in ((frames, 0, "#111111"), (dark_frames, 292, "#fdf6e3")):
        for index, frame in enumerate(row):
            left = sum(SIZES[:index]) + index * 14 + 7
            preview.paste(frame, (left, top + 8), frame)
            draw.text((left, top + 266), str(frame.width), fill=ink)
    products = {
        "assets/logo/logo-rounded-vector.svg": vector.encode(),
        "assets/logo/aureus-rounded.ico": ico,
        "assets/logo/logo-rounded-256.png": encode(frames[-1], "PNG"),
        "aureus/web/static/aureus.ico": ico,
        "assets/logo/previews/logo-rounded-sizes.png": encode(preview, "PNG"),
    }
    publish(output, products)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.chrome, args.output)
