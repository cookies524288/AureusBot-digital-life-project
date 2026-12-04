"""本地梗百科，只检索维护者确实导入的词条和内置释义。"""

import csv
import json
import unicodedata
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from sqlite3 import Connection
from typing import TextIO

from aureus.common.sqlite import open_connection, write_transaction

_MAX_TITLE = 100
_MAX_MEANING = 1000
_MAX_ORIGIN = 300
_MAX_ALIASES = 12
_MAX_ENTRY_CHARS = 32_768
_READ_CHARS = 4_096
_MAX_QUERY_CHARS = 240
_REQUIRED_FIELDS = {"name", "meaning"}
_ALLOWED_FIELDS = _REQUIRED_FIELDS | {"origin", "aliases"}


@dataclass(frozen=True)
class MemeEntry:
    """可公开的词名、用法与来源。"""

    title: str
    usage: str
    source: str


DEFAULT_MEMES = (
    MemeEntry(
        "赛博朋克",
        "常用来调侃高科技与破败生活并存的强烈反差。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
    MemeEntry(
        "摸鱼",
        "指在该忙的时候暂时偷闲，也可用来轻松自嘲。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
    MemeEntry(
        "破防",
        "形容因感动、难受或被戳中而绷不住了，需结合语境。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
    MemeEntry(
        "真香",
        "先说不想要，后来却很喜欢时用来自嘲或打趣。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
    MemeEntry(
        "吃瓜",
        "通常指旁观一场热闹或争议，不一定参与其中。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
    MemeEntry(
        "立flag",
        "公开放话或作出承诺；也常用来调侃话音刚落就被现实反转。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
    MemeEntry(
        "电子榨菜",
        "吃饭时顺便看的轻松视频、节目等，不是指食物。",
        "Aureus 自编通用释义，不代表首次出处",
    ),
)


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _json_entries(source: TextIO) -> Iterator[object]:
    """逐词条解析顶层数组，保留跨读取块的不完整对象。"""
    decoder = json.JSONDecoder()
    buffer = ""

    def fill() -> bool:
        nonlocal buffer
        part = source.read(_READ_CHARS)
        buffer += part
        return bool(part)

    def next_token() -> str:
        nonlocal buffer
        while not (buffer := buffer.lstrip()) and fill():
            pass
        return buffer[:1]

    if next_token() != "[":
        raise ValueError("JSON 梗库必须是词条对象数组")
    buffer = buffer[1:]
    if next_token() == "]":
        return
    while True:
        if next_token() != "{":
            raise ValueError("JSON 数组中应为词条对象")
        while True:
            try:
                value, end = decoder.raw_decode(buffer)
            except json.JSONDecodeError as error:
                if len(buffer) >= _MAX_ENTRY_CHARS or not fill():
                    raise ValueError("JSON 词条内容有误或过长") from error
            else:
                yield value
                buffer = buffer[end:]
                break
        delimiter = next_token()
        buffer = buffer[1:]
        if delimiter == "]":
            if next_token():
                raise ValueError("JSON 数组后有多余内容")
            return
        if delimiter != ",":
            raise ValueError("JSON 词条之间缺少逗号或右方括号")


def _field(payload: dict, key: str, limit: int, *, required: bool = True) -> str:
    value = payload.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"梗库词条 {key} 无效或过长")
    return value.strip()


def _entry(payload: object) -> tuple[str, str, str, str, str]:
    if not isinstance(payload, dict) or set(payload) - _ALLOWED_FIELDS:
        raise ValueError("梗库字段只允许 name、meaning、origin、aliases")
    title = _field(payload, "name", _MAX_TITLE)
    meaning = _field(payload, "meaning", _MAX_MEANING)
    origin = _field(payload, "origin", _MAX_ORIGIN, required=False)
    aliases = payload.get("aliases", [])
    if isinstance(aliases, str):
        aliases = aliases.split("|") if aliases.strip() else []
    if (
        not isinstance(aliases, list)
        or len(aliases) > _MAX_ALIASES
        or any(
            not isinstance(value, str)
            or not value.strip()
            or len(value) > _MAX_TITLE
            or any(char in value for char in "\r\n")
            for value in aliases
        )
    ):
        raise ValueError("梗库别名应为数组，CSV 中使用 | 分隔")
    return (
        _normalize(title),
        title,
        "\n".join(dict.fromkeys(map(_normalize, aliases))),
        meaning,
        origin,
    )


_INSERT = """INSERT INTO meme_wiki_entries (normalized_name, name, aliases, meaning, origin)
    VALUES (?, ?, ?, ?, ?)"""


def seed_memes(connection: Connection) -> None:
    """为初始化的词典写入七条内置释义。"""
    connection.executemany(
        _INSERT + " ON CONFLICT(normalized_name) DO NOTHING",
        (
            (_normalize(item.title), item.title, "", item.usage, item.source)
            for item in DEFAULT_MEMES
        ),
    )


class MemeWiki:
    """梗词库的批量导入和索引查询。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def initialize(self) -> None:
        """初始化内置词条；留住同名的本机维护版本。"""
        with write_transaction(self._path, operation="memory.seed_meme_wiki") as conn:
            seed_memes(conn)

    def import_entries(self, source: TextIO, format: str) -> int:
        """流式校验并原子导入，重复词名按归一化键更新。"""
        if format == "json":
            records = _json_entries(source)
        elif format == "csv":
            reader = csv.DictReader(source, strict=True)
            headers = reader.fieldnames
            if not headers:
                raise ValueError("梗库没有词条")
            fields = set(headers)
            if len(fields) != len(headers):
                raise ValueError("CSV 表头不能有重复列名")
            if fields - _ALLOWED_FIELDS:
                raise ValueError("梗库字段只允许 name、meaning、origin、aliases")
            if _REQUIRED_FIELDS - fields:
                raise ValueError("CSV 表头必须包含 name 和 meaning")
            records = reader
        else:
            raise ValueError("梗库只接受 JSON 或 CSV")
        count = 0
        with write_transaction(self._path, operation="memory.import_meme_wiki") as conn:
            seed_memes(conn)
            for item in records:
                count += 1
                conn.execute(
                    _INSERT + " ON CONFLICT(normalized_name) DO UPDATE SET name=excluded.name, "
                    "aliases=excluded.aliases, meaning=excluded.meaning, origin=excluded.origin",
                    _entry(item),
                )
            if not count:
                raise ValueError("梗库没有词条")
        return count

    def lookup(self, query: str) -> MemeEntry | None:
        """优先精确、别名和问句中的词名，再用 FTS 匹配片段。"""
        text = _normalize(query[:_MAX_QUERY_CHARS])
        if not text:
            return None
        with closing(open_connection(self._path, read_only=True)) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='meme_wiki_entries'"
            ).fetchone():
                return max(
                    (item for item in DEFAULT_MEMES if _normalize(item.title) in text),
                    key=lambda item: len(item.title),
                    default=None,
                )
            row = conn.execute(
                "SELECT name, meaning, origin FROM meme_wiki_entries WHERE normalized_name=?",
                (text,),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT name, meaning, origin FROM meme_wiki_entries "
                    "WHERE instr(char(10) || aliases || char(10), char(10) || ? || char(10)) > 0 "
                    "OR instr(?, normalized_name) > 0 "
                    "ORDER BY (instr(char(10) || aliases || char(10), char(10) || ? "
                    "|| char(10)) > 0) "
                    "DESC, length(normalized_name) DESC, id LIMIT 1",
                    (text, text, text),
                ).fetchone()
            if row is None and len(text) >= 3:
                literal = '"' + text.replace('"', '""') + '"'
                row = conn.execute(
                    "SELECT entry.name, entry.meaning, entry.origin FROM meme_wiki_fts "
                    "JOIN meme_wiki_entries entry ON entry.id = meme_wiki_fts.rowid "
                    "WHERE meme_wiki_fts MATCH ? "
                    "ORDER BY bm25(meme_wiki_fts, 6, 4, 1), entry.id LIMIT 1",
                    (literal,),
                ).fetchone()
        if row:
            return MemeEntry(row[0], row[1], row[2] or "本地词条未注明出处")
        return max(
            (item for item in DEFAULT_MEMES if _normalize(item.title) in text),
            key=lambda item: len(item.title),
            default=None,
        )
