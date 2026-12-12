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


def verify_wheel(wheel: Path, root: Path) -> None:
    """核对 Git 跟踪的运行文件与许可证在当前检出中的实际字节。"""
    if wheel.suffix != ".whl" or not wheel.is_file():
        raise ValueError(f"不是本地 wheel 文件：{wheel}")
    tracked = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            "aureus/",
            "migrations/",
            "alembic.ini",
            *LICENSE_FILES,
        ],
        cwd=root,
    ).decode("utf-8")
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    metadata = f"{project['name']}-{project['version']}.dist-info/"
    expected = {
        f"{metadata}licenses/{name}" if name in LICENSE_FILES else name: root / name
        for name in tracked.split("\0")
        if name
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
        for name, path in expected.items():
            if not path.resolve().is_relative_to(root) or path.is_symlink():
                raise ValueError(f"非候选目录内普通文件：{name}")
            if archive.read(name) != path.read_bytes():
                raise ValueError(f"安装包内容变化：{name}")
    print(f"已核对 {len(expected)} 个文件：{wheel.name}")


def main(arguments: list[str] | None = None) -> int:
    """无参数时在空目录离线构建；指定文件时只读核对。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", nargs="?", type=Path)
    options = parser.parse_args(arguments)
    if options.wheel is not None:
        verify_wheel(options.wheel, PROJECT_ROOT)
    else:
        with tempfile.TemporaryDirectory(prefix="aureus-wheel-") as output:
            subprocess.run(
                ["uv", "build", "--offline", "--wheel", "--out-dir", output],
                cwd=PROJECT_ROOT,
                check=True,
            )
            wheels = list(Path(output).glob("*.whl"))
            if len(wheels) != 1:
                raise ValueError(f"预期产出一个 wheel，实际 {len(wheels)} 个")
            verify_wheel(wheels[0], PROJECT_ROOT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
