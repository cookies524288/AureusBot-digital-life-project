"""Python 依赖许可证清点的合成边界。"""

import hashlib
import json
import subprocess
import sys
from importlib import import_module, metadata
from pathlib import Path

import pytest

from scripts import python_notices


def _install(
    root: Path,
    name: str = "demo",
    version: str = "1.0",
    declaration: str = "License: MIT",
    records: tuple[str, ...] = (),
) -> Path:
    folder = root / f"{name}-{version}.dist-info"
    folder.mkdir()
    (folder / "METADATA").write_text(
        f"Name: {name}\nVersion: {version}\n{declaration}\n", encoding="utf-8"
    )
    (folder / "RECORD").write_text(
        "".join(f"{item},,\n" for item in (f"{folder.name}/METADATA", *records)), encoding="utf-8"
    )
    return folder


def _environment(
    root: Path, patch: pytest.MonkeyPatch, default: str = "demo==1.0", expanded: str | None = None
) -> None:
    def export(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert {"--offline", "--locked", "--no-dev", "--no-emit-project"} <= set(command)
        output = expanded if expanded is not None and "--all-extras" in command else default
        return subprocess.CompletedProcess(command, 0, stdout=output)

    def installed(name: str) -> metadata.Distribution:
        found = next(iter(metadata.distributions(name=name, path=[str(root)])), None)
        if found is None:
            raise metadata.PackageNotFoundError(name)
        return found

    patch.setattr(subprocess, "run", export)
    patch.setattr(metadata, "distribution", installed)


def test_sorted_json_scopes_and_markers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    default = 'Example_Pkg==1.0\nignored==1; python_version < "2"'
    _environment(tmp_path, monkeypatch, default, "example-pkg==1.0\ndemo==1.0")
    for package in ("demo", "example_pkg"):
        prefix = f"{package}-1.0.dist-info"
        records = (f"{prefix}/NOTICE", f"{prefix}/LICENSE", f"{package}/LICENSE")
        folder = _install(tmp_path, package, records=records)
        (folder / "LICENSE").write_bytes(b"MIT\n")
        (folder / "NOTICE").write_bytes(b"Copyright\n")
    monkeypatch.setattr("sys.argv", ["python_notices.py", "--json"])
    assert python_notices.main() == 0
    output = capsys.readouterr().out
    assert python_notices.main() == 0
    assert output == capsys.readouterr().out
    extra, base = json.loads(output)["packages"]
    assert (extra["name"], extra["scope"]) == ("demo", "all-extras")
    assert (base["name"], base["scope"]) == ("example-pkg", "default")
    assert not base["upstream_evidence_required"] and base["license"] == "MIT"
    assert base["evidence"] == [
        {"path": f"example_pkg-1.0.dist-info/{name}", "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in [("LICENSE", b"MIT\n"), ("NOTICE", b"Copyright\n")]
    ]


@pytest.mark.parametrize("expanded", ["extra==1.0", "demo==1.1"])
def test_default_must_be_covered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expanded: str
) -> None:
    _environment(tmp_path, monkeypatch, expanded=expanded)
    with pytest.raises(ValueError, match="未覆盖默认锁定版本"):
        python_notices.inspect()


def test_missing_installation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="缺少安装包"):
        python_notices.inspect()


def test_wrong_installation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(tmp_path, monkeypatch)
    _install(tmp_path, version="1.1")
    with pytest.raises(ValueError, match="版本不匹配"):
        python_notices.inspect()


@pytest.mark.parametrize("declaration", ["", "License:   ", "License: UNKNOWN"])
def test_missing_license(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declaration: str) -> None:
    _environment(tmp_path, monkeypatch)
    _install(tmp_path, declaration=declaration)
    with pytest.raises(ValueError, match="缺少许可证声明"):
        python_notices.inspect()


@pytest.mark.parametrize(
    ("name", "version"), [("jieba", "0.42.1"), ("tokenizers", "0.23.3"), ("streamlit", "1.67.0")]
)
def test_upstream_only_exact_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, version: str
) -> None:
    _environment(tmp_path, monkeypatch, f"{name}=={version}")
    folder = _install(tmp_path, name, version)
    assert python_notices.inspect()["packages"][0]["upstream_evidence_required"]
    (folder / "RECORD").write_text(f"{folder.name}/LICENSE,,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="不是普通文件"):
        python_notices.inspect()
    changed = tmp_path / "changed"
    changed.mkdir()
    _environment(changed, monkeypatch, f"{name}==9.0")
    _install(changed, name, "9.0")
    with pytest.raises(ValueError, match="缺少随包许可证证据"):
        python_notices.inspect()


@pytest.mark.parametrize(
    "record",
    [
        "other-1.0.dist-info/LICENSE",
        "demo-2.0.dist-info/LICENSE",
        "demo-1.0.dist-info/../LICENSE",
        "/demo-1.0.dist-info/LICENSE",
        "C:/demo-1.0.dist-info/LICENSE",
        "nested/demo-1.0.dist-info/LICENSE",
    ],
)
def test_foreign_record_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record: str
) -> None:
    _environment(tmp_path, monkeypatch)
    _install(tmp_path, records=(record,))
    with pytest.raises(ValueError, match=r"越界|不属于本包"):
        python_notices.inspect()


def test_empty_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(tmp_path, monkeypatch)
    folder = _install(tmp_path, records=("demo-1.0.dist-info/LICENSE",))
    (folder / "LICENSE").write_bytes(b"  \n")
    with pytest.raises(ValueError, match="证据为空"):
        python_notices.inspect()


def test_directory_link_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(tmp_path, monkeypatch)
    folder = _install(tmp_path, records=("demo-1.0.dist-info/licenses/LICENSE",))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "LICENSE").write_bytes(b"Unrelated")
    if sys.platform == "win32":
        import_module("_winapi").CreateJunction(str(outside), str(folder / "licenses"))
    else:
        (folder / "licenses").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="越界"):
        python_notices.inspect()
