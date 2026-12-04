"""按内容哈希维护学习页和回复流程使用的表情库。"""

import json
import logging
import math
import re
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing, nullcontext, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from sqlite3 import Connection, Row
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from typing import Literal

from PIL import Image, ImageSequence

from aureus.common import Clock
from aureus.common.config import DEFAULT_EMOJI_REGISTRATION_LIMIT
from aureus.common.image_signatures import image_mime
from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.memory.emoji_thumbnails import EmojiThumbnailCache
from aureus.memory.history import MemorySource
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
# 向量失败后的退避：首次 30 分钟，逐次翻倍，封顶 24 小时（D151）。
_RETRY_BASE_SECONDS = 30 * 60
_RETRY_MAX_SECONDS = 24 * 60 * 60
type EmojiStatus = Literal["", "registered", "unregistered", "known", "unknown", "banned"]
type EmojiReview = Literal["unreviewed", "approved", "rejected"]
type EmojiVerdict = Literal["approved", "rejected"]
type EmojiVectorKind = Literal["tag", "image"]
type EmojiVectorAxis = Literal["", "emotion", "content"]
type EmojiFormat = Literal["", "png", "jpeg", "gif", "webp"]
type EmojiSort = Literal["recent", "most_used", "most_collected", "last_used"]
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


@dataclass(frozen=True)
class EmojiTags:
    """表情语义按情绪与内容分组。"""

    emotion: tuple[str, ...] = ()
    content: tuple[str, ...] = ()


@dataclass(frozen=True)
class EmojiRecord:
    """一份表情媒体及其当前登记、使用和可读状态。"""

    digest: str | None
    description: str
    tags: tuple[str, ...]
    is_registered: bool
    is_banned: bool
    collection_count: int
    use_count: int
    has_file: bool
    source: str | None = None
    is_removed: bool = False
    media_type: str | None = None
    review: EmojiReview = "unreviewed"
    collected_at: float | None = None
    last_used_at: float | None = None
    emotion_tags: tuple[str, ...] = ()
    content_tags: tuple[str, ...] = ()

    @property
    def entry_key(self) -> str:
        """有摘要时定位媒体，否则定位保留的迁入原件。"""
        return f"asset:{self.digest}" if self.digest else f"source:{self.source}"

    @property
    def grouped_tags(self) -> EmojiTags:
        """返回按新维度分组的标签，并兼容旧平铺标签。"""
        content = self.content_tags
        if not content and not self.emotion_tags:
            content = self.tags
        return EmojiTags(self.emotion_tags, content)

    def vector_text(self, axis: EmojiVectorAxis) -> str | None:
        """返回对应维度的标签文本；没有内容标签时使用可读描述。"""
        tags = self.grouped_tags.emotion if axis == "emotion" else self.grouped_tags.content
        if not tags and axis == "content" and not self.grouped_tags.emotion:
            return self.description.strip() or None
        return "，".join(tags) or None


@dataclass(frozen=True)
class EmojiReviewResult:
    """同一事务内的审批与实际登记结果。"""

    review: EmojiVerdict
    is_registered: bool
    reason: str | None = None


@dataclass(frozen=True)
class EmojiIntegrityPreview:
    """当前活跃登记条目的原件检查统计与问题示例。"""

    checked: int
    unavailable: int
    examples: tuple[str, ...]


@dataclass(frozen=True)
class EmojiReplacement:
    """指定新旧内容地址及当前可审核的登记版本，不携带文件路径。"""

    incoming: str
    outgoing: str
    incoming_version: int
    outgoing_version: int
    incoming_description: str
    outgoing_description: str


@dataclass(frozen=True)
class EmojiMaterial:
    """一份经过预检的素材及其来源声明；不带登记或审批权限。"""

    digest: str
    data: bytes
    description: str
    source_license: str


@dataclass(frozen=True)
class ImportedEmoji:
    """一条旧表情记录的稳定来源、媒体地址及原始元数据。"""

    source: MemorySource
    digest: str | None
    description: str
    is_registered: bool
    is_banned: bool
    collection_count: int
    use_count: int
    collected_at: float | None
    last_used_at: float | None
    original: str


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


class EmojiStore:
    """维护资源目录及内容寻址附件，各操作使用独立连接。"""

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
        self._database_file = database_file
        self._memory_dir = memory_dir
        self._attachments = memory_dir / "attachments"
        self.thumbnails = EmojiThumbnailCache(memory_dir, self.thumbnail_digests)
        self._clock = clock
        self.registration_limit = registration_limit
        self._review_auto_register = review_auto_register
        self._write_queue = write_queue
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

    def collect(
        self,
        data: bytes,
        *,
        description: str = "",
        tags: tuple[str, ...] = (),
        register: bool = False,
    ) -> EmojiRecord:
        """按内容收集图片，确认描述时可登记本次收集的表情。"""
        media_type = emoji_media_type(data)
        if media_type is None:
            raise ValueError("该文件格式不能作为表情收集。")
        digest = sha256(data).hexdigest()
        self._write_media(digest, data)
        description = description.strip()
        with write_transaction(self._database_file, operation="memory.emoji.collect") as connection:
            previous_row = connection.execute(
                f"SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets WHERE digest = ?",
                (digest,),
            ).fetchone()
            previous = self._record(previous_row) if previous_row is not None else None
            can_register = register and bool(description) and self._has_slot(connection)
            row = connection.execute(
                f"""INSERT INTO emoji_assets
                   (digest, description, tags, is_registered, is_banned, collection_count,
                    use_count, first_collected_at, last_used_at, media_type)
                   VALUES (?, ?, ?, ?, 0, 1, 0, ?, NULL, ?)
                   ON CONFLICT(digest) DO UPDATE SET collection_count = collection_count + ?,
                       is_registered = is_registered OR (
                           excluded.is_registered AND NOT is_banned AND description = ''
                           AND {_REVIEW} <> 'rejected' AND NOT EXISTS (
                               SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || ?)),
                       description = CASE WHEN description = '' THEN excluded.description
                                          ELSE description END,
                       tags = CASE WHEN tags = '[]' THEN excluded.tags ELSE tags END
                   RETURNING *, NULL AS source, {_REVIEW} AS review,
                       EXISTS (SELECT 1 FROM emoji_removed
                       WHERE entry_key = 'asset:' || ?) AS is_removed""",
                (
                    digest,
                    description,
                    json.dumps(tags, ensure_ascii=False),
                    can_register,
                    self._clock.now().timestamp(),
                    media_type,
                    int(not register),
                    digest,
                    digest,
                ),
            ).fetchone()
            identify_workbench_ids(connection, "emoji", (f"asset:{digest}",))
            if previous is not None:
                _invalidate_changed_tag_vectors(connection, previous, self._record(row))
        return replace(self._record(row), is_removed=bool(row["is_removed"]))

    @staticmethod
    def _clean_grouped_tags(tags: EmojiTags) -> EmojiTags:
        cleaned = EmojiTags(
            tuple(dict.fromkeys(tag.strip() for tag in tags.emotion if tag.strip())),
            tuple(dict.fromkeys(tag.strip() for tag in tags.content if tag.strip())),
        )
        flat = (*cleaned.emotion, *cleaned.content)
        if len(flat) > MAX_EMOJI_TAGS or any(len(tag) > MAX_EMOJI_TAG for tag in flat):
            raise ValueError("最多填写 20 个标签，每个不超过 40 字。")
        return cleaned

    def register_recognition(self, digest: str, tags: EmojiTags | tuple[str, ...]) -> bool:
        """登记初次识别；旧平铺标签作为内容，不推断情绪。"""
        grouped = tags if isinstance(tags, EmojiTags) else EmojiTags(content=tags)
        grouped = self._clean_grouped_tags(grouped)
        if not grouped.content and not grouped.emotion:
            raise ValueError("表情缺少分组识别标签。")
        if len(grouped.content) > MAX_EMOJI_RECOGNITION_TAGS:
            raise ValueError("表情内容标签数量不可用。")
        if len(grouped.emotion) > MAX_EMOJI_RECOGNITION_TAGS:
            raise ValueError("表情情绪标签数量不可用。")
        tags = (*grouped.emotion, *grouped.content)
        description = "，".join(tags)
        with write_transaction(
            self._database_file, operation="memory.emoji.register_recognition"
        ) as connection:
            can_register = self._has_slot(connection)
            previous_row = connection.execute(
                f"SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets WHERE digest = ?",
                (digest,),
            ).fetchone()
            changed = connection.execute(
                f"""UPDATE emoji_assets SET description = ?, tags = ?,
                        emotion_tags = ?, content_tags = ?, is_registered = ?
                   WHERE digest = ? AND NOT is_registered AND NOT is_banned
                     AND {_REVIEW} <> 'rejected'
                     AND description = '' AND tags = '[]' AND NOT EXISTS (
                         SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (
                    description,
                    json.dumps(tags, ensure_ascii=False),
                    json.dumps(grouped.emotion, ensure_ascii=False),
                    json.dumps(grouped.content, ensure_ascii=False),
                    can_register,
                    digest,
                ),
            ).rowcount
            if changed and previous_row is not None:
                updated_row = connection.execute(
                    f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                        WHERE digest = ?""",
                    (digest,),
                ).fetchone()
                _invalidate_changed_tag_vectors(
                    connection, self._record(previous_row), self._record(updated_row)
                )
            return bool(changed and can_register)

    def iter_missing_emotion(self, limit: int, after: str = "") -> list[EmojiRecord]:
        """按指纹读取可整理目录项；媒体可读性由 read_label_media 单独校验。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                    WHERE digest > ? AND NOT is_banned AND {_REVIEW} <> 'rejected'
                      AND NOT EXISTS (SELECT 1 FROM emoji_removed
                          WHERE entry_key = 'asset:' || emoji_assets.digest)
                      AND emotion_tags = '[]'
                    ORDER BY digest LIMIT ?""",
                (after, limit),
            ).fetchall()
        return [self._record(row) for row in rows]

    def read_label_media(self, digest: str) -> bytes | None:
        """读取仍可供标签整理的本地原件，不要求已经登记。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            eligible = connection.execute(
                f"""SELECT 1 FROM emoji_assets WHERE digest = ? AND NOT is_banned
                    AND {_REVIEW} <> 'rejected' AND NOT EXISTS (
                        SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (digest,),
            ).fetchone()
        return self.read_media(digest) if eligible else None

    def fill_missing_tags(
        self,
        digest: str,
        tags: EmojiTags,
        *,
        description: str = "",
    ) -> bool:
        """只補缺少的情緒標籤，不覆蓋已保存的內容標籤。"""
        cleaned = self._clean_grouped_tags(tags)
        with write_transaction(
            self._database_file, operation="memory.emoji.fill_tags"
        ) as connection:
            previous_row = connection.execute(
                f"SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets WHERE digest = ?",
                (digest,),
            ).fetchone()
            changed = connection.execute(
                f"""UPDATE emoji_assets SET emotion_tags = ?,
                        description = CASE WHEN trim(description) = '' THEN ? ELSE description END,
                        content_tags = CASE
                        WHEN content_tags = '[]' THEN tags ELSE content_tags END
                    WHERE digest = ? AND emotion_tags = '[]' AND NOT is_banned
                      AND {_REVIEW} <> 'rejected' AND NOT EXISTS (
                          SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (json.dumps(cleaned.emotion, ensure_ascii=False), description, digest),
            ).rowcount
            if changed and previous_row is not None:
                updated_row = connection.execute(
                    f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                        WHERE digest = ?""",
                    (digest,),
                ).fetchone()
                _invalidate_changed_tag_vectors(
                    connection, self._record(previous_row), self._record(updated_row)
                )
            return bool(changed)

    def import_records(self, records: Iterable[ImportedEmoji]) -> tuple[int, int]:
        """按来源增量登记，返回新增来源和内容地址数。"""
        source_count = asset_count = 0
        with write_transaction(
            self._database_file, operation="memory.emoji.import_records"
        ) as connection:
            for row in records:
                source = row.source.encode()
                if connection.execute(
                    "SELECT 1 FROM emoji_sources WHERE source_key = ?", (source,)
                ).fetchone():
                    continue
                if row.digest is not None:
                    asset_count += connection.execute(
                        """INSERT INTO emoji_assets
                           (digest, description, tags, is_registered, is_banned,
                            collection_count, use_count, first_collected_at, last_used_at)
                           VALUES (?, ?, '[]', ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(digest) DO NOTHING""",
                        (
                            row.digest,
                            row.description,
                            row.is_registered,
                            row.is_banned,
                            row.collection_count,
                            row.use_count,
                            row.collected_at,
                            row.last_used_at,
                        ),
                    ).rowcount
                source_count += connection.execute(
                    "INSERT INTO emoji_sources VALUES (?, ?, ?)", (source, row.digest, row.original)
                ).rowcount
                identify_workbench_ids(
                    connection,
                    "emoji",
                    (f"asset:{row.digest}" if row.digest is not None else f"source:{source}",),
                )
        return source_count, asset_count

    def upload(
        self,
        data: bytes,
        *,
        registration_description: str | None = None,
        tags: tuple[str, ...] = (),
        is_registered: bool | None = None,
        allowed: Callable[[], bool] = lambda: True,
    ) -> tuple[str, bool]:
        """存入经过检查的媒体，返回内容地址和是否新建；重复上传不改元数据。"""
        description = _clean_description(registration_description or "")
        tags = tuple(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))
        if len(tags) > MAX_EMOJI_TAGS or any(len(tag) > MAX_EMOJI_TAG for tag in tags):
            raise ValueError("最多填写 20 个标签，每个不超过 40 字。")
        registered = (
            registration_description is not None if is_registered is None else is_registered
        )
        if registered and not description:
            raise ValueError(_REGISTRATION_DESCRIPTION_REQUIRED)
        _validate_image(data)
        media_type = emoji_media_type(data)
        digest = sha256(data).hexdigest()
        with write_transaction(self._database_file, operation="memory.emoji.upload") as connection:
            if not allowed():
                raise PermissionError("登录已失效，未保存表情。")
            self._write_media(digest, data)
            registered = registered and self._has_slot(connection)
            created = connection.execute(
                """INSERT INTO emoji_assets
                   (digest, description, tags, is_registered, is_banned, collection_count,
                    use_count, first_collected_at, last_used_at, media_type)
                   VALUES (?, ?, ?, ?, 0, 0, 0, ?, NULL, ?)
                   ON CONFLICT(digest) DO NOTHING""",
                (
                    digest,
                    description,
                    json.dumps(tags, ensure_ascii=False),
                    registered,
                    self._clock.now().timestamp(),
                    media_type,
                ),
            ).rowcount
            identify_workbench_ids(connection, "emoji", (f"asset:{digest}",))
        return digest, bool(created)

    def update_catalog(
        self,
        digest: str,
        *,
        description: str | None = None,
        tags: tuple[str, ...] | None = None,
        is_registered: bool | None = None,
        is_banned: bool | None = None,
    ) -> bool:
        """修订当前目录字段，不改媒体、计数和迁移来源；禁用独立于登记。"""
        if description is not None:
            description = _clean_description(description)
        if tags is not None:
            tags = tuple(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))
            if len(tags) > MAX_EMOJI_TAGS or any(len(tag) > MAX_EMOJI_TAG for tag in tags):
                raise ValueError("最多填写 20 个标签，每个不超过 40 字。")
        media_error = ""
        if is_registered is True or is_banned is False:
            data = self.read_media(digest)
            if data is None:
                media_error = "找不到可用原件，不能登记或恢复使用。"
            else:
                try:
                    _validate_image(data)
                except ValueError as error:
                    media_error = str(error)
        with write_transaction(
            self._database_file, operation="memory.emoji.update_catalog"
        ) as connection:
            row = connection.execute(
                f"""SELECT *, NULL AS source, {_REVIEW} AS review, EXISTS (
                    SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest
                ) AS is_removed FROM emoji_assets WHERE digest = ?""",
                (digest,),
            ).fetchone()
            if row is None:
                return False
            new_description = row["description"] if description is None else description
            registered = bool(row["is_registered"]) if is_registered is None else is_registered
            banned = bool(row["is_banned"]) if is_banned is None else is_banned
            registering = registered and not row["is_registered"]
            restoring = registered and not banned and row["is_banned"]
            if (
                registered
                and (registering or restoring or description is not None)
                and not (new_description.strip())
            ):
                raise ValueError(_REGISTRATION_DESCRIPTION_REQUIRED)
            if (registering or restoring) and media_error:
                raise ValueError(media_error)
            if (registering or restoring) and not banned:
                if row["is_removed"] or row["review"] == "rejected":
                    raise ValueError("已移除或被拒绝的表情不能登记。")
                if not self._has_slot(connection):
                    raise ValueError("登记容量已满，请先取消旧登记或使用替换。")
            previous = self._record(row)
            connection.execute(
                """UPDATE emoji_assets SET description = ?, tags = ?, is_registered = ?,
                   is_banned = ?, content_tags = coalesce(?, content_tags) WHERE digest = ?""",
                (
                    new_description,
                    row["tags"] if tags is None else json.dumps(tags, ensure_ascii=False),
                    registered,
                    banned,
                    None if tags is None else json.dumps(tags, ensure_ascii=False),
                    digest,
                ),
            )
            updated_row = connection.execute(
                f"SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets WHERE digest = ?",
                (digest,),
            ).fetchone()
            _invalidate_changed_tag_vectors(connection, previous, self._record(updated_row))
        return True

    def review_catalog(self, digest: str, verdict: EmojiVerdict) -> EmojiReviewResult | None:
        """保存审批；通过后按容量占用空位，拒绝只拦截发送。"""
        data = self.read_media(digest) if verdict == "approved" else None
        if data is not None:
            _validate_image(data)
        operation = "memory.emoji.review_catalog"

        def review(connection: Connection) -> EmojiReviewResult | None:
            row = connection.execute(
                """SELECT description, is_registered, is_banned FROM emoji_assets
                   WHERE digest = ? AND NOT EXISTS (
                       SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            registered = bool(row["is_registered"])
            reason = None
            if verdict == "approved" and data is None:
                raise ValueError("找不到可用原件，不能通过表情审批。")
            changed = connection.execute(
                """INSERT INTO emoji_reviews VALUES (?, ?)
                   ON CONFLICT(digest) DO UPDATE SET verdict = excluded.verdict
                   WHERE verdict <> excluded.verdict""",
                (digest, verdict),
            ).rowcount
            if verdict == "approved" and not registered:
                if row["is_banned"]:
                    reason = "banned"
                elif not row["description"].strip():
                    reason = "missing_description"
                elif not self._review_auto_register:
                    reason = "auto_register_disabled"
                elif not self._has_slot(connection):
                    reason = "capacity_full"
                else:
                    connection.execute(
                        "UPDATE emoji_assets SET is_registered = 1 WHERE digest = ?", (digest,)
                    )
                    registered = True
            if changed and registered == bool(row["is_registered"]):
                _version(connection, digest)
            return EmojiReviewResult(verdict, registered, reason)

        if self._write_queue is not None:
            return self._write_queue.submit(operation, WritePriority.USER, review).result()
        with write_transaction(self._database_file, operation=operation) as connection:
            return review(connection)

    def set_status(self, digest: str, *, is_registered: bool, is_banned: bool) -> None:
        """设置表情当前的登记、禁用状态。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.set_status"
        ) as connection:
            connection.execute(
                "UPDATE emoji_assets SET is_registered = ?, is_banned = ? WHERE digest = ?",
                (is_registered, is_banned, digest),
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

    def export_materials(self, keys: list[str], source_license: str) -> list[EmojiMaterial]:
        """只取明示选中的未移除资产；每份原件必须可完整读取。"""
        materials = []
        with closing(open_connection(self._database_file)) as connection:
            connection.execute("BEGIN")
            for key in dict.fromkeys(keys):
                if not key.startswith("asset:"):
                    raise ValueError("没有原图的档案不能导出为素材。")
                digest = key.removeprefix("asset:")
                row = self._replacement_row(connection, digest)
                data = (
                    self.read_media(digest) if row is not None and not row["is_removed"] else None
                )
                if row is None or data is None:
                    raise ValueError("有选中的素材已移除或缺少原件。")
                _validate_image(data)
                materials.append(EmojiMaterial(digest, data, row["description"], source_license))
        return materials

    def import_materials(
        self, materials: list[EmojiMaterial], *, confirmed: bool, register: bool
    ) -> dict[str, int]:
        """按内容键去重，只登记已确认的新素材，返回预检或实际数量。"""
        transaction = (
            write_transaction(self._database_file, operation="memory.emoji.import_materials")
            if confirmed
            else closing(open_connection(self._database_file))
        )
        with transaction as connection, nullcontext() if confirmed else connection:
            if not confirmed:
                connection.execute("BEGIN")
            slots = max(0, self.registration_limit - _active_count(connection))
            added = registered = skipped = no_slot = no_description = 0
            for material in materials:
                if self._replacement_row(connection, material.digest) is not None:
                    skipped += 1
                    continue
                can_register = register and bool(material.description) and slots > 0
                if confirmed:
                    self._write_media(material.digest, material.data)
                    connection.execute(
                        """INSERT INTO emoji_assets
                           (digest, description, tags, is_registered, is_banned,
                            collection_count, use_count, first_collected_at, last_used_at,
                            media_type)
                           VALUES (?, ?, '[]', ?, 0, 0, 0, ?, NULL, ?)""",
                        (
                            material.digest,
                            material.description,
                            can_register,
                            self._clock.now().timestamp(),
                            emoji_media_type(material.data),
                        ),
                    )
                    source = MemorySource("aureus", "main", "emoji_materials", (material.digest,))
                    connection.execute(
                        "INSERT INTO emoji_sources VALUES (?, ?, ?)",
                        (
                            source.encode(),
                            material.digest,
                            json.dumps(
                                {"source_license": material.source_license}, ensure_ascii=False
                            ),
                        ),
                    )
                    identify_workbench_ids(connection, "emoji", (f"asset:{material.digest}",))
                added += 1
                if can_register:
                    registered += 1
                    slots -= 1
                elif register and not material.description:
                    no_description += 1
                elif register:
                    no_slot += 1
        return {
            "added": added,
            "registered": registered,
            "skipped": skipped,
            "capacity_blocked": no_slot,
            "missing_description": no_description,
        }

    def replacement_options(self, incoming: str, offset: int, limit: int) -> list[EmojiReplacement]:
        """读取一页可撤销登记的替换对象，供预览或独立建议使用。"""
        with closing(open_connection(self._database_file)) as connection:
            connection.execute("BEGIN")
            target = self._replacement_row(connection, incoming)
            self._check_replacement_target(target)
            assert target is not None
            rows = connection.execute(
                f"""SELECT digest FROM emoji_assets WHERE {_ACTIVE}
                    ORDER BY use_count, last_used_at, digest LIMIT ? OFFSET ?""",
                (limit, offset),
            ).fetchall()
            return [
                self._replacement(target, previous)
                for row in rows
                if (previous := self._replacement_row(connection, row["digest"])) is not None
            ]

    def confirm_replacement(
        self, incoming: str, outgoing: str, incoming_version: int, outgoing_version: int
    ) -> None:
        """确认旧登记撤销与新登记生效，原件及审批均不变。"""
        data = self.read_media(incoming)
        if data is None:
            raise ValueError("找不到可用原件，不能替换。")
        _validate_image(data)
        with write_transaction(
            self._database_file, operation="memory.emoji.confirm_replacement"
        ) as connection:
            target = self._replacement_row(connection, incoming)
            previous = self._replacement_row(connection, outgoing)
            self._check_replacement_target(target)
            if (
                target is None
                or previous is None
                or not previous["is_active"]
                or target["version"] != incoming_version
                or previous["version"] != outgoing_version
            ):
                raise ValueError("登记或审批已变更，请重新预览。")
            connection.execute(
                "UPDATE emoji_assets SET is_registered = 0 WHERE digest = ?", (outgoing,)
            )
            connection.execute(
                "UPDATE emoji_assets SET is_registered = 1 WHERE digest = ?", (incoming,)
            )

    @staticmethod
    def _replacement_row(connection: Connection, digest: str) -> Row | None:
        return connection.execute(
            f"""SELECT emoji_assets.*, {_ACTIVE} AS is_active, {_REVIEW} AS review,
                coalesce(version, 0) AS version, EXISTS (SELECT 1 FROM emoji_removed
                WHERE entry_key = 'asset:' || digest) AS is_removed
                FROM emoji_assets LEFT JOIN emoji_registration_versions USING (digest)
                WHERE digest = ?""",
            (digest,),
        ).fetchone()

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
                    WHEN 'unregistered' THEN NOT is_registered AND NOT is_banned
                    WHEN 'known' THEN NOT is_registered AND NOT is_banned
                        AND description <> ''
                    WHEN 'unknown' THEN NOT is_registered AND NOT is_banned
                        AND description = ''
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
                    count(CASE WHEN NOT is_removed AND NOT is_banned AND NOT is_registered
                        THEN 1 END) AS unregistered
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

    def preview_integrity(self, limit: int) -> EmojiIntegrityPreview:
        """核对活跃登记条目的原件，不改变登记状态或媒体。"""
        checked, unavailable = self._check_integrity()
        return EmojiIntegrityPreview(
            checked,
            len(unavailable),
            tuple(description for _, description in unavailable[: max(0, limit)]),
        )

    def refresh_sendable_pool(self) -> None:
        """按现有原件检查刷新内存排除项，不修改目录和文件。"""
        _, unavailable = self._check_integrity()
        self._unavailable_digests = frozenset(digest for digest, _ in unavailable if digest)

    def _check_integrity(self) -> tuple[int, list[tuple[str | None, str]]]:
        with closing(open_connection(self._database_file)) as connection:
            rows = connection.execute(
                f"""{_CATALOG} SELECT digest, description FROM catalog
                    WHERE is_registered AND NOT is_banned AND NOT is_removed
                    ORDER BY digest, source"""
            ).fetchall()
        unavailable = [
            (digest, row["description"])
            for row in rows
            if (digest := row["digest"]) is None or self.read_media(digest) is None
        ]
        return len(rows), unavailable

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

    def candidate_count(self) -> int:
        """按数据库发送条件和格式列计数，减去内存里已知不可用的指纹（D211 第二条）。

        选择器 `candidates()` 的发送前原件检查不变；这里只用于统计，不读文件。
        """
        unavailable = tuple(sorted(self._unavailable_digests))
        exclusion = (
            f" AND digest NOT IN ({','.join('?' for _ in unavailable)})" if unavailable else ""
        )
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            return int(
                connection.execute(
                    f"""SELECT count(*) FROM emoji_assets
                        WHERE {_SENDABLE} AND media_type IS NOT NULL{exclusion}""",
                    unavailable,
                ).fetchone()[0]
            )

    def record_vector_retry(
        self,
        digest: str,
        kind: EmojiVectorKind,
        axis: EmojiVectorAxis,
        space: str,
        now: datetime,
        reason: str,
    ) -> None:
        """记录一次向量构建失败，按次数延长退避（D151）。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.record_vector_retry"
        ) as connection:
            row = connection.execute(
                """SELECT attempts FROM emoji_vector_retries
                   WHERE digest = ? AND kind = ? AND axis = ? AND space = ?""",
                (digest, kind, axis, space),
            ).fetchone()
            attempts = (int(row["attempts"]) if row is not None else 0) + 1
            delay = min(_RETRY_BASE_SECONDS * 2 ** (attempts - 1), _RETRY_MAX_SECONDS)
            retry_after = (now + timedelta(seconds=delay)).isoformat(timespec="microseconds")
            connection.execute(
                """INSERT INTO emoji_vector_retries VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest, kind, axis, space) DO UPDATE SET
                       attempts = excluded.attempts, retry_after = excluded.retry_after,
                       reason = excluded.reason""",
                (digest, kind, axis, space, attempts, retry_after, reason),
            )

    def clear_vector_retry(
        self, digest: str, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> None:
        """向量写入成功后删除对应退避记录。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.clear_vector_retry"
        ) as connection:
            connection.execute(
                """DELETE FROM emoji_vector_retries
                   WHERE digest = ? AND kind = ? AND axis = ? AND space = ?""",
                (digest, kind, axis, space),
            )

    def iter_vector_targets(
        self,
        kind: EmojiVectorKind,
        axis: EmojiVectorAxis,
        space: str,
        limit: int,
        *,
        now: datetime | None = None,
    ) -> list[EmojiRecord]:
        """按维度返回当前可发送且缺少向量的候选；给了时刻就跳过退避期内的条目。"""
        if kind == "tag" and axis not in {"emotion", "content"}:
            raise ValueError("标签向量必须指定 emotion 或 content 维度。")
        if kind == "image" and axis != "":
            raise ValueError("图片向量不使用标签维度。")
        candidates = self.candidates()
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                "SELECT digest FROM emoji_vectors WHERE kind = ? AND axis = ? AND space = ?",
                (kind, axis, space),
            ).fetchall()
            established = {row["digest"] for row in rows}
            retrying: set[str] = set()
            if now is not None:
                retrying = {
                    row["digest"]
                    for row in connection.execute(
                        """SELECT digest FROM emoji_vector_retries
                           WHERE kind = ? AND axis = ? AND space = ? AND retry_after > ?""",
                        (kind, axis, space, now.isoformat(timespec="microseconds")),
                    )
                }
        return [
            item
            for item in candidates
            if item.digest not in established
            and item.digest not in retrying
            and (kind != "tag" or item.vector_text(axis) is not None)
        ][:limit]

    def read_vector(
        self, digest: str, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> tuple[float, ...] | None:
        """读取精确类别和模型空间下的向量。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            row = connection.execute(
                """SELECT vector FROM emoji_vectors
                   WHERE digest = ? AND kind = ? AND axis = ? AND space = ?""",
                (digest, kind, axis, space),
            ).fetchone()
        return tuple(json.loads(row["vector"])) if row else None

    def read_vectors(
        self, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> dict[str, tuple[float, ...]]:
        """批量读取精确向量空间，不返回其他轴或类别。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                """SELECT digest, vector FROM emoji_vectors
                   WHERE kind = ? AND axis = ? AND space = ?""",
                (kind, axis, space),
            ).fetchall()
        return {row["digest"]: tuple(json.loads(row["vector"])) for row in rows}

    def write_vector(
        self,
        digest: str,
        kind: EmojiVectorKind,
        axis: EmojiVectorAxis,
        space: str,
        vector: tuple[float, ...],
        model: str = "",
        *,
        expected_text: str | None = None,
    ) -> bool:
        """写入已登记表情的向量；标签写入前再次验证文本版本。"""
        if kind == "tag" and axis not in {"emotion", "content"}:
            raise ValueError("标签向量必须指定 emotion 或 content 维度。")
        if kind == "image" and axis != "":
            raise ValueError("图片向量不使用标签维度。")
        if not vector or not all(math.isfinite(value) for value in vector):
            raise ValueError("向量必须为有限非空数字。")
        with write_transaction(
            self._database_file, operation="memory.emoji.write_vector"
        ) as connection:
            record = connection.execute(
                f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                    WHERE digest = ? AND {_SENDABLE}""",
                (digest,),
            ).fetchone()
            if record is None:
                return False
            emoji = self._record(record)
            if kind == "tag" and expected_text != emoji.vector_text(axis):
                return False
            connection.execute(
                """INSERT INTO emoji_vectors VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest, kind, axis, space) DO UPDATE SET
                       vector = excluded.vector, model = excluded.model,
                       updated_at = excluded.updated_at""",
                (
                    digest,
                    kind,
                    axis,
                    space,
                    json.dumps(vector),
                    model,
                    self._clock.now().timestamp(),
                ),
            )
        return True

    def clear_space(self, space: str) -> int:
        """清除已失效的标签或图片向量空间。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.clear_space"
        ) as connection:
            return connection.execute(
                "DELETE FROM emoji_vectors WHERE space = ?", (space,)
            ).rowcount

    def prune_vector_spaces(self, kind: EmojiVectorKind, spaces: tuple[str, ...]) -> int:
        """删除指定类别中不再可用的向量空间。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.prune_spaces"
        ) as connection:
            if spaces:
                placeholders = ",".join("?" for _ in spaces)
                return connection.execute(
                    f"DELETE FROM emoji_vectors WHERE kind = ? AND space NOT IN ({placeholders})",
                    (kind, *spaces),
                ).rowcount
            return connection.execute("DELETE FROM emoji_vectors WHERE kind = ?", (kind,)).rowcount

    def vector_coverage(
        self, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> tuple[int, int]:
        """返回已建数和有本地原件的当前可发送候选数。"""
        candidates = self.candidates()
        eligible = {
            item.digest
            for item in candidates
            if kind == "image" or item.vector_text(axis) is not None
        }
        vectors = self.read_vectors(kind, axis, space)
        return len(eligible & vectors.keys()), len(eligible)

    def batch_register_approved(self, limit: int = 100) -> dict[str, int]:
        """登记有限批次已批准、待登记表情；容量满时保留其待登记状态。"""
        if limit < 1:
            raise ValueError("批次上限必须为正数。")
        registered = capacity_blocked = media_unavailable = 0
        with write_transaction(
            self._database_file, operation="memory.emoji.register_batch"
        ) as connection:
            available = max(0, self.registration_limit - _active_count(connection))
            rows = connection.execute(
                f"""SELECT digest FROM emoji_assets
                    WHERE NOT is_registered AND NOT is_banned AND description <> ''
                      AND {_REVIEW} = 'approved'
                      AND NOT EXISTS (SELECT 1 FROM emoji_removed
                          WHERE entry_key = 'asset:' || digest)
                    ORDER BY digest LIMIT ?""",
                (limit,),
            ).fetchall()
            for row in rows:
                data = self.read_media(row["digest"])
                if data is None:
                    media_unavailable += 1
                    continue
                try:
                    _validate_image(data)
                except ValueError:
                    media_unavailable += 1
                    continue
                if available:
                    connection.execute(
                        "UPDATE emoji_assets SET is_registered = 1 WHERE digest = ?",
                        (row["digest"],),
                    )
                    registered += 1
                    available -= 1
                else:
                    capacity_blocked += 1
        return {
            "registered": registered,
            "capacity_blocked": capacity_blocked,
            "media_unavailable": media_unavailable,
        }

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
