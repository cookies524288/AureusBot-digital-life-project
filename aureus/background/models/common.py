"""读模型共用的权威表版本计算。"""

import hashlib
import sqlite3


def table_revision(conn: sqlite3.Connection, table: str) -> str:
    """用行数和最大 rowid 表示只增不改的表版本。"""
    row = conn.execute(
        f"SELECT count(*) AS total, coalesce(max(rowid), 0) AS maximum FROM {table}"
    ).fetchone()
    assert row is not None
    return f"{table}:{int(row['total'])}:{int(row['maximum'])}"


def table_digest(conn: sqlite3.Connection, table: str, columns: str) -> str:
    """对需要原地更新的小表按 rowid 取摘要，避免漏掉同数量改写。"""
    rows = conn.execute(f"SELECT {columns} FROM {table} ORDER BY rowid").fetchall()
    digest = hashlib.sha256()
    for row in rows:
        digest.update(repr(tuple(row)).encode("utf-8"))
        digest.update(b"\n")
    return f"{table}:{len(rows)}:{digest.hexdigest()}"


def join_revisions(*revisions: str) -> str:
    """把多个表版本拼成一个稳定的 source_revision。"""
    return "|".join(revisions)
