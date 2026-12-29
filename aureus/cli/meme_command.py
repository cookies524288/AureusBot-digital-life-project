"""本地梗百科的命令行导入。"""

import csv
import sqlite3
from pathlib import Path

from aureus.common import AureusPaths
from aureus.core.migrations import current_version, target_version
from aureus.memory.meme_wiki import MemeWiki


def run_meme_import(paths: AureusPaths, source: Path) -> int:
    """读取显式给出的文件并原子导入当前数据库。"""
    try:
        if current_version(paths) != target_version():
            raise ValueError("请先执行 aureus db upgrade 后再导入梗库")
        with source.open(encoding="utf-8-sig", newline="") as records:
            count = MemeWiki(paths.database_file).import_entries(records, source.suffix[1:].lower())
    except (OSError, sqlite3.Error, csv.Error, ValueError) as error:
        print(f"梗库导入失败：{error}")
        return 1
    print(f"导入完成，共处理 {count} 条梗库词条。")
    return 0
