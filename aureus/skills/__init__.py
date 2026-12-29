"""读取本地说明书类技能目录。"""

import re
import stat
from dataclasses import dataclass
from pathlib import Path
from unicodedata import category

import yaml

from aureus.common import AureusPaths

_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True, slots=True)
class SkillEntry:
    """说明书中用于展示的元数据。"""

    name: str
    description: str


@dataclass(frozen=True, slots=True)
class SkillDiagnostic:
    """一处无法列入目录的本地条目。"""

    entry: str
    reason: str


@dataclass(frozen=True, slots=True)
class SkillCatalog:
    """一次只读扫描的结果。"""

    entries: tuple[SkillEntry, ...] = ()
    diagnostics: tuple[SkillDiagnostic, ...] = ()


def _check_path(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"{path.name} 不能是链接或重解析点")
    if directory and not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"{path.name} 不是目录")
    if not directory and not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{path.name} 不是普通文件")


def _read_skill(document: Path) -> SkillEntry:
    _check_path(document, directory=False)
    opening, _, remainder = document.read_text(encoding="utf-8").partition("\n")
    if opening != "---":
        raise ValueError("SKILL.md 缺少 YAML 元数据")
    header: list[str] = []
    for line in remainder.splitlines():
        if line == "---":
            break
        header.append(line)
    else:
        raise ValueError("SKILL.md 的 YAML 元数据缺少结束分隔线")
    try:
        metadata = yaml.safe_load("\n".join(header))
    except yaml.YAMLError as error:
        raise ValueError("SKILL.md 的 YAML 元数据格式错误") from error
    if not isinstance(metadata, dict):
        raise ValueError("SKILL.md 元数据须为字段映射")
    name = metadata.get("name")
    if not isinstance(name, str) or len(name) > 64 or not _NAME.fullmatch(name):
        raise ValueError("name 须为 1 至 64 个小写英文字母、数字或分隔连字符")
    if name != document.parent.name:
        raise ValueError("name 须与技能文件夹名一致")
    description = metadata.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        raise ValueError("description 须为非空字符串，最多 1024 字符")
    if any(category(char) == "Cc" and char not in "\t\r\n" for char in description):
        raise ValueError("description 含不可显示的控制字符")
    return SkillEntry(name, description.strip())


def read_catalog(paths: AureusPaths) -> SkillCatalog:
    """读本地技能目录，根目录无法读取时抛出异常。"""
    try:
        _check_path(paths.data_dir, directory=True)
        _check_path(paths.skills_dir, directory=True)
    except FileNotFoundError:
        return SkillCatalog()
    entries: list[SkillEntry] = []
    diagnostics: list[SkillDiagnostic] = []
    for directory in sorted(paths.skills_dir.iterdir(), key=lambda path: path.name):
        try:
            _check_path(directory, directory=True)
            children = list(directory.iterdir())
            if not children:
                continue
            if len(children) != 1 or children[0].name != "SKILL.md":
                raise ValueError("说明书类技能目录只允许包含 SKILL.md")
            entries.append(_read_skill(children[0]))
        except (OSError, ValueError) as error:
            reason = (
                "SKILL.md 必须使用 UTF-8" if isinstance(error, UnicodeDecodeError) else str(error)
            )
            diagnostics.append(SkillDiagnostic(directory.name, reason))
    return SkillCatalog(tuple(entries), tuple(diagnostics))
