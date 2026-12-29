"""旧库结构指纹比较，保留 SQL 引号内的内容。"""

from aureus.common.sqlite_script import normalize_sql as normalize_sql


def matches_definition(
    key: tuple[str, str], actual: str | None, supported: tuple[str | None, ...]
) -> bool:
    """Recognize exported inboxes with the known nullable columns from 0010 and 0025."""
    normalized = normalize_sql(actual)
    if key == ("table", "inbox_messages"):
        normalized = normalized.replace(",sender_group_title text,sender_group_level text,", ",")
        normalized = normalized.replace(",sender_nickname text,", ",")
    return normalized in map(normalize_sql, supported)
