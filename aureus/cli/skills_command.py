"""技能目录的命令行入口。"""

import sys

from aureus.cli.inspect_commands import EXIT_FAILURE, EXIT_OK
from aureus.common import AureusPaths
from aureus.skills import read_catalog


def run_skills_list(paths: AureusPaths) -> int:
    """列出本地说明书，保留逐项诊断。"""
    try:
        catalog = read_catalog(paths)
    except (OSError, ValueError) as error:
        print(f"错误：无法读取技能目录：{error}", file=sys.stderr)
        return EXIT_FAILURE
    for diagnostic in catalog.diagnostics:
        print(f"跳过 {diagnostic.entry!r}：{diagnostic.reason}", file=sys.stderr)
    if not catalog.entries:
        print("没有可列出的说明书类技能。")
    for entry in catalog.entries:
        description = " ".join(entry.description.split())
        print(f"{entry.name}（来源待登记）\n  {description}")
    return EXIT_OK
