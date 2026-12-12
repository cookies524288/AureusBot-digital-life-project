"""旧库结构指纹比较，保留 SQL 引号内的内容。"""

import re


def normalize_sql(statement: str | None) -> str:
    """消除引号外的大小写和排版差异。"""
    parts = re.split(r"('(?:''|[^'])*')", statement or "")
    for offset in range(0, len(parts), 2):
        normalized = re.sub(r"\s+", " ", parts[offset]).casefold()
        parts[offset] = re.sub(r"\s*([(),])\s*", r"\1", normalized)
    return "".join(parts).strip().rstrip("; ")


def matches_definition(
    key: tuple[str, str], actual: str | None, supported: tuple[str | None, ...]
) -> bool:
    """导出移除版本表，收件箱仅剥离 0010 的成对可空字段后核对旧指纹。"""
    normalized = normalize_sql(actual)
    if key == ("table", "inbox_messages"):
        normalized = normalized.replace(",sender_group_title text,sender_group_level text,", ",")
    return normalized in map(normalize_sql, supported)
