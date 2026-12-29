"""Windows 离线打包与独立包首次启动的回归检查。"""

import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import build_windows, release_source


@pytest.mark.skipif(sys.platform != "win32", reason="使用 Windows 目录联接模拟 uv 托管安装。")
@pytest.mark.parametrize(
    ("target", "accepted"),
    [
        ("cpython-3.13.18-windows-x86_64-none", True),
        ("cpython-3.12.18-windows-x86_64-none", False),
        ("cpython-3.13.18-windows-aarch64-none", False),
        ("cpython-3.13.18-linux-x86_64-gnu", False),
        ("cpython-3.13.dev-windows-x86_64-none", False),
    ],
)
def test_python_base_checks_junction_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, accepted: bool
) -> None:
    install = tmp_path / target
    install.mkdir()
    alias = tmp_path / "cpython-3.13-windows-x86_64-none"
    import_module("_winapi").CreateJunction(str(install), str(alias))
    monkeypatch.setattr(sys, "base_prefix", str(alias))
    assert build_windows._python_base() == (install.resolve() if accepted else None)


def test_runtime_excludes_environment_and_customizations(tmp_path: Path) -> None:
    base = tmp_path / "base"
    for name in (
        *build_windows.PYTHON_FILES,
        "Lib/os.py",
        "DLLs/_sqlite3.pyd",
        "Lib/site-packages/pip/__init__.py",
        "Lib/ensurepip/unused.py",
        "Lib/sitecustomize.py",
        "Scripts/pip.exe",
        "Lib/__pycache__/os.pyc",
    ):
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    with ZipFile(tmp_path / "test.zip", "x") as archive:
        build_windows._python(archive, base)
        assert set(archive.namelist()) == {
            *(f"runtime/{name}" for name in build_windows.PYTHON_FILES),
            "runtime/Lib/os.py",
            "runtime/DLLs/_sqlite3.pyd",
            "runtime/python313._pth",
        }
        assert archive.read("runtime/python313._pth").splitlines() == [
            b".",
            b"DLLs",
            b"Lib",
            b"Lib/site-packages",
        ]


def test_release_includes_its_own_windows_build_sources() -> None:
    assert {
        "scripts/build_windows.py",
        "scripts/verify_windows.py",
        "scripts/build-launcher.ps1",
        "scripts/PortableLaunch.cs",
        "scripts/release_source.py",
        "scripts/check_wheel.py",
        "uv.lock",
    } <= release_source.REQUIRED


@pytest.mark.cli_integration
@pytest.mark.skipif(sys.platform != "win32", reason="Requires the .NET Framework compiler.")
def test_portable_launcher_prepares_only_empty_homes(tmp_path: Path) -> None:
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    source = Path(__file__).resolve().parents[1] / "scripts/PortableLaunch.cs"
    fixture = tmp_path / "fixture.cs"
    fixture.write_text(
        """
using System;
using System.IO;
static class DesktopWindow {
    internal static string DataDirectory(string root) { return Path.Combine(root, "home"); }
    static int Main(string[] args) {
        string root = Environment.CurrentDirectory;
        string bridge = Environment.GetEnvironmentVariable("AUREUS_SNOWLUMA_DIR");
        int count = args.Length;
        if (!PortableLaunch.Prepare(root, ref args) || args.Length != count) return 1;
        if (Environment.GetEnvironmentVariable("AUREUS_HOME") != DataDirectory(root)) return 2;
        string expected = bridge ?? Path.Combine(root, "SnowLuma");
        return Environment.GetEnvironmentVariable("AUREUS_SNOWLUMA_DIR") == expected ? 0 : 3;
    }
}
""",
        encoding="utf-8",
    )
    executable = tmp_path / "test.exe"
    subprocess.run(
        [
            str(compiler),
            "/nologo",
            "/codepage:65001",
            "/reference:System.Windows.Forms.dll",
            f"/out:{executable}",
            str(fixture),
            str(source),
        ],
        check=True,
    )
    template = tmp_path / "config/identity.example.toml"
    template.parent.mkdir()
    template.write_bytes(b"sample")
    identity = tmp_path / "home/config/identity.toml"
    environment = {"SYSTEMROOT": os.environ["SYSTEMROOT"]}
    subprocess.run([executable, "--fake"], cwd=tmp_path, env=environment, check=True)
    assert identity.read_bytes() == b"sample"
    identity.write_bytes(b"existing")
    identity.with_name("models.toml").write_bytes(b"configured")
    environment["AUREUS_SNOWLUMA_DIR"] = str(tmp_path / "external")
    subprocess.run([executable], cwd=tmp_path, env=environment, check=True)
    assert identity.read_bytes() == b"existing"
