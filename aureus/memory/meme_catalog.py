"""MaiBot-MemeWiki 公共词库镜像，独立于维护者导入的词条（D364）。"""

import hashlib
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from aureus.common import Clock, SqliteStoreBase

SOURCE = "https://github.com/beichen24a1/MaiBot-MemeWiki"
_API = "https://api.github.com/repos/beichen24a1/MaiBot-MemeWiki"
_MAX_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class CatalogStatus:
    """控制台可见的启停状态与最后一次同步结果。"""

    enabled: bool = False
    auto_update: bool = False
    source: str = SOURCE
    count: int = 0
    version: str | None = None
    updated_at: str | None = None
    error: str | None = None


class CatalogUpdateError(ValueError):
    """上游内容或传输不完整，当前词库仍然有效。"""


def _rows(path: Path) -> Iterator[tuple[str, str, str]]:
    """只读取上游普通表，沿用上游的用法、出处与摘要顺序。"""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as upstream:
        upstream.execute("PRAGMA trusted_schema = OFF")
        upstream.execute("PRAGMA query_only = ON")
        table = upstream.execute(
            "SELECT type FROM pragma_table_list WHERE schema='main' AND name='memes'"
        ).fetchone()
        if table != ("table",):
            raise CatalogUpdateError("词库缺少 memes 普通表。")
        for title, usage, origin, summary, other in upstream.execute(
            "SELECT title, usage, origin, summary, other FROM memes"
        ):
            if not isinstance(title, str) or not title.strip():
                raise CatalogUpdateError("梗词条缺少标题。")
            if any(
                v is not None and not isinstance(v, str) for v in (usage, origin, summary, other)
            ):
                raise CatalogUpdateError("梗词条的释义字段格式错误。")
            yield title.strip(), (usage or summary or other or "")[:400], (origin or "")[:200]


class MemeCatalog(SqliteStoreBase):
    """独立存储公共镜像。版本和整批词条在同一事务中发布。"""

    def __init__(self, database_file: Path) -> None:
        super().__init__(database_file.with_suffix(".meme-catalog.db"))

    def _initialize(self, db: sqlite3.Connection) -> None:
        db.execute(
            "CREATE TABLE IF NOT EXISTS entries(title TEXT PRIMARY KEY, usage TEXT, origin TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, enabled INTEGER, "
            "auto_update INTEGER, count INTEGER, version TEXT, updated_at TEXT, error TEXT, "
            "generation INTEGER, attempted_at REAL)"
        )
        db.execute("INSERT OR IGNORE INTO settings VALUES (1,0,0,0,NULL,NULL,NULL,0,NULL)")

    def status(self) -> CatalogStatus:
        """尚未启用时只返回默认状态。"""
        if not self.db_path.exists():
            return CatalogStatus()
        with self.read_connection() as db:
            row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
        return CatalogStatus(
            bool(row["enabled"]),
            bool(row["auto_update"]),
            SOURCE,
            row["count"],
            row["version"],
            row["updated_at"],
            row["error"],
        )

    def configure(self, enabled: bool, auto_update: bool) -> CatalogStatus:
        """变更设置时取消旧下载的发布资格。"""
        with self.write_tx("meme_catalog.configure") as db:
            self._initialize(db)
            db.execute(
                "UPDATE settings SET enabled=?, auto_update=?, generation=generation+1, "
                "attempted_at=NULL WHERE id=1",
                (enabled, enabled and auto_update),
            )
        return self.status()

    def lookup(self, query: str) -> tuple[str, str, str] | None:
        """启用时按完整标题或问句中最长的完整标题查词。"""
        if not self.db_path.exists() or not query.strip():
            return None
        with self.read_connection() as db:
            row = db.execute(
                "SELECT title, usage, origin FROM entries, settings WHERE settings.enabled "
                "AND (title=? OR (length(title)>=2 AND instr(?, title)>0)) "
                "ORDER BY length(title) DESC, title LIMIT 1",
                (query, query),
            ).fetchone()
        return (row[0], row[1], row[2] or "MaiBot-MemeWiki 公开词库") if row else None

    def refresh(
        self,
        clock: Clock,
        *,
        automatic: bool = False,
        transport: httpx.BaseTransport | None = None,
        allowed: Callable[[], bool] = lambda: True,
    ) -> CatalogStatus:
        """核验 Git blob 和词表后发布；并发刷新由最新请求取得发布权。"""
        if not self.status().enabled:
            if automatic:
                return self.status()
            raise PermissionError("请先启用梗百科插件。")
        with self.write_tx("meme_catalog.begin_update") as db:
            now = clock.now().timestamp()
            row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
            if automatic and (
                not row["auto_update"]
                or (row["attempted_at"] is not None and now - row["attempted_at"] < 86400)
                or not allowed()
            ):
                return self.status()
            if not row["enabled"]:
                raise PermissionError("请先启用梗百科插件。")
            generation = row["generation"] + 1
            db.execute("UPDATE settings SET generation=?, attempted_at=?", (generation, now))
        try:
            with TemporaryDirectory(dir=self.db_path.parent) as directory:
                with httpx.Client(transport=transport, timeout=30.0) as client:
                    response = client.get(_API + "/contents/data/memes.db")
                    response.raise_for_status()
                    details = response.json()
                    sha = details["sha"]
                    size = details["size"]
                    if (
                        not isinstance(sha, str)
                        or not re.fullmatch("[a-f0-9]{40}", sha)
                        or type(size) is not int
                        or not 0 < size <= _MAX_BYTES
                    ):
                        raise CatalogUpdateError("上游词库版本或大小无效。")
                    path = None
                    if row["version"] != sha:
                        if automatic and not allowed():
                            return self.status()
                        path = Path(directory) / "memes.db"
                        digest = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
                        received = 0
                        with (
                            client.stream(
                                "GET",
                                f"{_API}/git/blobs/{sha}",
                                headers={"Accept": "application/vnd.github.raw+json"},
                            ) as blob,
                            path.open("wb") as destination,
                        ):
                            blob.raise_for_status()
                            for chunk in blob.iter_bytes(65536):
                                received += len(chunk)
                                if received > size:
                                    raise CatalogUpdateError("下载大小超出上游声明。")
                                digest.update(chunk)
                                destination.write(chunk)
                        if received != size or digest.hexdigest() != sha:
                            raise CatalogUpdateError("下载内容与上游词库版本不符。")
                with self.write_tx("meme_catalog.publish") as db:
                    if db.execute("SELECT generation FROM settings").fetchone()[0] == generation:
                        count = row["count"]
                        if path is not None:
                            db.execute("DELETE FROM entries")
                            db.executemany(
                                "INSERT OR REPLACE INTO entries VALUES (?,?,?)", _rows(path)
                            )
                            count = db.execute("SELECT count(*) FROM entries").fetchone()[0]
                            if not count:
                                raise CatalogUpdateError("上游词库没有词条。")
                        db.execute(
                            "UPDATE settings SET version=?,count=?,updated_at=?,error=NULL",
                            (sha, count, clock.now().isoformat()),
                        )
        except (
            httpx.HTTPError,
            sqlite3.DatabaseError,
            ValueError,
            KeyError,
            TypeError,
            OSError,
        ) as error:
            message = f"梗词库同步失败（{type(error).__name__}）：{error}"
            with self.write_tx("meme_catalog.report") as db:
                db.execute("UPDATE settings SET error=? WHERE generation=?", (message, generation))
            raise CatalogUpdateError(message) from error
        return self.status()
