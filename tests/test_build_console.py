"""D312 控制台发布包核验和构建失败隔离。"""

import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import build_console, check, console_notices


def _bundle(path: Path) -> None:
    assets = path / "assets"
    assets.mkdir(parents=True)
    (path / "index.html").write_text(
        '<script type="module" src="/console/assets/index-12345678.js"></script>'
        '<link rel="stylesheet" href="./assets/index-12345678.css">'
        '<link rel="preload" href="/assets/ark-pixel.woff2">',
        encoding="utf-8",
    )
    (assets / "index-12345678.js").write_text('import("./route-12345678.js")', encoding="utf-8")
    (assets / "route-12345678.js").write_text("export {}", encoding="utf-8")
    (assets / "index-12345678.css").write_text(":root { color: black; }", encoding="utf-8")


@pytest.mark.parametrize(
    "scenario", ["same", "changed", "current_missing", "test_missing", "bytes"]
)
def test_plugin_console_preflight_compares_both_packages_without_building(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    current, independent = tmp_path / "current", tmp_path / "test"
    for root in (current, independent):
        _bundle(root)
        if root == independent and scenario == "changed":
            (root / "assets/route-12345678.js").write_bytes(b"export { }")
        hashes = build_console.verify_console_bundle(root)
        if scenario != f"{root.name}_missing":
            data = json.dumps({"version": 1, "files": hashes}, sort_keys=True)
            if root == independent and scenario == "bytes":
                data += "\n"
            (root / build_console.MANIFEST_NAME).write_bytes(data.encode())
        assert build_console.verify_console_bundle(root) == hashes
    monkeypatch.setattr(build_console, "CONSOLE_BUNDLE", current)
    monkeypatch.setenv("AUREUS_PLUGIN_TEST_CONSOLE", str(independent))
    monkeypatch.setattr(build_console, "build_console_bundle", lambda *_: pytest.fail("不得重建"))
    calls: list[str] = []

    def run(name: str, command: list[str]) -> bool:
        calls.append(name)
        return True

    monkeypatch.setattr(check, "run", run)
    assert check.main(["--all", "--release"]) == int(scenario != "same")
    assert bool(calls) == (scenario == "same")


def test_legacy_and_manifest_bundles(tmp_path: Path) -> None:
    _bundle(tmp_path)
    hashes = build_console.verify_console_bundle(tmp_path)
    assert set(hashes) == {
        "index.html",
        "assets/index-12345678.js",
        "assets/index-12345678.css",
        "assets/route-12345678.js",
    }
    manifest = tmp_path / build_console.MANIFEST_NAME
    assert not manifest.exists()
    manifest.write_text(json.dumps({"version": 1, "files": hashes}), encoding="utf-8")
    assert build_console.verify_console_bundle(tmp_path) == hashes
    (tmp_path / "assets/route-12345678.js").write_text(
        "export const changed = true", encoding="utf-8"
    )
    with pytest.raises(build_console.ConsoleBuildError, match="发布清单"):
        build_console.verify_console_bundle(tmp_path)


@pytest.mark.parametrize("name", ["index-12345678.js", "index-12345678.css", "route-12345678.js"])
def test_missing_references(tmp_path: Path, name: str) -> None:
    _bundle(tmp_path)
    (tmp_path / "assets" / name).unlink()
    with pytest.raises(build_console.ConsoleBuildError, match=name):
        build_console.verify_console_bundle(tmp_path)


def test_orphan_and_empty_asset(tmp_path: Path) -> None:
    _bundle(tmp_path)
    extra = tmp_path / "assets/extra-12345678.css"
    extra.write_bytes(b"unreferenced")
    with pytest.raises(build_console.ConsoleBuildError, match="未引用资源"):
        build_console.verify_console_bundle(tmp_path)
    extra.unlink()
    (tmp_path / "assets/index-12345678.css").write_bytes(b"")
    with pytest.raises(build_console.ConsoleBuildError, match="发布文件为空"):
        build_console.verify_console_bundle(tmp_path)


def test_gzip_sidecars_are_smaller_deterministic_and_manifested(tmp_path: Path) -> None:
    _bundle(tmp_path)
    original = b":root { color: black; }\n" * 100
    key = "assets/index-12345678.css"
    (tmp_path / key).write_bytes(original)
    hashes = build_console.verify_console_bundle(tmp_path)

    build_console._write_gzip_assets(tmp_path, hashes)
    sidecar_key = key + ".gz"
    sidecar = tmp_path / sidecar_key
    compressed = sidecar.read_bytes()
    assert len(compressed) < len(original)
    assert gzip.decompress(compressed) == original
    assert not list((tmp_path / "assets").glob("*.js.gz"))
    sidecar.unlink()
    build_console._write_gzip_assets(tmp_path, hashes)
    assert sidecar.read_bytes() == compressed

    expected = {**hashes, sidecar_key: hashlib.sha256(compressed).hexdigest()}
    manifest = tmp_path / build_console.MANIFEST_NAME
    manifest.write_text(json.dumps({"version": 1, "files": expected}), encoding="utf-8")
    assert build_console.verify_console_bundle(tmp_path) == expected
    sidecar.write_bytes(gzip.compress(original, mtime=1))
    with pytest.raises(build_console.ConsoleBuildError, match="发布清单"):
        build_console.verify_console_bundle(tmp_path)
    sidecar.unlink()
    with pytest.raises(build_console.ConsoleBuildError, match="发布清单"):
        build_console.verify_console_bundle(tmp_path)


@pytest.mark.parametrize(
    ("compressed", "error"),
    [
        (b"not gzip", "无法解压"),
        (gzip.compress(b"different"), "内容不一致"),
        (gzip.compress(b"x" * 1001), "内容不一致"),
        (gzip.compress(b"x" * 1000)[:-1], "无法解压"),
    ],
)
def test_invalid_gzip_content(tmp_path: Path, compressed: bytes, error: str) -> None:
    _bundle(tmp_path)
    asset = tmp_path / "assets/route-12345678.js"
    asset.write_bytes(b"x" * 1000)
    asset.with_suffix(".js.gz").write_bytes(compressed)
    with pytest.raises(build_console.ConsoleBuildError, match=error):
        build_console.verify_console_bundle(tmp_path)


def test_checked_staging_is_published_and_failed_build_isolated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source"
    (source / "node_modules").mkdir(parents=True)
    dest = tmp_path / "console"
    _bundle(dest)
    initial = build_console.verify_console_bundle(dest)
    commands: list[list[str]] = []
    monkeypatch.setattr(build_console.shutil, "which", lambda name: name)

    def simulate(command: list[str], cwd: Path) -> None:
        assert cwd == source
        commands.append(command)
        if "build" in command:
            staging = Path(command[-1])
            assert staging != dest
            _bundle(staging)
            (staging / "assets/index-12345678.css").write_bytes(b"")

    monkeypatch.setattr(build_console, "_run", simulate)
    with pytest.raises(build_console.ConsoleBuildError, match="发布文件为空"):
        build_console.build_console_bundle(source, dest)
    assert build_console.verify_console_bundle(dest) == initial
    assert not (dest / build_console.MANIFEST_NAME).exists()
    assert [command[-1] for command in commands[:3]] == ["--noEmit", "check:ui", "run"]

    def simulate_success(command: list[str], cwd: Path) -> None:
        assert cwd == source
        if "build" in command:
            staging = Path(command[-1])
            _bundle(staging)
            (staging / "assets/route-12345678.js").write_bytes(b"// comment\n" * 100)

    monkeypatch.setattr(build_console, "_run", simulate_success)
    assert build_console.build_console_bundle(source, dest) == len(initial) + 1
    assert (dest / build_console.MANIFEST_NAME).is_file()
    published = build_console.verify_console_bundle(dest)
    assert set(published) == {*initial, "assets/route-12345678.js.gz"}

    def simulate_command_failure(command: list[str], cwd: Path) -> None:
        assert cwd == source
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(build_console, "_run", simulate_command_failure)
    with pytest.raises(subprocess.CalledProcessError):
        build_console.build_console_bundle(source, dest)
    assert build_console.verify_console_bundle(dest) == published


@pytest.mark.parametrize(
    ("scenario", "error"),
    [
        ("same", ""),
        ("changed", "assets/route-12345678.js"),
        ("missing", "assets/route-12345678.js.gz"),
        ("extra", "obsolete.txt"),
        ("no_manifest", build_console.MANIFEST_NAME),
        ("manifest_bytes", build_console.MANIFEST_NAME),
        ("failed", "exit status"),
    ],
)
def test_check_compares_source_without_publishing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scenario: str,
    error: str,
) -> None:
    source = tmp_path / "source"
    (source / "node_modules").mkdir(parents=True)
    bundle = tmp_path / "console"
    monkeypatch.setattr(build_console, "CONSOLE_SOURCE", source)
    monkeypatch.setattr(build_console, "CONSOLE_BUNDLE", bundle)
    monkeypatch.setattr(build_console.shutil, "which", lambda name: name)
    monkeypatch.setattr(sys, "argv", ["build_console.py", "--check"])
    monkeypatch.setattr(console_notices, "console_notices", lambda *_: None)

    def simulate(command: list[str], cwd: Path) -> None:
        assert cwd == source
        if "build" in command:
            staging = Path(command[-1])
            _bundle(staging)
            if scenario == "failed":
                raise subprocess.CalledProcessError(1, command)
            if scenario == "changed":
                (staging / "assets/route-12345678.js").write_bytes(b"export { }")
            if scenario == "missing":
                (staging / "assets/route-12345678.js").write_bytes(b"// new\n" * 100)

    monkeypatch.setattr(build_console, "_run", simulate)
    _bundle(bundle)
    hashes = build_console.verify_console_bundle(bundle)
    if scenario != "no_manifest":
        data = json.dumps({"version": 1, "files": hashes}, indent=2, sort_keys=True)
        suffix = "\r\n" if scenario == "manifest_bytes" else "\n"
        (bundle / build_console.MANIFEST_NAME).write_bytes((data + suffix).encode())
    if scenario == "extra":
        (bundle / "obsolete.txt").write_bytes(b"obsolete")
    assert build_console.verify_console_bundle(bundle) == hashes

    def snapshot() -> dict[Path, tuple[bytes, int]]:
        return {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in bundle.rglob("*")
            if path.is_file()
        }

    before = snapshot()
    assert build_console.main() == int(bool(error))
    assert snapshot() == before
    assert error in capsys.readouterr().err


def test_notice_errors_block_rebuild_but_not_verify_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle = tmp_path / "console"
    _bundle(bundle)
    monkeypatch.setattr(build_console, "CONSOLE_SOURCE", tmp_path)
    monkeypatch.setattr(build_console, "CONSOLE_BUNDLE", bundle)
    monkeypatch.setattr(build_console, "build_console_bundle", lambda *_: pytest.fail("不得重建"))
    monkeypatch.setattr(sys, "argv", ["build_console.py", "--check"])
    assert build_console.main() == 1
    assert "package-lock.json" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["build_console.py", "--verify-only"])
    assert build_console.main() == 0


def test_check_and_verify_only_are_exclusive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["build_console.py", "--check", "--verify-only"])
    with pytest.raises(SystemExit, match="2"):
        build_console.main()
