"""SQLite 脚本执行工具。"""

import re
import sqlite3


def normalize_sql(statement: str | None) -> str:
    """Ignore case and formatting outside quoted SQL values."""
    parts = re.split(r"('(?:''|[^'])*')", statement or "")
    for offset in range(0, len(parts), 2):
        normalized = re.sub(r"\s+", " ", parts[offset]).casefold()
        parts[offset] = re.sub(r"\s*([(),])\s*", r"\1", normalized)
    return "".join(parts).strip().rstrip("; ")


def execute_script(connection: sqlite3.Connection, script: str) -> None:
    """在调用方事务中逐条执行脚本，保留触发器中的分号。"""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            if statement.strip():
                connection.execute(statement)
            statement = ""
    if statement.strip():
        raise sqlite3.OperationalError("SQLite 脚本含未完成语句")
