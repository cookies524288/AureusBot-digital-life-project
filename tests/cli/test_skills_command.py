"""通过 CLI 盘点合成的本地技能，验证目录可移植性。"""

import sqlite3
import subprocess
import sys
from contextlib import closing
from importlib import import_module
from pathlib import Path

import pytest

from aureus.common import AureusPaths
from aureus.core.migration_schema import create_schema


def _cli(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "aureus", "--home", str(home), *args],
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )


def _skill(root: Path, folder: str, text: str) -> Path:
    path = root / folder / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def _valid(name: str) -> str:
    return f"---\nname: {name}\ndescription: 合成说明 {name}\n---\n正文不参与盘点。\n"


def test_skills_list_missing_and_empty_catalog(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "unused-home")
    result = _cli(paths.home, "skills", "list")
    assert result.returncode == 0 and not result.stderr
    assert "没有可列出" in result.stdout
    assert not paths.home.exists()
    paths.skills_dir.mkdir(parents=True)
    assert _cli(paths.home, "skills", "list").stdout == result.stdout


def test_skills_list_sorting_and_diagnostics(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    root = paths.skills_dir
    good = _skill(root, "zebra", _valid("zebra"))
    _skill(root, "alpha", _valid("alpha"))
    _skill(root, "mismatch", _valid("another"))
    _skill(root, "bad--name", _valid("bad--name"))
    _skill(root, "bad-description", "---\nname: bad-description\ndescription: [invalid]\n---\n")
    _skill(root, "bad-yaml", "---\nname: [bad-yaml\n---\n")
    _skill(root, "bad-utf8", "").write_bytes(b"\xff")
    _skill(root, "with-script", _valid("with-script")).with_name("build.py").touch()
    _skill(root, "unsafe-yaml", "---\nname: !!python/object/new:object []\n---\n")
    (root / "empty").mkdir()
    before = good.read_bytes()
    result = _cli(paths.home, "skills", "list")
    assert result.returncode == 0
    assert result.stdout.splitlines()[1:] == [
        "alpha（来源待登记）",
        "  合成说明 alpha",
        "zebra（来源待登记）",
        "  合成说明 zebra",
    ]
    assert len(result.stderr.splitlines()) == 7
    for folder in (
        "mismatch",
        "bad--name",
        "bad-description",
        "bad-yaml",
        "bad-utf8",
        "with-script",
        "unsafe-yaml",
    ):
        assert f"跳过 '{folder}'" in result.stderr
    assert good.read_bytes() == before and not paths.database_file.exists()


def test_skills_list_displays_multiline_text_without_terminal_controls(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    _skill(
        paths.skills_dir,
        "multiline",
        "---\nname: multiline\ndescription: |\n  第一行\n  第二行\n---\n",
    )
    _skill(paths.skills_dir, "control", '---\nname: control\ndescription: "样例\\e[31m"\n---\n')
    result = _cli(paths.home, "skills", "list")
    assert result.returncode == 0
    assert "第一行 第二行" in result.stdout
    assert "控制字符" in result.stderr and "control" in result.stderr
    assert "\x1b" not in result.stdout + result.stderr


def _link(path: Path, target: Path) -> None:
    if sys.platform == "win32" and target.is_dir():
        import_module("_winapi").CreateJunction(str(target), str(path))
        return
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except (NotImplementedError, OSError) as error:
        if isinstance(error, NotImplementedError) or getattr(error, "winerror", None) == 1314:
            pytest.skip("环境不允许创建合成符号链接")
        raise


def test_skills_list_does_not_follow_links(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    outside = _skill(tmp_path / "outside", "external", _valid("external"))
    _skill(paths.skills_dir, "local", _valid("local"))
    _link(paths.skills_dir / "external", outside.parent)
    result = _cli(paths.home, "skills", "list")
    assert result.returncode == 0 and "合成说明 local" in result.stdout
    assert "合成说明 external" not in result.stdout
    assert "跳过 'external'" in result.stderr
    linked = AureusPaths(tmp_path / "linked")
    linked.home.mkdir()
    _link(linked.data_dir, outside.parent.parent)
    result = _cli(linked.home, "skills", "list")
    assert result.returncode == 1 and "无法读取技能目录" in result.stderr


def test_skills_list_does_not_follow_document_symlink(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    outside = _skill(tmp_path / "outside", "external", _valid("external"))
    target = paths.skills_dir / "external" / "SKILL.md"
    target.parent.mkdir(parents=True)
    _link(target, outside)
    result = _cli(paths.home, "skills", "list")
    assert result.returncode == 0
    assert "合成说明 external" not in result.stdout
    assert "跳过 'external'" in result.stderr and "链接" in result.stderr


def test_skills_list_reports_root_error(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    paths.data_dir.mkdir()
    paths.skills_dir.touch()
    result = _cli(paths.home, "skills", "list")
    assert result.returncode == 1
    assert "无法读取技能目录" in result.stderr
    assert "没有可列出" not in result.stdout


def test_skills_list_after_export_import_is_read_only(tmp_path: Path) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    with closing(sqlite3.connect(source.database_file)) as database, database:
        create_schema(database)
    skill = _skill(source.skills_dir, "portable", _valid("portable"))
    archive = tmp_path / "portable.zip"
    result = _cli(source.home, "export", str(archive))
    assert result.returncode == 0, result.stderr
    target = AureusPaths(tmp_path / "target")
    result = _cli(target.home, "import", str(archive))
    assert result.returncode == 0, result.stderr
    relocated = target.skills_dir / "portable" / "SKILL.md"
    source_bytes = skill.read_bytes()
    target_bytes = relocated.read_bytes()
    before_db = target.database_file.read_bytes()
    result = _cli(target.home, "skills", "list")
    assert result.returncode == 0 and not result.stderr
    assert "portable（来源待登记）" in result.stdout
    assert source_bytes == target_bytes == relocated.read_bytes() == skill.read_bytes()
    assert target.database_file.read_bytes() == before_db
