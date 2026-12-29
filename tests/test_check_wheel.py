"""离线安装包核验使用临时跟踪清单和合成包。"""

import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import check_wheel

METADATA = "aureus-1.0.dist-info/"


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    monkeypatch.setattr(check_wheel, "PROJECT_ROOT", tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="aureus"\nversion="1.0"', encoding="utf-8"
    )
    tracked = {
        "aureus/__init__.py": b"raise RuntimeError()\r\n",
        "aureus/web/static/console/index.html": b"console",
        "migrations/env.py": b"pass\n",
        "alembic.ini": b"[alembic]",
        "LICENSE": b"license",
        "THIRD_PARTY.md": b"third party\r\n",
    }
    for name, contents in tracked.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "--", *tracked, "pyproject.toml"], cwd=tmp_path, check=True)
    (tmp_path / "aureus/untracked.py").write_bytes(b"not packaged")
    return {
        f"{METADATA}licenses/{name}" if name in ("LICENSE", "THIRD_PARTY.md") else name: data
        for name, data in tracked.items()
    }


def make_wheel(root: Path, files: dict[str, bytes]) -> Path:
    wheel = root / "aureus-1.0-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr(f"{METADATA}METADATA", b"Name: aureus")
    return wheel


def test_existing_wheel_matches_checkout_bytes(tmp_path: Path, files: dict[str, bytes]) -> None:
    assert check_wheel.main([str(make_wheel(tmp_path, files))]) == 0


def test_verify_bytes_without_checkout(tmp_path: Path) -> None:
    snapshot = {
        "pyproject.toml": b'[project]\nname="aureus"\nversion="1.0"',
        "LICENSE": b"license",
        "THIRD_PARTY.md": b"notices",
        "aureus/main.py": b"pass\n",
        "aureus/web/static/aureus-source.zip": b"source",
        "frontend/aureus-console/package-lock.json": b"{}",
    }
    wheel = make_wheel(
        tmp_path,
        {
            f"{METADATA}licenses/LICENSE": b"license",
            f"{METADATA}licenses/THIRD_PARTY.md": b"notices",
            "aureus/main.py": b"pass\n",
            "aureus/web/static/aureus-source.zip": b"source",
        },
    )
    check_wheel.verify_wheel_bytes(wheel, snapshot)
    snapshot["aureus/main.py"] = b"pass\r\n"
    with pytest.raises(ValueError, match="内容变化"):
        check_wheel.verify_wheel_bytes(wheel, snapshot)


@pytest.mark.parametrize(
    "name",
    [
        f"{METADATA}licenses/LICENSE",
        f"{METADATA}licenses/THIRD_PARTY.md",
        "migrations/env.py",
        "alembic.ini",
        "aureus/web/static/console/index.html",
    ],
)
def test_missing_file(tmp_path: Path, files: dict[str, bytes], name: str) -> None:
    del files[name]
    with pytest.raises(ValueError, match="缺失"):
        check_wheel.main([str(make_wheel(tmp_path, files))])


def test_repeated_file(tmp_path: Path, files: dict[str, bytes]) -> None:
    wheel = make_wheel(tmp_path, files)
    with ZipFile(wheel, "a") as archive, pytest.warns(UserWarning, match="Duplicate name"):
        archive.writestr("alembic.ini", files["alembic.ini"])
    with pytest.raises(ValueError, match="重复"):
        check_wheel.main([str(wheel)])


def test_extra_file(tmp_path: Path, files: dict[str, bytes]) -> None:
    files["aureus/untracked.py"] = b"not packaged"
    with pytest.raises(ValueError, match="多余"):
        check_wheel.main([str(make_wheel(tmp_path, files))])


def test_changed_line_endings(tmp_path: Path, files: dict[str, bytes]) -> None:
    files["aureus/__init__.py"] = b"raise RuntimeError()\n"
    with pytest.raises(ValueError, match="内容变化"):
        check_wheel.main([str(make_wheel(tmp_path, files))])


def test_build_failure_never_reuses_existing_wheel(
    tmp_path: Path, files: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_wheel(tmp_path, files)

    def fail_build(command: list[str], *, cwd: Path, check: bool) -> None:
        assert command[:-1] == ["uv", "build", "--offline", "--wheel", "--out-dir"]
        assert cwd == tmp_path and check and not list(Path(command[-1]).iterdir())
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail_build)
    with pytest.raises(subprocess.CalledProcessError):
        check_wheel.main([])
