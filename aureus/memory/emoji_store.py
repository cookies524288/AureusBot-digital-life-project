"""表情目录的 SQLite 记录及内容寻址原件。"""

import json
import logging
import re
from collections.abc import Iterable, Sequence
from contextlib import closing, suppress
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from itertools import batched
from pathlib import Path
from sqlite3 import Connection, Row
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from typing import Literal

from PIL import Image, ImageSequence

from aureus.common import Clock, SqliteStoreBase
from aureus.common.config import DEFAULT_EMOJI_REGISTRATION_LIMIT
from aureus.common.image_signatures import image_mime
from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.memory.emoji_thumbnails import EmojiThumbnailCache
from aureus.memory.emoji_types import (
    EmojiFormat,
    EmojiRecord,
    EmojiReplacement,
    EmojiReview,
    EmojiSort,
    EmojiStatus,
    EmojiTags,
)
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids
from aureus.memory.learning_workbench_ids import initialize as initialize_workbench_ids
from aureus.memory.learning_workbench_ids import lookup as lookup_workbench_ids
from aureus.memory.learning_workbench_ids import report_missing
from aureus.memory.learning_workbench_ids import resolve as resolve_workbench_ids
from aureus.memory.sqlite import execute_script

logger = logging.getLogger(__name__)

_DIGEST = re.compile(r"[a-f0-9]{64}")
MAX_EMOJI_BYTES = 6 * 1024 * 1024
MAX_EMOJI_DESCRIPTION = 500
MAX_EMOJI_RECOGNITION_TAGS = 5
MAX_EMOJI_TAGS = 20
MAX_EMOJI_TAG = 40
_MAX_FRAME_PIXELS = 4_000_000
_MAX_TOTAL_PIXELS = 64_000_000
_MAX_FRAMES = 200
_UPLOAD_FORMATS = ("PNG", "JPEG", "GIF", "WEBP")
# 文件头只需覆盖最长的 WebP 魔数；列表与统计不读取正文（D200）。
_MEDIA_HEADER_BYTES = 12
# 按 D210 对启动修复拆短事务。
_REPAIR_BATCH_SIZE = 200
# 向量失败后的退避：首次 30 分钟，逐次翻倍，封顶 24 小时（D151）。
_RETRY_BASE_SECONDS = 30 * 60
_RETRY_MAX_SECONDS = 24 * 60 * 60
_SORT_COLUMNS: dict[EmojiSort, str] = {
    "recent": "first_collected_at",
    "most_used": "use_count",
    "most_collected": "collection_count",
    "last_used": "last_used_at",
}
_REVIEW = """coalesce((SELECT verdict FROM emoji_reviews
    WHERE emoji_reviews.digest = emoji_assets.digest), 'unreviewed')"""
_SENDABLE = f"""is_registered AND NOT is_banned AND {_REVIEW} <> 'rejected' AND NOT EXISTS (
    SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)"""
_ACTIVE = """is_registered AND NOT is_banned AND NOT EXISTS (
    SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)"""
_UNDESIGNATED = "NOT is_registered AND NOT is_banned"
_KNOWN = f"{_UNDESIGNATED} AND trim(description) <> ''"
_UNKNOWN = f"{_UNDESIGNATED} AND trim(description) = ''"
_INSERT_IMPLIED_REVIEWS = """INSERT OR IGNORE INTO emoji_reviews (digest, verdict)
    SELECT digest, CASE WHEN is_banned THEN 'rejected' ELSE 'approved' END
    FROM emoji_assets WHERE digest = ? AND (is_banned OR is_registered)"""
_CATALOG = f"""WITH entries AS (
    SELECT emoji_assets.*, (SELECT min(source_key) FROM emoji_sources source
        WHERE source.digest = emoji_assets.digest) AS source, {_REVIEW} AS review
    FROM emoji_assets
    UNION ALL
    SELECT NULL, coalesce(json_extract(original, '$.description'), ''), '[]',
        coalesce(json_extract(original, '$.is_registered') IN (1, '1', 'True'), 0),
        coalesce(json_extract(original, '$.is_banned') IN (1, '1', 'True'), 0), 1,
        max(0, coalesce(CAST(json_extract(original, '$.query_count') AS INTEGER), 0)),
        NULL, NULL, '[]', '[]', NULL, source_key, 'unreviewed'
    FROM emoji_sources WHERE digest IS NULL
), catalog AS (
    SELECT *, EXISTS (SELECT 1 FROM emoji_removed WHERE entry_key =
        coalesce('asset:' || digest, 'source:' || source)) AS is_removed
    FROM entries
)"""
_SCHEMA = """
CREATE TABLE IF NOT EXISTS emoji_assets (
    digest TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    tags TEXT NOT NULL,
    is_registered INTEGER NOT NULL,
    is_banned INTEGER NOT NULL,
    collection_count INTEGER NOT NULL,
    use_count INTEGER NOT NULL,
    first_collected_at REAL,
    last_used_at REAL,
    emotion_tags TEXT NOT NULL DEFAULT '[]',
    content_tags TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS emoji_sources (
    source_key TEXT PRIMARY KEY,
    digest TEXT REFERENCES emoji_assets(digest),
    original TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS emoji_sources_digest ON emoji_sources(digest);
CREATE TABLE IF NOT EXISTS emoji_removed (entry_key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS emoji_reviews (
    digest TEXT PRIMARY KEY REFERENCES emoji_assets(digest),
    verdict TEXT NOT NULL CHECK (verdict IN ('approved', 'rejected'))
);
CREATE TABLE IF NOT EXISTS emoji_registration_versions (
    digest TEXT PRIMARY KEY REFERENCES emoji_assets(digest), version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS emoji_vectors (
    digest TEXT NOT NULL REFERENCES emoji_assets(digest),
    kind TEXT NOT NULL CHECK (kind IN ('tag', 'image')),
    axis TEXT NOT NULL DEFAULT '' CHECK (axis IN ('', 'emotion', 'content')),
    space TEXT NOT NULL,
    vector TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL,
    PRIMARY KEY (digest, kind, axis, space)
);
CREATE TABLE IF NOT EXISTS emoji_vector_retries (
    digest TEXT NOT NULL,
    kind TEXT NOT NULL,
    axis TEXT NOT NULL,
    space TEXT NOT NULL,
    attempts INTEGER NOT NULL CHECK (attempts > 0),
    retry_after TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (digest, kind, axis, space)
);
CREATE TRIGGER IF NOT EXISTS emoji_registration_update
AFTER UPDATE OF description, tags, is_registered, is_banned ON emoji_assets
WHEN (OLD.description, OLD.tags, OLD.is_registered, OLD.is_banned) IS NOT
     (NEW.description, NEW.tags, NEW.is_registered, NEW.is_banned)
BEGIN
    INSERT INTO emoji_registration_versions VALUES (NEW.digest, 1)
    ON CONFLICT(digest) DO UPDATE SET version = version + 1;
END;
"""


def _version(connection: Connection, digest: str) -> None:
    connection.execute(
        """INSERT INTO emoji_registration_versions VALUES (?, 1)
           ON CONFLICT(digest) DO UPDATE SET version = version + 1""",
        (digest,),
    )


def _active_count(connection: Connection) -> int:
    return int(
        connection.execute(f"SELECT count(*) FROM emoji_assets WHERE {_ACTIVE}").fetchone()[0]
    )


def _invalidate_changed_tag_vectors(
    connection: Connection, before: "EmojiRecord", after: "EmojiRecord"
) -> None:
    changed_axes = tuple(
        axis
        for axis in ("emotion", "content")
        if before.vector_text(axis) != after.vector_text(axis)
    )
    if not changed_axes:
        return
    placeholders = ",".join("?" for _ in changed_axes)
    connection.execute(
        f"DELETE FROM emoji_vectors WHERE digest = ? AND kind = 'tag' AND axis IN ({placeholders})",
        (before.digest, *changed_axes),
    )


def emoji_media_type(data: bytes) -> str | None:
    """识别允许作为表情浏览和发送的图片格式。"""
    return image_mime(data)


def _file_media_type(path: Path | None) -> str | None:
    """只读固定长度文件头识别格式，不读取正文或计算内容哈希。"""
    if path is None:
        return None
    try:
        with path.open("rb") as stream:
            return emoji_media_type(stream.read(_MEDIA_HEADER_BYTES))
    except (FileNotFoundError, IsADirectoryError, PermissionError):
        return None


def _validate_image(data: bytes) -> None:
    if not data or len(data) > MAX_EMOJI_BYTES or emoji_media_type(data) is None:
        raise ValueError("请选择不超过 5 MB 的 PNG、JPEG、GIF 或 WebP 图片。")
    try:
        with Image.open(BytesIO(data), formats=_UPLOAD_FORMATS) as image:
            if image.width * image.height > _MAX_FRAME_PIXELS:
                raise ValueError("图片尺寸或动画帧数过大。")
            image.verify()
        with Image.open(BytesIO(data), formats=_UPLOAD_FORMATS) as image:
            total_pixels = 0
            for number, frame in enumerate(ImageSequence.Iterator(image), 1):
                pixels = frame.width * frame.height
                total_pixels += pixels
                if (
                    pixels > _MAX_FRAME_PIXELS
                    or total_pixels > _MAX_TOTAL_PIXELS
                    or number > _MAX_FRAMES
                ):
                    raise ValueError("图片尺寸或动画帧数过大。")
                frame.load()
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("图片损坏或无法完整读取。") from None


_REGISTRATION_DESCRIPTION_REQUIRED = "请先填写表情描述，再登记或恢复使用。"


def _clean_description(description: str) -> str:
    description = description.strip()
    if len(description) > MAX_EMOJI_DESCRIPTION:
        raise ValueError("表情描述过长。")
    return description


class EmojiCatalogStore(SqliteStoreBase):
    """维护表情的持久化目录、编号与原件。"""

    def __init__(
        self,
        database_file: Path,
        memory_dir: Path,
        clock: Clock,
        *,
        registration_limit: int = DEFAULT_EMOJI_REGISTRATION_LIMIT,
        review_auto_register: bool = True,
        write_queue: DatabaseWriteQueue | None = None,
    ) -> None:
        super().__init__(database_file, write_queue=write_queue)
        self._database_file = self.db_path
        self._memory_dir = memory_dir
        self._attachments = memory_dir / "attachments"
        self.thumbnails = EmojiThumbnailCache(memory_dir, self.thumbnail_digests)
        self._clock = clock
        self.registration_limit = registration_limit
        self._review_auto_register = review_auto_register
        self._unavailable_digests: frozenset[str] = frozenset()

    def open(self) -> None:
        """初始化表情资源与迁移来源表。"""
        with write_transaction(self._database_file, operation="memory.emoji_schema") as connection:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(emoji_assets)")}
            migrate_legacy_tags = "tags" in columns and "content_tags" not in columns
            execute_script(connection, _SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(emoji_assets)")}
            if "emotion_tags" not in columns:
                connection.execute(
                    "ALTER TABLE emoji_assets ADD COLUMN emotion_tags TEXT NOT NULL DEFAULT '[]'"
                )
            if "content_tags" not in columns:
                connection.execute(
                    "ALTER TABLE emoji_assets ADD COLUMN content_tags TEXT NOT NULL DEFAULT '[]'"
                )
            if "media_type" not in columns:
                # 写入原件时按文件头填写；升级前的行由启动整理任务分批补齐（D211 第一条）。
                connection.execute("ALTER TABLE emoji_assets ADD COLUMN media_type TEXT")
            if migrate_legacy_tags:
                connection.execute("UPDATE emoji_assets SET content_tags = tags")
            initialize_workbench_ids(connection)
        self._repair_catalog_status()

    def _repair_catalog_status(self) -> None:
        """在写门闩外定位旧数据，写入时以当前状态为准。"""
        # A manual ban has a version from the registration trigger. Preserve any
        # unreviewed verdict across restarts instead of inferring a rejection.
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            candidates = connection.execute(
                """SELECT digest FROM emoji_assets
                   LEFT JOIN emoji_reviews USING (digest)
                   WHERE (is_banned AND is_registered)
                      OR (is_registered AND verdict IS NULL)
                      OR (is_banned AND verdict IS NULL AND NOT EXISTS (
                            SELECT 1 FROM emoji_registration_versions v
                            WHERE v.digest = emoji_assets.digest))"""
            ).fetchall()
        for batch in batched(candidates, _REPAIR_BATCH_SIZE):
            with write_transaction(
                self._database_file, operation="memory.emoji.repair_catalog_status"
            ) as connection:
                connection.executemany(
                    """UPDATE emoji_assets SET is_registered = 0
                       WHERE digest = ? AND is_banned AND is_registered""",
                    batch,
                )
                connection.executemany(_INSERT_IMPLIED_REVIEWS, batch)

    def workbench_ids(self, keys: Iterable[str]) -> dict[str, int]:
        """只读查询表情目录条目的稳定整数编号；缺编号的键不在结果里（D208 第二条）。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            return lookup_workbench_ids(connection, "emoji", keys)

    def missing_workbench_keys(self) -> list[str]:
        """只读扫描整个表情目录，列出还没有工作台编号的条目键（D208 第三条）。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            connection.execute("BEGIN")
            rows = connection.execute(
                f"""{_CATALOG}
                    SELECT coalesce('asset:' || digest, 'source:' || source) AS entry_key
                    FROM catalog"""
            )
            keys = {row["entry_key"] for row in rows}
            known = lookup_workbench_ids(connection, "emoji", keys)
        return sorted(keys - known.keys())

    def assign_workbench_ids(self, keys: Sequence[str]) -> None:
        """用一个短写事务补齐这批表情条目的编号；已有编号不变（D208 第三条）。"""
        if not keys:
            return
        with write_transaction(
            self._database_file, operation="memory.emoji_workbench_backfill"
        ) as connection:
            identify_workbench_ids(connection, "emoji", keys)

    def missing_media_type_digests(self) -> list[str]:
        """只读列出还没有格式的记录，供启动整理任务分批补齐（D211 第一条）。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                "SELECT digest FROM emoji_assets WHERE media_type IS NULL ORDER BY digest"
            ).fetchall()
        return [row["digest"] for row in rows]

    def assign_media_types(self, digests: Sequence[str]) -> None:
        """用一个短写事务写回这批记录的格式；没有可读原件的保持 NULL 并计数。

        文件头在写门闩外读取，门闩内只做 UPDATE（D210 第一条）。
        """
        if not digests:
            return
        updates: list[tuple[str | None, str]] = []
        missing = 0
        for digest in digests:
            media_type = _file_media_type(self._attachment(digest))
            if media_type is None:
                missing += 1
            updates.append((media_type, digest))
        with write_transaction(
            self._database_file, operation="memory.emoji_media_type_backfill"
        ) as connection:
            connection.executemany(
                "UPDATE emoji_assets SET media_type = ? WHERE digest = ?", updates
            )
        if missing:
            logger.info("表情格式整理：%d 条没有可读原件，格式保持未知", missing)

    def resolve_workbench_ids(self, identifiers: Iterable[int]) -> dict[int, str]:
        """解析已分配的表情工作台编号。"""
        with closing(open_connection(self._database_file)) as connection:
            return resolve_workbench_ids(connection, "emoji", identifiers)

    def set_status(self, digest: str, *, is_registered: bool, is_banned: bool) -> None:
        """设置表情当前的登记、禁用状态。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.set_status"
        ) as connection:
            connection.execute(
                "UPDATE emoji_assets SET is_registered = ?, is_banned = ? WHERE digest = ?",
                (is_registered and not is_banned, is_banned, digest),
            )

    def record_use(self, digest: str) -> None:
        """在确认发送成功后累计一次实际使用。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.record_use"
        ) as connection:
            connection.execute(
                "UPDATE emoji_assets SET use_count = use_count + 1, last_used_at = ? "
                "WHERE digest = ?",
                (self._clock.now().timestamp(), digest),
            )

    def unregister_curation_duplicate(self, digest: str) -> bool:
        """取消尚未人工审批的重复表情登记，保留图片和审批原件。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.curate_duplicate"
        ) as conn:
            changed = conn.execute(
                f"UPDATE emoji_assets SET is_registered=0 WHERE digest=? AND {_ACTIVE} "
                f"AND {_REVIEW}='unreviewed'",
                (digest,),
            ).rowcount
            if changed:
                _version(conn, digest)
            return bool(changed)

    def set_removed(self, keys: list[str], removed: bool) -> bool:
        """整批设置或撤销移除标记，保留媒体和登记、禁用状态。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.set_removed"
        ) as connection:
            for key in keys:
                prefix, _, value = key.partition(":")
                if prefix == "asset":
                    query = "SELECT 1 FROM emoji_assets WHERE digest = ?"
                elif prefix == "source":
                    query = "SELECT 1 FROM emoji_sources WHERE source_key = ? AND digest IS NULL"
                else:
                    return False
                if connection.execute(query, (value,)).fetchone() is None:
                    return False
            statement = (
                "INSERT OR IGNORE INTO emoji_removed VALUES (?)"
                if removed
                else "DELETE FROM emoji_removed WHERE entry_key = ?"
            )
            if not removed:
                restored = sum(
                    connection.execute(
                        """SELECT EXISTS (SELECT 1 FROM emoji_assets
                           JOIN emoji_removed ON entry_key = 'asset:' || digest
                           WHERE entry_key = ? AND is_registered AND NOT is_banned)""",
                        (key,),
                    ).fetchone()[0]
                    for key in set(keys)
                )
                if restored and _active_count(connection) + restored > self.registration_limit:
                    raise ValueError("恢复后将超过表情登记容量，请先取消旧登记。")
            for key in dict.fromkeys(keys):
                if connection.execute(statement, (key,)).rowcount and key.startswith("asset:"):
                    _version(connection, key.removeprefix("asset:"))
        return True

    def _has_slot(self, connection: Connection) -> bool:
        return _active_count(connection) < self.registration_limit

    @property
    def review_auto_register(self) -> bool:
        """Report the active approval policy without reading saved settings."""
        return self._review_auto_register

    def registration_count(self) -> int:
        """返回参与容量计算的现有登记数，不改变历史数据。"""
        with closing(open_connection(self._database_file)) as connection:
            return _active_count(connection)

    def is_registered(self, digest: str) -> bool:
        """检查上传条目的实际登记结果。"""
        with closing(open_connection(self._database_file)) as connection:
            row = connection.execute(
                f"SELECT 1 FROM emoji_assets WHERE digest = ? AND {_ACTIVE}", (digest,)
            ).fetchone()
        return row is not None

    @staticmethod
    def _check_replacement_target(row: Row | None) -> None:
        if (
            row is None
            or row["is_registered"]
            or row["is_banned"]
            or row["is_removed"]
            or row["review"] == "rejected"
            or not row["description"].strip()
        ):
            raise ValueError("新表情须未登记、未禁用、未移除、未被拒绝且有描述。")

    @staticmethod
    def _replacement(target: Row, previous: Row) -> EmojiReplacement:
        return EmojiReplacement(
            target["digest"],
            previous["digest"],
            target["version"],
            previous["version"],
            target["description"],
            previous["description"],
        )

    def browse(
        self, query: str, offset: int, limit: int, status: EmojiStatus = ""
    ) -> list[EmojiRecord]:
        """按描述或标签浏览表情，包含停用与文件缺失的条目。"""
        rows, _total = self.browse_page(query, offset, limit, status)
        return rows

    def browse_page(
        self,
        query: str,
        offset: int,
        limit: int,
        status: EmojiStatus = "",
        *,
        removed: bool = False,
        image_format: EmojiFormat = "",
        sort: EmojiSort = "recent",
        ascending: bool = False,
        review: EmojiReview | Literal[""] = "",
        is_registered: bool | None = None,
        is_banned: bool | None = None,
    ) -> tuple[list[EmojiRecord], int]:
        """按数据库登记的格式筛选和计数，只投影当前页。"""
        rows, total = self._browse_catalog_page(
            query,
            offset,
            limit,
            status,
            removed=removed,
            image_format=image_format,
            sort=sort,
            ascending=ascending,
            review=review,
            is_registered=is_registered,
            is_banned=is_banned,
            include_id=False,
        )
        attachments = None
        if rows:
            resolved = self._attachments.resolve()
            if resolved.is_relative_to(self._memory_dir.resolve()):
                attachments = resolved
        return [self._catalog_record(row, removed, attachments) for row in rows], total

    def workbench_page(
        self,
        query: str,
        offset: int,
        limit: int,
        status: EmojiStatus,
        *,
        removed: bool,
        image_format: EmojiFormat,
        sort: EmojiSort,
        ascending: bool,
        review: EmojiReview | Literal[""],
        is_registered: bool | None,
        is_banned: bool | None,
    ) -> tuple[list[tuple[int, EmojiRecord]], int]:
        """在同一个只读快照分页并查询编号，不探测附件。"""
        rows, total = self._browse_catalog_page(
            query,
            offset,
            limit,
            status,
            removed=removed,
            image_format=image_format,
            sort=sort,
            ascending=ascending,
            review=review,
            is_registered=is_registered,
            is_banned=is_banned,
            include_id=True,
        )
        entries = [
            (row["id"], self._catalog_record(row, removed, None))
            for row in rows
            if row["id"] is not None
        ]
        missing = len(rows) - len(entries)
        report_missing("emoji", missing)
        return entries, total - missing

    def _browse_catalog_page(
        self,
        query: str,
        offset: int,
        limit: int,
        status: EmojiStatus,
        *,
        removed: bool,
        image_format: EmojiFormat,
        sort: EmojiSort,
        ascending: bool,
        review: EmojiReview | Literal[""],
        is_registered: bool | None,
        is_banned: bool | None,
        include_id: bool,
    ) -> tuple[list[Row], int]:
        """共享表情目录筛选；如需编号，在分页后连接编号表。"""
        format_filter = "AND media_type = ?" if image_format else ""
        filtered = f"""{_CATALOG}, filtered AS MATERIALIZED (SELECT * FROM catalog
            WHERE (? = '' OR instr(lower(description), lower(?)) > 0
                OR instr(lower(tags), lower(?)) > 0)
                AND is_removed = ? AND (? = '' OR review = ?)
                AND (? IS NULL OR is_registered = ?)
                AND (? IS NULL OR is_banned = ?)
                AND CASE ? WHEN 'registered' THEN is_registered AND NOT is_banned
                    WHEN 'unregistered' THEN {_UNDESIGNATED}
                    WHEN 'known' THEN {_KNOWN}
                    WHEN 'unknown' THEN {_UNKNOWN}
                    WHEN 'banned' THEN is_banned ELSE 1 END {format_filter})"""
        params = (
            query,
            query,
            query,
            removed,
            review,
            review,
            is_registered,
            is_registered,
            is_banned,
            is_banned,
            status,
            *((f"image/{image_format}",) if image_format else ()),
        )
        column = _SORT_COLUMNS[sort]
        direction = "ASC" if ascending else "DESC"
        order = f"ORDER BY {column} IS NULL, {column} {direction}, digest, source"
        page = f"SELECT * FROM filtered {order} LIMIT ? OFFSET ?"
        if include_id:
            page = f"""SELECT page.*, identifier.id FROM ({page}) AS page
                LEFT JOIN learning_workbench_ids AS identifier ON identifier.kind = 'emoji'
                AND identifier.entry_key = coalesce(
                    'asset:' || page.digest, 'source:' || page.source)
                {order}"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            connection.execute("BEGIN")
            rows = connection.execute(
                f"""{filtered}, page AS ({page}), counts AS (SELECT count(*) AS total FROM filtered)
                SELECT page.*, counts.total FROM counts LEFT JOIN page ON TRUE {order}""",
                (*params, limit, offset),
            ).fetchall()
        return [row for row in rows if row["description"] is not None], rows[0]["total"]

    def catalog_entry(self, entry_key: str, *, removed: bool = False) -> EmojiRecord | None:
        """按稳定目录键读取一条表情；不接收文件路径。"""
        with closing(open_connection(self._database_file)) as connection:
            connection.execute("BEGIN")
            rows = connection.execute(
                f"""{_CATALOG}
                    SELECT * FROM catalog
                    WHERE coalesce('asset:' || digest, 'source:' || source) = ?
                      AND is_removed = ?""",
                (entry_key, removed),
            ).fetchall()
        if not rows:
            return None
        entry = replace(self._record(rows[0]), is_removed=removed)
        media_type = _file_media_type(self._attachment(entry.digest)) if entry.has_file else None
        return replace(entry, has_file=media_type is not None, media_type=media_type)

    def catalog_counts(self) -> dict[str, int]:
        """统计整个表情库，移除、禁用、登记和未登记互不重叠。"""
        with closing(open_connection(self._database_file)) as connection:
            row = connection.execute(
                f"""{_CATALOG} SELECT count(*) AS total,
                    count(CASE WHEN is_removed THEN 1 END) AS removed,
                    count(CASE WHEN NOT is_removed AND is_banned THEN 1 END) AS banned,
                    count(CASE WHEN NOT is_removed AND NOT is_banned AND is_registered
                        THEN 1 END) AS registered,
                    count(CASE WHEN NOT is_removed AND {_UNDESIGNATED}
                        THEN 1 END) AS unregistered,
                    count(CASE WHEN NOT is_removed AND {_KNOWN} THEN 1 END) AS known,
                    count(CASE WHEN NOT is_removed AND {_UNKNOWN} THEN 1 END) AS unknown
                    FROM catalog"""
            ).fetchone()
        return dict(row)

    def _catalog_record(self, row: Row, removed: bool, attachments: Path | None) -> EmojiRecord:
        """映射目录行；格式取入库字段，文件仅检查是否仍存在。"""
        digest = row["digest"]
        has_file = False
        if attachments is not None and digest is not None and _DIGEST.fullmatch(digest):
            with suppress(FileNotFoundError, NotADirectoryError):
                has_file = S_ISREG((attachments / digest).lstat().st_mode)
        return self._record(row, has_file=has_file, removed=removed, media_type=row["media_type"])

    def catalog_format_counts(self) -> dict[str, int]:
        """按入库时记录的格式列分组计数，不打开附件；移除与审批状态不改变全库口径。

        `media_type` 为 NULL 的行（格式未知或原件缺失）不归入任何格式（D211 第一条）。
        """
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                f"""{_CATALOG}
                    SELECT media_type, count(*) AS total FROM catalog
                    WHERE media_type IS NOT NULL
                    GROUP BY media_type"""
            ).fetchall()
        return dict(
            sorted((row["media_type"].removeprefix("image/"), int(row["total"])) for row in rows)
        )

    def read_media(self, digest: str) -> bytes | None:
        """读回表情字节，校验文件格式和内容地址。"""
        path = self._attachment(digest)
        if path is None:
            return None
        try:
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            return None
        return data if sha256(data).hexdigest() == digest and emoji_media_type(data) else None

    def allows_send(self, digest: str) -> bool:
        """使用当前登记、封禁、移除和审核状态核对指定内容指纹。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            return (
                connection.execute(
                    f"SELECT 1 FROM emoji_assets WHERE digest = ? AND {_SENDABLE}",
                    (digest,),
                ).fetchone()
                is not None
            )

    def read_sendable(self, digest: str) -> bytes | None:
        """实际发送时再次核对表情使用资格，并读取完整媒体。"""
        return self.read_media(digest) if self.allows_send(digest) else None

    def read_catalog_media(self, digest: str) -> bytes | None:
        """读取目录里已有的表情原件，包含未登记或禁用的原件。"""
        with closing(open_connection(self._database_file)) as connection:
            entry = connection.execute(
                "SELECT 1 FROM emoji_assets WHERE digest = ?", (digest,)
            ).fetchone()
        return self.read_media(digest) if entry else None

    def thumbnail_digests(self) -> set[str]:
        """从权威目录读取现役媒体键，不扫描陌生素材文件。"""
        with closing(open_connection(self._database_file)) as connection:
            return {
                row["digest"]
                for row in connection.execute(
                    f"{_CATALOG} SELECT digest FROM catalog WHERE NOT is_removed"
                )
                if row["digest"] is not None
            }

    def read_catalog_description(self, digest: str) -> str | None:
        """按内容指纹读取未移除的表情描述；不推断描述作者。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            entry = connection.execute(
                """SELECT description FROM emoji_assets WHERE digest = ? AND NOT EXISTS (
                    SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (digest,),
            ).fetchone()
        return (entry["description"].strip() or None) if entry is not None else None

    def read_catalog_tags(self, digest: str) -> tuple[str, ...]:
        """读取未移除表情的扁平标签，不改变登记或审核状态。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            entry = connection.execute(
                """SELECT tags, emotion_tags, content_tags FROM emoji_assets
                   WHERE digest = ? AND NOT EXISTS (
                       SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (digest,),
            ).fetchone()
        if entry is None:
            return ()
        emotion = tuple(json.loads(entry["emotion_tags"]))
        content = tuple(json.loads(entry["content_tags"]))
        if not emotion and not content:
            content = tuple(json.loads(entry["tags"]))
        return (*emotion, *content)

    def read_sendable_catalog_match(self, digest: str) -> tuple[str, EmojiTags] | None:
        """只读返回仍可发送的精确摘要描述和标签。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            entry = connection.execute(
                f"""SELECT description, tags, emotion_tags, content_tags
                    FROM emoji_assets WHERE digest = ? AND {_SENDABLE}""",
                (digest,),
            ).fetchone()
        if entry is None:
            return None
        emotion = tuple(json.loads(entry["emotion_tags"]))
        content = tuple(json.loads(entry["content_tags"]))
        if not emotion and not content:
            content = tuple(json.loads(entry["tags"]))
        description = entry["description"].strip()
        if not description and not emotion and not content:
            return None
        return description, EmojiTags(emotion, content)

    def _record(
        self,
        row: Row,
        *,
        has_file: bool | None = None,
        removed: bool = False,
        media_type: str | None = None,
    ) -> EmojiRecord:
        if has_file is None:
            path = self._attachment(row["digest"])
            has_file = path is not None and path.is_file()
        return EmojiRecord(
            row["digest"],
            row["description"],
            tuple(json.loads(row["tags"])),
            bool(row["is_registered"]),
            bool(row["is_banned"]),
            row["collection_count"],
            row["use_count"],
            has_file,
            row["source"],
            review=row["review"],
            collected_at=row["first_collected_at"],
            last_used_at=row["last_used_at"],
            emotion_tags=tuple(json.loads(row["emotion_tags"])),
            content_tags=tuple(json.loads(row["content_tags"])),
            is_removed=removed,
            media_type=media_type,
        )

    def _attachment(self, digest: str | None) -> Path | None:
        if digest is None or _DIGEST.fullmatch(digest) is None:
            return None
        path = self._attachments / digest
        return (
            path
            if not path.is_symlink() and path.resolve().is_relative_to(self._memory_dir.resolve())
            else None
        )

    def _write_media(self, digest: str, data: bytes) -> None:
        self._attachments.mkdir(parents=True, exist_ok=True)
        path = self._attachment(digest)
        if path is None:
            raise OSError("表情归档目录不可用。")
        if self.read_media(digest) is not None:
            return
        with NamedTemporaryFile(dir=self._attachments, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(data)
                stream.close()
                try:
                    path.hardlink_to(temporary)
                except FileExistsError:
                    if self.read_media(digest) is None:
                        raise OSError("表情归档文件与内容地址不符。") from None
            finally:
                temporary.unlink(missing_ok=True)

    def candidates(self) -> list[EmojiRecord]:
        """列出已经登记、未被拒绝或禁用且有本地媒体的表情。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                   WHERE {_SENDABLE}
                   ORDER BY use_count, last_used_at, digest"""
            ).fetchall()
        unavailable = self._unavailable_digests
        return [
            entry
            for row in rows
            if row["digest"] not in unavailable and (entry := self._record(row)).has_file
        ]
