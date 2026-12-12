"""D312 控制台构建、发布清单生成和校验。"""

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import zlib
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONSOLE_SOURCE = PROJECT_ROOT / "frontend/aureus-console"
CONSOLE_BUNDLE = PROJECT_ROOT / "aureus/web/static/console"
MANIFEST_NAME = "build-manifest.json"
_ASSET = r"[A-Za-z0-9_.-]+-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+"
_CHUNK = re.compile(rf"""(['"])((?:\./|/console/assets/|assets/){_ASSET})\1""")
_CSS_URL = re.compile(r"""url\(\s*(['"]?)([^)'"\s]+)\1\s*\)""")
_GZIP_SUFFIXES = {".js", ".css"}


class ConsoleBuildError(ValueError):
    """控制台发布包不完整或命令无法执行。"""


class _EntryAssets(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        relations = (values.get("rel") or "").lower().split()
        if tag == "script":
            value = values.get("src")
        elif tag == "link" and {"stylesheet", "modulepreload", "preload"}.intersection(relations):
            value = values.get("href")
        else:
            return
        if value:
            self.urls.append(value)


def _asset_reference(url: str, *, chunk: bool = False) -> str | None:
    parsed = urlsplit(url)
    if parsed.scheme or parsed.netloc:
        return None
    path = parsed.path
    for prefix in ("/console/assets/", "./assets/", "assets/"):
        if path.startswith(prefix):
            return path.removeprefix(prefix)
    if chunk and path.startswith("./"):
        return path[2:]
    return None


def _read(path: Path) -> bytes:
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ConsoleBuildError(f"缺少发布文件或文件类型不符：{path.name}")
    content = path.read_bytes()
    if not content:
        raise ConsoleBuildError(f"发布文件为空：{path.name}")
    return content


def _read_gzip(path: Path, original: bytes) -> bytes:
    content = _read(path)
    if len(content) >= len(original):
        raise ConsoleBuildError(f"gzip 文件必须小于原文件：{path.name}")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(content)) as compressed:
            decoded = compressed.read(len(original) + 1)
    except (OSError, EOFError, zlib.error) as error:
        raise ConsoleBuildError(f"gzip 文件无法解压：{path.name}") from error
    if decoded != original:
        raise ConsoleBuildError(f"gzip 文件与原文件内容不一致：{path.name}")
    return content


def verify_console_bundle(bundle: Path) -> dict[str, str]:
    """验证 HTML 及 Vite 输出的分块引用，并在有清单时验证摘要。"""
    index = _read(bundle / "index.html")
    parser = _EntryAssets()
    parser.feed(index.decode("utf-8"))
    parser.close()
    pending = [name for url in parser.urls if (name := _asset_reference(url)) is not None]
    if not {".js", ".css"} <= {Path(name).suffix for name in pending}:
        raise ConsoleBuildError("index.html 缺少 JS 或 CSS 入口引用。")

    assets = bundle / "assets"
    if assets.is_symlink() or assets.is_junction() or not assets.is_dir():
        raise ConsoleBuildError("发布包缺少 assets 目录。")
    unreferenced = {path.name for path in assets.iterdir()}
    hashes = {"index.html": hashlib.sha256(index).hexdigest()}
    while pending:
        name = pending.pop()
        key = "assets/" + name
        if key in hashes:
            continue
        if not re.fullmatch(_ASSET, name):
            raise ConsoleBuildError(f"发布资源路径或哈希文件名无效：{name}")
        path = assets / name
        content = _read(path)
        hashes[key] = hashlib.sha256(content).hexdigest()
        unreferenced.discard(name)
        gzip_name = name + ".gz"
        if path.suffix in _GZIP_SUFFIXES and gzip_name in unreferenced:
            sidecar = _read_gzip(assets / gzip_name, content)
            hashes[key + ".gz"] = hashlib.sha256(sidecar).hexdigest()
            unreferenced.remove(gzip_name)
        if path.suffix == ".js":
            urls = [match[2] for match in _CHUNK.finditer(content.decode("utf-8"))]
        elif path.suffix == ".css":
            urls = [match[2] for match in _CSS_URL.finditer(content.decode("utf-8"))]
        else:
            continue
        pending.extend(asset for url in urls if (asset := _asset_reference(url, chunk=True)))
    if unreferenced:
        raise ConsoleBuildError("发布包含未引用资源：" + "、".join(sorted(unreferenced)))

    manifest = bundle / MANIFEST_NAME
    if (manifest.exists() or manifest.is_symlink()) and json.loads(_read(manifest)) != {
        "version": 1,
        "files": hashes,
    }:
        raise ConsoleBuildError("发布清单与已验证文件的内容或路径不一致。")
    return hashes


def _write_gzip_assets(bundle: Path, files: dict[str, str]) -> None:
    for key in files:
        path = bundle / key
        if path.suffix not in _GZIP_SUFFIXES:
            continue
        original = _read(path)
        output = io.BytesIO()
        # 省略文件名和时间，确保重复构建得到相同字节。
        with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as compressed:
            compressed.write(original)
        content = output.getvalue()
        if len(content) < len(original):
            path.with_suffix(path.suffix + ".gz").write_bytes(content)


def _run(command: list[str], cwd: Path) -> None:
    print("[console-build] " + " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def build_console_bundle(source: Path, destination: Path) -> int:
    """依次检查源码，在同盘暂存、验证并替换整个发布包。"""
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if sys.platform == "win32" else "npm")
    if node is None or npm is None:
        raise ConsoleBuildError("未找到 Node.js 或 npm。")
    modules = source / "node_modules"
    if not modules.is_dir():
        raise ConsoleBuildError("缺少控制台依赖，请在 frontend/aureus-console 下运行 npm ci。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink() or destination.is_junction():
        raise ConsoleBuildError("发布目录必须是普通目录。")
    with TemporaryDirectory(prefix=".console-build-", dir=destination.parent) as directory:
        staging = Path(directory) / "bundle"
        _run([node, "node_modules/typescript/bin/tsc", "--noEmit"], source)
        _run([npm, "run", "check:ui"], source)
        _run([node, "node_modules/vitest/vitest.mjs", "run"], source)
        _run([node, "node_modules/vite/bin/vite.js", "build", "--outDir", str(staging)], source)
        _write_gzip_assets(staging, verify_console_bundle(staging))
        hashes = verify_console_bundle(staging)
        (staging / MANIFEST_NAME).write_text(
            json.dumps({"version": 1, "files": hashes}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        verify_console_bundle(staging)
        previous = Path(directory) / "previous"
        if destination.exists():
            destination.rename(previous)
        try:
            staging.rename(destination)
        except OSError:
            if previous.exists():
                previous.rename(destination)
            raise
    return len(hashes)


def compare_console_bundles(reference: Path, bundle: Path) -> int:
    """只读核对两个发布包的资产、根目录和清单字节。"""
    expected = verify_console_bundle(reference)
    actual = verify_console_bundle(bundle)
    differences = {
        key for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key)
    }
    for root in (bundle, reference):
        differences.update(
            path.name
            for path in root.iterdir()
            if path.name not in {"index.html", "assets", MANIFEST_NAME}
        )
    if _read(bundle / MANIFEST_NAME) != _read(reference / MANIFEST_NAME):
        differences.add(MANIFEST_NAME)
    if differences:
        raise ConsoleBuildError("控制台发布包不一致：" + "、".join(sorted(differences)))
    return len(actual)


def check_console_bundle(source: Path, bundle: Path) -> int:
    """独立重建并逐项比对，绝不替换待验收的发布包。"""
    from scripts.console_notices import console_notices

    console_notices(source, bundle.with_name("console-NOTICES.txt"))
    with TemporaryDirectory(prefix=".console-check-", dir=bundle.parent) as directory:
        rebuilt = Path(directory) / "bundle"
        build_console_bundle(source, rebuilt)
        return compare_console_bundles(rebuilt, bundle)


def main() -> int:
    """构建发布包、校验现有资源或比对源码构建。"""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-only", action="store_true", help="只校验现有发布包")
    mode.add_argument("--check", action="store_true", help="临时重建并核对现有发布包，不更新文件")
    args = parser.parse_args()
    try:
        if args.verify_only:
            count = len(verify_console_bundle(CONSOLE_BUNDLE))
        elif args.check:
            count = check_console_bundle(CONSOLE_SOURCE, CONSOLE_BUNDLE)
        else:
            count = build_console_bundle(CONSOLE_SOURCE, CONSOLE_BUNDLE)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"[console-build] {error}", file=sys.stderr)
        return 1
    print(f"[console-build] 已验证 {count} 个发布文件。")
    return 0


if __name__ == "__main__":
    if not __package__:
        sys.path.insert(0, str(PROJECT_ROOT))
    raise SystemExit(main())
