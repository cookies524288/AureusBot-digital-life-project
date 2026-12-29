"""从已核验的发行 wheel 构建并检查可移植的 Windows 桌面 ZIP 包。"""

import argparse
import hashlib
import io
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from . import release_source
else:
    import release_source

RUNTIME = "runtime"
PACKAGES = "runtime/Lib/site-packages"
PYTHON_FILES = (
    "python.exe",
    "pythonw.exe",
    "python3.dll",
    "python313.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "LICENSE.txt",
)


def _python_base() -> Path | None:
    # uv 的 3.13 短名可能是目录联接。校验和打包使用同一个带补丁版本的实际目录。
    base = Path(sys.base_prefix).resolve()
    if sys.platform != "win32" or not base.is_dir():
        return None
    if not re.fullmatch(r"cpython-3\.13\.[0-9]+-windows-x86_64-none", base.name):
        return None
    return base


def _python(archive: ZipFile, base: Path) -> None:
    # Only the clean uv-managed base supplies the interpreter and standard library.
    # Never follow the active virtual environment's scripts or third-party packages.
    for name in PYTHON_FILES:
        archive.write(base / name, f"{RUNTIME}/{name}")
    for directory, suffixes in (("DLLs", {".dll", ".pyd"}), ("Lib", {".py", ".txt"})):
        for root, folders, files in (base / directory).walk():
            folders[:] = [
                name
                for name in folders
                if name not in {"__pycache__", "site-packages", "ensurepip", "idlelib", "tkinter"}
            ]
            for filename in files:
                path = root / filename
                if path.suffix in suffixes and filename not in {
                    "sitecustomize.py",
                    "usercustomize.py",
                }:
                    archive.write(path, f"{RUNTIME}/{path.relative_to(base).as_posix()}")
    # Applies equally to pythonw, worker processes and the terminal interpreter.
    archive.writestr("runtime/python313._pth", ".\nDLLs\nLib\nLib/site-packages\n")


def _dependencies(project: Path, target: Path) -> None:
    requirements = target.parent / "runtime.txt"
    subprocess.run(
        [
            "uv",
            "export",
            "--offline",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--quiet",
            "--output-file",
            str(requirements),
        ],
        cwd=project,
        check=True,
    )
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--offline",
            "--python",
            sys.executable,
            "--no-deps",
            "--require-hashes",
            "--link-mode",
            "copy",
            "--target",
            str(target),
            "-r",
            str(requirements),
        ],
        cwd=project,
        check=True,
    )


def _assemble(temporary: Path, wheel: Path, base: Path) -> Path:
    project = temporary / "source"
    desktop = temporary / "desktop"
    dependencies = temporary / "dependencies"
    desktop.mkdir()
    with (
        ZipFile(wheel) as package,
        ZipFile(io.BytesIO(package.read(release_source.SOURCE_ZIP))) as source,
    ):
        source.extractall(project)
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(project / "scripts/build-launcher.ps1"),
            "-Portable",
            "-OutputPath",
            str(desktop / "Aureus.exe"),
        ],
        cwd=project,
        check=True,
    )
    _dependencies(project, dependencies)
    candidate = temporary / "Aureus.zip"
    with ZipFile(candidate, "x", ZIP_DEFLATED, compresslevel=3) as archive:
        _python(archive, base)
        for path in desktop.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(desktop))
        for name in sorted(release_source.PUBLIC_DOCUMENTS):
            archive.write(project / name, name)
        for path in (project / "config").glob("*.example.toml"):
            archive.write(path, path.relative_to(project))
        # uv's bin wrappers point to the build interpreter. Only module entry points ship.
        for path in dependencies.rglob("*"):
            name = path.relative_to(dependencies)
            if name.parts[0] not in {"bin", ".lock"} and path.is_file():
                archive.write(path, f"{PACKAGES}/{name.as_posix()}")
        with ZipFile(wheel) as package:
            for member in package.infolist():
                archive.writestr(f"{PACKAGES}/{member.filename}", package.read(member))
    return candidate


def _verify(candidate: Path, temporary: Path) -> None:
    relocated = temporary / "移动后 Aureus"
    with ZipFile(candidate) as archive:
        archive.extractall(relocated)
    environment = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "COMSPEC")}
    environment.update(
        PATH=str(Path(environment["SYSTEMROOT"]) / "System32"),
        USERPROFILE=str(temporary / "user"),
        TEMP=str(temporary),
        TMP=str(temporary),
    )
    subprocess.run(
        [
            str(relocated / RUNTIME / "python.exe"),
            "-I",
            "-B",
            "-X",
            "utf8",
            str(temporary / "source/scripts/verify_windows.py"),
        ],
        cwd=temporary,
        env=environment,
        check=True,
    )


def main(arguments: list[str] | None = None) -> int:
    """只发布已解压并核验通过的独立包，保留已有发行文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, metavar="FILE.zip")
    output = parser.parse_args(arguments).destination.absolute()
    base = _python_base()
    if base is None:
        parser.error("请使用 uv 托管的 Windows x64 CPython 3.13。")
    if output.suffix.lower() != ".zip" or output.exists() or output.is_symlink():
        parser.error("Choose a new .zip path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix="aureus-build-") as directory:
        temporary = Path(directory)
        dist = temporary / "wheel"
        if release_source.main(["--wheel", str(dist)]):
            return 1
        (wheel,) = dist.glob("*.whl")
        candidate = _assemble(temporary, wheel, base)
        _verify(candidate, temporary)
        with candidate.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        # Windows rename fails if another build has already published this name.
        candidate.rename(output)
        print(f"Verified Windows x64 package: {output} SHA-256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
