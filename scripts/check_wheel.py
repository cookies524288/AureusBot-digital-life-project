"""离线构建或核对本地 wheel，不安装或运行包内代码。"""

import argparse
import subprocess
import tempfile
import tomllib
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LICENSE_FILES = ("LICENSE", "THIRD_PARTY.md")
RUNTIME_PATHS = ("aureus/", "migrations/")
ROOT_FILES = ("alembic.ini", *LICENSE_FILES)


def is_runtime_file(name: str) -> bool:
    """判断快照中应随安装包交付的路径。"""
    return name.startswith(RUNTIME_PATHS) or name in ROOT_FILES


def verify_wheel(wheel: Path, root: Path) -> None:
    """核对 Git 跟踪的运行文件与许可证在当前检出中的实际字节。"""
    tracked = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            *RUNTIME_PATHS,
            *ROOT_FILES,
        ],
        cwd=root,
    ).decode("utf-8")
    files: dict[str, bytes] = {}
    for name in ["pyproject.toml", *tracked.rstrip("\0").split("\0")]:
        path = root / name
        if not path.resolve().is_relative_to(root) or path.is_symlink() or not path.is_file():
            raise ValueError(f"非候选目录内普通文件：{name}")
        files[name] = path.read_bytes()
    verify_wheel_bytes(wheel, files)


def verify_wheel_bytes(wheel: Path, files: dict[str, bytes]) -> None:
    """按构建前的原始字节核对运行文件与许可证，不依赖 Git 或构建目录。"""
    if wheel.suffix != ".whl" or wheel.is_symlink() or not wheel.is_file():
        raise ValueError(f"不是本地 wheel 文件：{wheel}")
    project = tomllib.loads(files["pyproject.toml"].decode("utf-8"))["project"]
    metadata = f"{project['name']}-{project['version']}.dist-info/"
    expected = {
        f"{metadata}licenses/{name}" if name in LICENSE_FILES else name: content
        for name, content in files.items()
        if is_runtime_file(name)
    }
    for name in LICENSE_FILES:
        if f"{metadata}licenses/{name}" not in expected:
            raise ValueError(f"未跟踪许可证文件：{name}")
    with ZipFile(wheel) as archive:
        counts = Counter(archive.namelist())
        duplicate = [name for name, count in counts.items() if count > 1]
        if duplicate:
            raise ValueError(f"安装包重复文件：{duplicate}")
        missing = expected.keys() - counts.keys()
        extra = sorted(
            name for name in counts if name not in expected and not name.startswith(metadata)
        )
        if missing or extra:
            raise ValueError(f"安装包文件不匹配，缺失：{sorted(missing)}，多余：{extra}")
        for name, content in expected.items():
            if archive.read(name) != content:
                raise ValueError(f"安装包内容变化：{name}")
    print(f"已核对 {len(expected)} 个文件：{wheel.name}")


def build_wheel(root: Path, output: Path) -> Path:
    """在独立空目录内离线构建，要求只产出一个 wheel。"""
    subprocess.run(
        ["uv", "build", "--offline", "--wheel", "--out-dir", str(output)], cwd=root, check=True
    )
    wheels = list(output.glob("*.whl"))
    if len(wheels) != 1:
        raise ValueError(f"预期产出一个 wheel，实际 {len(wheels)} 个")
    return wheels[0]


def main(arguments: list[str] | None = None) -> int:
    """无参数时在空目录离线构建；指定文件时只读核对。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", nargs="?", type=Path)
    options = parser.parse_args(arguments)
    if options.wheel is not None:
        verify_wheel(options.wheel, PROJECT_ROOT)
    else:
        with tempfile.TemporaryDirectory(prefix="aureus-wheel-") as output:
            verify_wheel(build_wheel(PROJECT_ROOT, Path(output)), PROJECT_ROOT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
