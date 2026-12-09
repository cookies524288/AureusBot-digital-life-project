"""语言与黑话统计读模型。"""

import sqlite3

from .common import join_revisions, table_revision

_TABLES = (
    "language_observations",
    "language_frequency_terms",
    "language_entries",
    "language_evidence",
    "language_online_terms",
    "language_online_evidence",
    "language_manual",
    "language_edits",
    "language_package_rows",
    "language_removed",
    "language_jargon_reviews",
    "language_package_scopes",
    "language_expression_reviews",
    "language_usage",
)


class LanguageStatsReadModel:
    """统计语言库的条目、证据、导入包和使用记录。"""

    name = "language_stats"
    version = 1

    def source_revision(self, conn: sqlite3.Connection) -> str:
        """只统计行数的模型用行数/最大 rowid 作为版本。"""
        return join_revisions(*(table_revision(conn, table) for table in _TABLES))

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        """只读语言库表；不经过工作台编号和来源授权投影。"""
        del now
        entries = _counts_by_kind(conn, "language_entries")
        for kind, count in _counts_by_kind(conn, "language_online_terms").items():
            entries[kind] += count
        manual = _counts_by_kind(conn, "language_manual")
        packages = _counts_by_kind(conn, "language_package_rows")
        evidence = _count(conn, "language_evidence") + _count(conn, "language_online_evidence")
        return {
            "entries": entries,
            "manual_entries": manual,
            "packages": packages,
            "total_entries": sum(entries.values()),
            "observations": _count(conn, "language_observations"),
            "evidence": evidence,
            "usage_entries": _count(conn, "language_usage"),
            "removed_entries": _count(conn, "language_removed"),
            "jargon_reviews": _count(conn, "language_jargon_reviews"),
            "expression_reviews": _count(conn, "language_expression_reviews"),
        }


def _counts_by_kind(conn: sqlite3.Connection, table: str) -> dict[str, int]:
    result = {"expression": 0, "jargon": 0}
    for row in conn.execute(f"SELECT kind, count(*) AS total FROM {table} GROUP BY kind"):
        result[str(row["kind"])] = int(row["total"])
    return result


def _count(conn: sqlite3.Connection, table: str) -> int:
    row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
    assert row is not None
    return int(row[0])
