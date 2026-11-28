"""记忆子系统 SQLite 语句执行工具。"""

import sqlite3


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
