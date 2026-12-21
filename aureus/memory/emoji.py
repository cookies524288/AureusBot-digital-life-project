"""表情收集、审核、登记与可发送候选策略。"""

import json
import re
from collections.abc import Callable, Iterable
from contextlib import closing, nullcontext
from dataclasses import replace
from hashlib import sha256
from sqlite3 import Connection, Row

from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import WritePriority
from aureus.memory.emoji_store import (
    _ACTIVE,
    _CATALOG,
    _INSERT_IMPLIED_REVIEWS,
    _REGISTRATION_DESCRIPTION_REQUIRED,
    _REVIEW,
    _SENDABLE,
    _VISIBLE,
    _active_count,
    _clean_description,
    _file_media_type,
    _invalidate_changed_tag_vectors,
    _version,
)
from aureus.memory.emoji_store import (
    MAX_EMOJI_BYTES as MAX_EMOJI_BYTES,
)
from aureus.memory.emoji_store import (
    MAX_EMOJI_DESCRIPTION as MAX_EMOJI_DESCRIPTION,
)
from aureus.memory.emoji_store import (
    MAX_EMOJI_RECOGNITION_TAGS as MAX_EMOJI_RECOGNITION_TAGS,
)
from aureus.memory.emoji_store import (
    MAX_EMOJI_TAG as MAX_EMOJI_TAG,
)
from aureus.memory.emoji_store import (
    MAX_EMOJI_TAGS as MAX_EMOJI_TAGS,
)
from aureus.memory.emoji_store import (
    _validate_image as _validate_image,
)
from aureus.memory.emoji_store import (
    emoji_media_type as emoji_media_type,
)
from aureus.memory.emoji_types import (
    EmojiFormat as EmojiFormat,
)
from aureus.memory.emoji_types import (
    EmojiIntegrityPreview as EmojiIntegrityPreview,
)
from aureus.memory.emoji_types import (
    EmojiMaterial as EmojiMaterial,
)
from aureus.memory.emoji_types import (
    EmojiRecord as EmojiRecord,
)
from aureus.memory.emoji_types import (
    EmojiReplacement as EmojiReplacement,
)
from aureus.memory.emoji_types import (
    EmojiReview as EmojiReview,
)
from aureus.memory.emoji_types import (
    EmojiReviewResult as EmojiReviewResult,
)
from aureus.memory.emoji_types import (
    EmojiSort as EmojiSort,
)
from aureus.memory.emoji_types import (
    EmojiStatus as EmojiStatus,
)
from aureus.memory.emoji_types import (
    EmojiTags as EmojiTags,
)
from aureus.memory.emoji_types import (
    EmojiVectorAxis as EmojiVectorAxis,
)
from aureus.memory.emoji_types import (
    EmojiVectorKind as EmojiVectorKind,
)
from aureus.memory.emoji_types import (
    EmojiVerdict as EmojiVerdict,
)
from aureus.memory.emoji_types import (
    ImportedEmoji as ImportedEmoji,
)
from aureus.memory.emoji_vector_store import EmojiVectorStore
from aureus.memory.history import MemorySource
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids


def _maibot_tag_list(connection: Connection, digest: str, description: str) -> bool:
    """Require the original MaiBot emoji row as well as a short, deduplicated label list."""
    labels = description.split(",")
    if not 2 <= len(labels) <= MAX_EMOJI_RECOGNITION_TAGS or len(set(labels)) != len(labels):
        return False
    # Two longer clauses are hard to distinguish from an authored sentence.
    width = 2 if len(labels) == 2 else 4
    if not all(
        len(label) <= width and re.fullmatch(r"[\u4e00-\u9fff]+", label) for label in labels
    ):
        return False
    return (
        connection.execute(
            """SELECT 1 FROM emoji_sources WHERE digest = ?
            AND source_key ->> '$[1]' = 'main' AND source_key ->> '$[2]' = 'images'
            AND lower(original ->> '$.image_type') = 'emoji'
            AND trim(original ->> '$.description') = ?
            AND lower(coalesce(original ->> '$.vlm_processed', 1)) IN ('1', 'true')
            LIMIT 1""",
            (digest, description),
        ).fetchone()
        is not None
    )


class EmojiStore(EmojiVectorStore):
    """按授权和登记额度管理表情生命周期。"""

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

    def register_recognition(
        self, digest: str, tags: EmojiTags | tuple[str, ...], *, description: str = ""
    ) -> bool:
        """Save the first scene and tags without granting permission to send (D471)."""
        grouped = tags if isinstance(tags, EmojiTags) else EmojiTags(content=tags)
        grouped = self._clean_grouped_tags(grouped)
        if not grouped.content and not grouped.emotion:
            raise ValueError("表情缺少分组识别标签。")
        if len(grouped.content) > MAX_EMOJI_RECOGNITION_TAGS:
            raise ValueError("表情内容标签数量不可用。")
        if len(grouped.emotion) > MAX_EMOJI_RECOGNITION_TAGS:
            raise ValueError("表情情绪标签数量不可用。")
        tags = (*grouped.emotion, *grouped.content)
        description = _clean_description(description) or "，".join(tags)
        with write_transaction(
            self._database_file, operation="memory.emoji.register_recognition"
        ) as connection:
            previous_row = connection.execute(
                f"SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets WHERE digest = ?",
                (digest,),
            ).fetchone()
            changed = connection.execute(
                f"""UPDATE emoji_assets SET description = ?, tags = ?,
                        emotion_tags = ?, content_tags = ?
                   WHERE digest = ? AND NOT is_registered AND NOT is_banned
                     AND {_REVIEW} <> 'rejected'
                     AND description = '' AND tags = '[]'
                     AND emotion_tags = '[]' AND content_tags = '[]' AND NOT EXISTS (
                         SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (
                    description,
                    json.dumps(tags, ensure_ascii=False),
                    json.dumps(grouped.emotion, ensure_ascii=False),
                    json.dumps(grouped.content, ensure_ascii=False),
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
            return bool(changed)

    def _scene_candidate(self, connection: Connection, digest: str) -> EmojiRecord | None:
        """Recognize only the catalog's old tag-only representations."""
        row = connection.execute(
            f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                WHERE digest = ? AND {_VISIBLE}""",
            (digest,),
        ).fetchone()
        if row is None:
            return None
        entry = self._record(row, has_file=False)
        description = entry.description.strip()
        grouped = (*entry.emotion_tags, *entry.content_tags)
        if not description:
            return entry if grouped or entry.tags else None
        if description == "，".join(grouped):
            return entry
        if entry.content_tags and entry.emotion_tags:
            content = "、".join(entry.content_tags)
            emotion = "、".join(entry.emotion_tags)
            if description == f"画面：{content}｜情绪：{emotion}｜适用场景：表达{emotion}时":
                return entry
        if _maibot_tag_list(connection, digest, description):
            return entry
        return None

    def needs_scene(self, digest: str) -> bool:
        """Check one exact incoming sticker without scanning or reading the media library."""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            return self._scene_candidate(connection, digest) is not None

    def fill_missing_scene(self, digest: str, description: str) -> bool:
        """Recheck catalog edits under the write lock before applying a late scene."""
        description = _clean_description(description)
        if not description:
            return False
        with write_transaction(
            self._database_file, operation="memory.emoji.fill_missing_scene"
        ) as connection:
            entry = self._scene_candidate(connection, digest)
            if entry is None:
                return False
            grouped = entry.grouped_tags
            tags = (*grouped.emotion, *grouped.content)
            updated = replace(entry, description=description)
            imported = None
            if not tags:
                # Old MaiBot imports stored emotion labels only in the description column.
                tags = tuple(entry.description.split(","))
                updated = replace(updated, tags=tags, emotion_tags=tags)
                imported = json.dumps(tags, ensure_ascii=False)
            if description in (entry.description, "，".join(tags), ",".join(tags)):
                return False
            connection.execute(
                """UPDATE emoji_assets SET description = ?, tags = coalesce(?, tags),
                    emotion_tags = coalesce(?, emotion_tags) WHERE digest = ?""",
                (description, imported, imported, digest),
            )
            _invalidate_changed_tag_vectors(connection, entry, updated)
            return True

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
        records = tuple(records)
        media_types = {
            digest: _file_media_type(self._attachment(digest))
            for digest in {record.digest for record in records if record.digest is not None}
        }
        source_count = asset_count = 0
        imported_digests: set[str] = set()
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
                    existing = connection.execute(
                        f"""SELECT is_registered, is_banned, {_REVIEW} AS review
                            FROM emoji_assets WHERE digest = ?""",
                        (row.digest,),
                    ).fetchone()
                    banned = row.is_banned
                    registered = row.is_registered and not banned
                    if existing is None:
                        asset_count += 1
                    elif existing["review"] == "rejected" or (
                        existing["is_banned"] and row.digest not in imported_digests
                    ):
                        # 已有拒绝优先，迁入记录不能重新占用该表情的登记名额。
                        banned = bool(existing["is_banned"])
                        registered = bool(existing["is_registered"]) and not banned
                    else:
                        banned = banned and bool(existing["is_banned"])
                        registered = registered or bool(existing["is_registered"])
                    description = row.description.strip()
                    connection.execute(
                        """INSERT INTO emoji_assets
                           (digest, description, tags, is_registered, is_banned,
                            collection_count, use_count, first_collected_at, last_used_at,
                            media_type)
                           VALUES (?, ?, '[]', ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(digest) DO UPDATE SET
                               description = CASE WHEN trim(description) = ''
                                    AND excluded.description <> '' THEN excluded.description
                                    ELSE description END,
                               is_registered = excluded.is_registered,
                               is_banned = excluded.is_banned,
                               collection_count = collection_count + excluded.collection_count,
                               use_count = max(use_count, excluded.use_count),
                               first_collected_at = coalesce(
                                   min(first_collected_at, excluded.first_collected_at),
                                   first_collected_at, excluded.first_collected_at),
                               last_used_at = coalesce(
                                   max(last_used_at, excluded.last_used_at),
                                   last_used_at, excluded.last_used_at),
                               media_type = coalesce(media_type, excluded.media_type)""",
                        (
                            row.digest,
                            description,
                            registered and not banned,
                            banned,
                            row.collection_count,
                            row.use_count,
                            row.collected_at,
                            row.last_used_at,
                            media_types[row.digest],
                        ),
                    )
                    # An existing ban is independent of review, including an unreviewed ban.
                    if existing is None or not existing["is_banned"]:
                        imported_digests.add(row.digest)
                source_count += connection.execute(
                    "INSERT INTO emoji_sources VALUES (?, ?, ?)", (source, row.digest, row.original)
                ).rowcount
                identify_workbench_ids(
                    connection,
                    "emoji",
                    (f"asset:{row.digest}" if row.digest is not None else f"source:{source}",),
                )
            # 同图的最后一个来源合并后，才按最终状态补审批。
            connection.executemany(
                _INSERT_IMPLIED_REVIEWS, ((digest,) for digest in imported_digests)
            )
        return source_count, asset_count

    def fill_imported_tags(self, records: Iterable[tuple[ImportedEmoji, EmojiTags]]) -> int:
        """Attach verified MaiBot labels once to the exact, unedited published original.

        The publisher verifies the archived bytes before this transaction. A catalog
        revision also protects labels that the maintainer explicitly cleared.
        """
        written = 0
        with write_transaction(
            self._database_file, operation="memory.emoji.fill_imported_tags"
        ) as connection:
            for item, tags in records:
                if (
                    item.digest is None
                    or item.is_banned
                    or (item.source.role, item.source.table) != ("main", "images")
                ):
                    continue
                grouped = self._clean_grouped_tags(tags)
                flat = (*grouped.emotion, *grouped.content)
                if not flat:
                    continue
                row = connection.execute(
                    f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                        WHERE digest = ? AND description = ? AND {_VISIBLE}
                        AND tags = '[]' AND emotion_tags = '[]' AND content_tags = '[]'
                        AND NOT EXISTS (SELECT 1 FROM emoji_registration_versions v
                            WHERE v.digest = emoji_assets.digest)
                        AND EXISTS (SELECT 1 FROM emoji_sources s
                            WHERE s.digest = emoji_assets.digest AND s.source_key = ?
                            AND s.original = ?
                            AND lower(s.original ->> '$.image_type') = 'emoji')""",
                    (item.digest, item.description.strip(), item.source.encode(), item.original),
                ).fetchone()
                if row is None:
                    continue
                before = self._record(row, has_file=False)
                updated = replace(
                    before, tags=flat, emotion_tags=grouped.emotion, content_tags=grouped.content
                )
                connection.execute(
                    """UPDATE emoji_assets SET tags = ?, emotion_tags = ?, content_tags = ?
                        WHERE digest = ?""",
                    (
                        json.dumps(flat, ensure_ascii=False),
                        json.dumps(grouped.emotion, ensure_ascii=False),
                        json.dumps(grouped.content, ensure_ascii=False),
                        item.digest,
                    ),
                )
                _invalidate_changed_tag_vectors(connection, before, updated)
                written += 1
        return written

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
        """修订当前目录字段。禁用取消登记，显式登记补齐缺失的审批。"""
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
            if row["is_banned"] and is_registered is True and is_banned is not True:
                raise ValueError("已封禁，请先单独解封，再登记。")
            registered = registered and not banned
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
            if registered and (is_registered is True or registering or restoring):
                if row["is_removed"] or row["review"] == "rejected":
                    raise ValueError("已移除或被拒绝的表情不能登记。")
                if (registering or restoring) and not self._has_slot(connection):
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
            if is_registered is True and registered:
                added_review = connection.execute(_INSERT_IMPLIED_REVIEWS, (digest,)).rowcount
                if added_review and not (registering or restoring):
                    _version(connection, digest)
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
