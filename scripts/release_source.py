"""从本地 HEAD 生成并核验配套源码 ZIP；无参数时只在临时目录演练。"""

import argparse
import hashlib
import io
import os
import stat
import subprocess
import sys
import zlib
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

if __package__:
    from . import check_wheel
else:
    import check_wheel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOURCE_ZIP = "aureus/web/static/aureus-source.zip"
CONSOLE = "frontend/aureus-console"
# 只收录逐项确认的公开文档，避免本地任务、交接或历史归档随源码包发布。
PUBLIC_DOCUMENTS = {
    "LICENSE",
    "README.md",
    "README.en.md",
    "THIRD_PARTY.md",
    "docs/README.md",
    "docs/01-vision.md",
    "docs/02-architecture.md",
    "docs/03-subsystems.md",
    "docs/04-body-signals.md",
    "docs/05-people.md",
    "docs/06-safety.md",
    "docs/07-tech-stack.md",
    "docs/08-roadmap.md",
    "docs/09-glossary.md",
    "docs/10-decisions.md",
    "docs/11-dev-guide.md",
    "docs/12-kernel.md",
    "docs/13-references-and-migration.md",
    "docs/14-user-data.md",
    "docs/15-model-management.md",
    "docs/16-organ-architecture.md",
    "docs/17-neuroscience-optimization.md",
    "docs/18-neuroscience-completeness.md",
    "docs/19-code-review.md",
    "docs/default-home-cutover.md",
    "docs/windows-distribution.md",
    "docs/task-template.md",
    "docs/handbook/README.md",
    "docs/handbook/backend.md",
    "docs/handbook/behavior.md",
    "docs/handbook/config.md",
    "docs/handbook/console-audit.md",
    "docs/handbook/events.md",
    "docs/handbook/frontend.md",
    "docs/handbook/http.md",
    "docs/handbook/plugin-ui.md",
    "tests/memory/sources/memory.md",
    "tests/memory/sources/media.md",
    "tests/memory/sources/images.md",
    "tests/memory/sources/vision.md",
}
REQUIRED = {
    *PUBLIC_DOCUMENTS,
    "AGENTS.md",
    "CLAUDE.md",
    "预览界面.cmd",
    "预览实页.cmd",
    "aureus/builtin_plugins/meme-wiki/backend.py",
    "aureus/builtin_plugins/meme-wiki/entry.json",
    "aureus/builtin_plugins/meme-wiki/manifest.json",
    "aureus/builtin_plugins/meme-wiki/README.md",
    "aureus/builtin_plugins/welcome-panel/backend.py",
    "aureus/builtin_plugins/welcome-panel/entry.json",
    "aureus/builtin_plugins/welcome-panel/manifest.json",
    "aureus/builtin_plugins/welcome-panel/README.md",
    f"{CONSOLE}/examples/reading-list/manifest.json",
    f"{CONSOLE}/examples/reading-list/entry.json",
    f"{CONSOLE}/tests/plugin-descriptions.json",
    f"{CONSOLE}/tests/plugin-host/index.html",
    f"{CONSOLE}/tests/plugin-host/fixture.tsx",
    "pyproject.toml",
    "uv.lock",
    "alembic.ini",
    "migrations/env.py",
    "migrations/script.py.mako",
    "aureus/__main__.py",
    "aureus/web/static/startup-shell.html",
    "aureus/web/static/startup-theme.html",
    "aureus/web/static/console-NOTICES.txt",
    "aureus/web/static/console/build-manifest.json",
    "aureus/web/static/console/index.html",
    "aureus/web/static/ark-pixel-OFL.txt",
    "aureus/web/static/ark-pixel.woff2",
    "aureus/web/static/aureus.ico",
    "aureus/web/static/lucide-LICENSE.txt",
    "aureus/web/static/organ-tile.png",
    "assets/logo/aureus-rounded.ico",
    "config/aureus.example.toml",
    "config/identity.example.toml",
    "config/models.example.toml",
    "scripts/build_console.py",
    "scripts/launch_live_console.py",
    "scripts/console_notices.py",
    "scripts/build_icons.py",
    "scripts/build-launcher.ps1",
    "scripts/PortableLaunch.cs",
    "scripts/build_windows.py",
    "scripts/verify_windows.py",
    "scripts/check_wheel.py",
    "scripts/release_source.py",
    "scripts/DesktopRuntime.cs",
    "scripts/DesktopWindow.cs",
    "scripts/webview2/LICENSE.txt",
    "scripts/webview2/NOTICE.txt",
    "scripts/webview2/Microsoft.Web.WebView2.Core.dll",
    "scripts/webview2/Microsoft.Web.WebView2.WinForms.dll",
    "scripts/webview2/WebView2Loader.dll",
    "scripts/LauncherControl.cs",
    "scripts/LauncherPage.cs",
    "scripts/LauncherWindow.cs",
    "scripts/SupervisorPolicy.cs",
    "scripts/WindowsLauncher.cs",
    "scripts/WindowsLauncher.manifest",
    f"{CONSOLE}/index.html",
    f"{CONSOLE}/package.json",
    f"{CONSOLE}/package-lock.json",
    f"{CONSOLE}/tsconfig.json",
    f"{CONSOLE}/vite.config.ts",
    f"{CONSOLE}/live.config.ts",
    f"{CONSOLE}/preview/index.html",
    f"{CONSOLE}/preview/main.tsx",
    f"{CONSOLE}/preview/tune.css",
    f"{CONSOLE}/preview/vite.config.ts",
    f"{CONSOLE}/src/main.tsx",
    f"{CONSOLE}/src/lib/generated/api-types.ts",
    f"{CONSOLE}/src/lib/generated/openapi.json",
    f"{CONSOLE}/scripts/check-ui-guardrails.config.json",
    f"{CONSOLE}/scripts/check-ui-guardrails.mjs",
    f"{CONSOLE}/scripts/check-ui-guardrails.test.ts",
    f"{CONSOLE}/scripts/composition-css.mjs",
    f"{CONSOLE}/scripts/composition-dashboard.mjs",
    f"{CONSOLE}/scripts/composition-editing.mjs",
    f"{CONSOLE}/scripts/composition-entry.mjs",
    f"{CONSOLE}/scripts/composition-graph.mjs",
    f"{CONSOLE}/scripts/composition-graph-routes.mjs",
    f"{CONSOLE}/scripts/composition-graph.test.ts",
    f"{CONSOLE}/scripts/composition-inbox.mjs",
    f"{CONSOLE}/scripts/composition-learning.mjs",
    f"{CONSOLE}/scripts/composition-management.mjs",
    f"{CONSOLE}/scripts/composition-media.mjs",
    f"{CONSOLE}/scripts/composition-memory.mjs",
    f"{CONSOLE}/scripts/composition-owners.mjs",
    f"{CONSOLE}/scripts/composition-resources.mjs",
    f"{CONSOLE}/scripts/composition-rules.mjs",
    f"{CONSOLE}/scripts/composition-rules.test.ts",
    f"{CONSOLE}/scripts/composition-streams.mjs",
}


def _selected(name: str) -> bool:
    path = PurePosixPath(name)
    if name in REQUIRED:
        return True
    if any(part.startswith(".") or part in {"node_modules", "aureus_home"} for part in path.parts):
        return False
    if name.startswith("aureus/"):
        if path.suffix == ".py" or name == "aureus/plugins/marketplace_index.json":
            return True
        return path.parent == PurePosixPath("aureus/web/static/console/assets") and name.endswith(
            (".js", ".css", ".js.gz", ".css.gz")
        )
    if name.startswith("assets/logo/"):
        return path.suffix in {".ico", ".svg", ".png"}
    if name.startswith("migrations/versions/"):
        return path.suffix == ".py"
    if name.startswith((f"{CONSOLE}/src/", f"{CONSOLE}/tests/")):
        return path.suffix in {".ts", ".tsx", ".css", ".md", ".html"}
    return False


def _git(*args: str, data: bytes = b"") -> bytes:
    result = subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=PROJECT_ROOT,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        input=data,
        capture_output=True,
    )
    if result.returncode:
        raise ValueError(f"git {args[0]} 失败：{result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def _snapshot(commit: str, *, for_wheel: bool) -> dict[str, bytes]:
    objects: dict[str, bytes] = {}
    seen: set[str] = set()
    for row in _git("ls-tree", "-rz", commit).split(b"\0"):
        if not row:
            continue
        header, raw_name = row.split(b"\t", 1)
        mode, kind, identifier = header.split()
        name = raw_name.decode("utf-8")
        if not _selected(name):
            if for_wheel and check_wheel.is_runtime_file(name):
                raise ValueError(f"源码白名单遗漏已跟踪的运行文件：{name}")
            continue
        if mode not in {b"100644", b"100755"} or kind != b"blob":
            raise ValueError(f"源码必须为普通文件：{name}")
        if "\\" in name or ":" in name or name.casefold() in seen:
            raise ValueError(f"源码路径有歧义：{name}")
        seen.add(name.casefold())
        objects[name] = identifier
    missing = REQUIRED.difference(objects)
    if missing:
        raise ValueError(f"缺少关键输入：{', '.join(sorted(missing))}")
    for prefix in ("migrations/versions/", f"{CONSOLE}/tests/"):
        if not any(name.startswith(prefix) for name in objects):
            raise ValueError(f"缺少源码目录：{prefix}")
    request = b"".join(identifier + b"\n" for identifier in objects.values())
    batch = io.BytesIO(_git("cat-file", "--batch", data=request))
    files: dict[str, bytes] = {}
    for name, identifier in objects.items():
        returned, kind, size = batch.readline().split()
        if returned != identifier or kind != b"blob":
            raise ValueError(f"Git 对象不匹配：{name}")
        content = batch.read(int(size))
        if len(content) != int(size) or batch.read(1) != b"\n":
            raise ValueError(f"Git 对象读取不完整：{name}")
        if name in REQUIRED and not content.strip():
            raise ValueError(f"关键输入为空：{name}")
        files[name] = content
    return files


def _archive(path: Path, commit: str, files: dict[str, bytes], *, check: bool) -> None:
    if path.suffix.lower() != ".zip" or path.is_symlink():
        raise ValueError("配套源码必须使用非链接的 .zip 路径")
    stamp = f"git-commit: {commit}".encode("ascii")
    if not check:
        with ZipFile(path, "x") as archive:
            archive.comment = stamp
            for name, content in files.items():
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, content, compress_type=ZIP_DEFLATED)
    with ZipFile(path) as archive:
        if archive.comment != stamp:
            raise ValueError("源码包提交号不匹配")
        members = archive.infolist()
        if len(members) != len(files) or set(archive.namelist()) != files.keys():
            raise ValueError("源码包文件缺失、多余或重复")
        for member in members:
            regular = stat.S_ISREG(member.external_attr >> 16)
            if member.orig_filename != member.filename or not regular:
                raise ValueError(f"源码包文件类型或路径不符：{member.filename}")
            expected = files[member.filename]
            if member.file_size != len(expected) or archive.read(member) != expected:
                raise ValueError(f"源码包内容不符：{member.filename}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"配套源码核验通过：commit={commit} files={len(files)} SHA-256={digest}")


def _release_wheel(commit: str, files: dict[str, bytes], destination: Path | None) -> None:
    if destination is not None and (destination.exists() or destination.is_symlink()):
        raise ValueError(f"发行目录已存在：{destination}")
    with TemporaryDirectory(prefix="aureus-release-") as temporary:
        root = Path(temporary) / "project"
        output = Path(temporary) / "dist"
        output.mkdir()
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        archive = root / SOURCE_ZIP
        _archive(archive, commit, files, check=False)
        expected = {**files, SOURCE_ZIP: archive.read_bytes()}
        wheel = check_wheel.build_wheel(root, output)
        check_wheel.verify_wheel_bytes(wheel, expected)
        payload = wheel.read_bytes()
        if destination is not None:
            destination.mkdir()
            with (destination / wheel.name).open("xb") as stream:
                stream.write(payload)
        digest = hashlib.sha256(payload).hexdigest()
        print(f"发行包核验通过：{wheel.name} commit={commit} SHA-256={digest}")


def main(arguments: list[str] | None = None) -> int:
    """执行当前提交的离线配套源码检查。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--output", type=Path, metavar="FILE.zip", help="生成并核验，不覆盖已有文件")
    mode.add_argument("--check", type=Path, metavar="FILE.zip", help="只读核对现有包与当前 HEAD")
    mode.add_argument("--wheel", type=Path, metavar="DIR", help="新建目录输出已核验的发行 wheel")
    mode.add_argument("--check-wheel", action="store_true", help="临时构建并核验带源码的发行 wheel")
    options = parser.parse_args(arguments)
    try:
        commit = _git("rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
        for_wheel = options.wheel is not None or options.check_wheel
        files = _snapshot(commit, for_wheel=for_wheel)
        if for_wheel:
            _release_wheel(commit, files, options.wheel)
        elif options.output or options.check:
            _archive(options.output or options.check, commit, files, check=bool(options.check))
        else:
            with TemporaryDirectory() as directory:
                _archive(Path(directory) / "source.zip", commit, files, check=False)
    except (
        OSError,
        ValueError,
        BadZipFile,
        RuntimeError,
        zlib.error,
        subprocess.CalledProcessError,
    ) as error:
        print(f"配套源码核验失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
