"""Inbox picture vectors and authorized caption lookup.

Match labels and deduplication adapt MaiBot 1.4.8 (GPL-3.0),
src/maisaka/memory/image_injector.py, ImageMemoryInjector.build_injection_message.
See THIRD_PARTY.md.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from math import hypot, isfinite, sumprod
from pathlib import Path
from sqlite3 import Connection, Row
from sqlite3 import Error as SQLiteError
from typing import Any

from PIL import Image

from aureus.common import Clock, SystemClock
from aureus.common.image_signatures import image_mime
from aureus.common.image_vector_schema import open_image_vectors
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import open_connection, read_only_connection, write_transaction
from aureus.heartbeat.emoji_match import primary_image_space
from aureus.heartbeat.image_vector_space import InboxVectorSpace, VectorInput
from aureus.heartbeat.inbox_captions import (
    CaptionMatch,
    CaptionRequest,
    exact_captions,
    similar_caption,
    source_current,
    target_current,
)
from aureus.heartbeat.inbox_media import AttachmentReader
from aureus.heartbeat.inbox_queries import (
    _MESSAGE_COLUMNS,
    _find_visible_message,
    _message,
    read_attachment_note,
)
from aureus.heartbeat.inbox_store import (
    USER_VISIBLE_INBOX_MESSAGE,
    ConversationKey,
    InboxStore,
)
from aureus.heartbeat.perception import MediaReference, Perception, same_image_source
from aureus.heartbeat.vision_image import (
    DEFAULT_IMAGE_SIDE,
    DEFAULT_IMAGE_THRESHOLD_MB,
    prepare_vision_image,
)
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.organs.embedding_organ import ImageEmbeddingRoute
from aureus.safety import CallRejectedError
from aureus.timeline import VisibilityScope

logger = logging.getLogger(__name__)

# 退避曲线：读不到的旧附件不必每拍重试；首次 30 分钟，逐次翻倍，封顶 24 小时（D151）。
_RETRY_BASE_SECONDS = 30 * 60
_RETRY_MAX_SECONDS = 24 * 60 * 60
# 每批扫描比写入条数更多的候选，坏附件才不会挡住后面的可读图片（D151）。
_SCAN_MULTIPLIER = 4
_SCAN_MIN_CANDIDATES = 64
_SCAN_MAX_CANDIDATES = 256

_SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS inbox_image_vectors (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES inbox_messages(id),
    attachment TEXT NOT NULL,
    space TEXT NOT NULL,
    vector TEXT NOT NULL,
    UNIQUE (message_id, attachment)
)
""",
    """
CREATE TABLE IF NOT EXISTS inbox_image_retries (
    message_id INTEGER NOT NULL REFERENCES inbox_messages(id),
    attachment TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    retry_after TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (message_id, attachment)
)
""",
)
_ALLOWED_CONVERSATION = """
    JOIN inbox_conversations c ON c.id = m.conversation_id AND picture_allowed(
        c.platform, c.account_id, c.kind, c.recipient_id, nullif(c.temporary_group_id,''))
"""
_VECTOR_POSITION = """
    SELECT min(candidate.key) FROM json_each(m.attachments) candidate
    WHERE candidate.value->>'$[0]' = 'image' AND candidate.value->>'$[1]' = v.attachment
"""
_SOURCE = f"""
    FROM inbox_image_vectors v
    JOIN inbox_messages m ON m.id = v.message_id AND {USER_VISIBLE_INBOX_MESSAGE}
        AND m.direction != 'recalled' AND picture_space_current(v.space)
    {_ALLOWED_CONVERSATION}
    JOIN json_each(m.attachments) attachment ON attachment.key = ({_VECTOR_POSITION})
    LEFT JOIN inbox_media_links link ON link.message_id=m.id AND link.position=attachment.key
        AND link.file_id=v.attachment
    LEFT JOIN inbox_media_assets asset ON asset.digest=link.digest AND asset.available
"""
_MEDIA_FIELDS = """asset.digest, attachment.key AS position, c.platform, c.account_id,
    c.kind AS conversation_kind, c.recipient_id,
    nullif(c.temporary_group_id,'') AS temporary_group_id"""
_CAPTION = """CASE WHEN NOT coalesce(attachment.value->>'$[2]', 0)
    THEN picture_caption(m.image_notes, attachment.key) END"""
_ORIGIN = """CASE WHEN NOT coalesce(attachment.value->>'$[2]', 0)
    THEN picture_caption_origin(m.image_notes, attachment.key) END"""
_PUBLIC_FIELDS = f"""v.id, v.attachment, m.id AS message_id, m.timestamp, c.name AS conversation,
    {_CAPTION} AS text, {_MEDIA_FIELDS}, {_ORIGIN} AS origin"""
_CONVERSATION_KEY = (
    "c.platform = ? AND c.account_id = ? AND c.kind = ? AND c.recipient_id = ? "
    "AND c.temporary_group_id = ?"
)
_COVERAGE = f"""
WITH candidates AS (
    SELECT DISTINCT m.id AS message_id, m.conversation_id, attachment.value ->> '$[1]' AS file_id
    FROM inbox_messages m JOIN json_each(m.attachments) attachment
    WHERE m.direction = 'incoming' AND {USER_VISIBLE_INBOX_MESSAGE}
    AND attachment.type = 'array' AND attachment.value ->> '$[0]' = 'image'
    AND coalesce(attachment.value ->> '$[4]', '') = ''
    AND json_type(attachment.value, '$[1]') = 'text' AND attachment.value ->> '$[1]' <> ''
)
SELECT c.platform, c.account_id, c.kind, c.recipient_id, c.temporary_group_id, v.space, COUNT(*)
FROM candidates p JOIN inbox_conversations c ON c.id = p.conversation_id
LEFT JOIN inbox_image_vectors v ON v.message_id = p.message_id AND v.attachment = p.file_id
GROUP BY c.id, v.space
"""
# D401. A saved image and a vector are independent. Keep a position for each saved
# attachment, and resolve older vector-only references against the current original.
PICTURE_REFERENCES = f"""
    SELECT 'inbox', v.id, unixepoch(m.timestamp, 'subsec'), coalesce({_CAPTION}, c.name),
           NULL, NULL, coalesce(link.file_id, v.attachment), m.id, c.name, m.timestamp,
           {_MEDIA_FIELDS}, picture_index_status(v.space, retry.retry_after), {_ORIGIN}
    FROM inbox_media_links link FULL OUTER JOIN inbox_image_vectors v
        ON v.message_id = link.message_id AND v.attachment = link.file_id
    JOIN inbox_messages m ON m.id = coalesce(link.message_id, v.message_id)
        AND {USER_VISIBLE_INBOX_MESSAGE} AND m.direction = 'incoming'
    {_ALLOWED_CONVERSATION}
    JOIN json_each(m.attachments) attachment
        ON attachment.key = coalesce(link.position, ({_VECTOR_POSITION}))
        AND attachment.value->>'$[0]' = 'image'
        AND attachment.value->>'$[1]' = coalesce(link.file_id, v.attachment)
    LEFT JOIN inbox_media_assets asset ON asset.digest = link.digest AND asset.available
    LEFT JOIN inbox_image_retries retry ON retry.message_id = m.id
        AND retry.attachment = coalesce(link.file_id, v.attachment)
"""


_ORIGINS = {"vlm": "legacy", "vlm_direct": "direct", "vlm_exact": "exact"}


def _picture_caption_origin(raw: str, position: int) -> str | None:
    note = read_attachment_note(raw, position)
    return _ORIGINS.get(note.source) if note and note.value.strip() else None


def _picture_caption(raw: str, position: int) -> str | None:
    note = read_attachment_note(raw, position)
    return note.value if note and note.source in _ORIGINS and note.value.strip() else None


class InboxImageIndex:
    """在网页资源页中按已阅读的图片查询相似附件。"""

    def __init__(
        self,
        path: Path,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        enabled: Callable[[], bool],
        *,
        clock: Clock | None = None,
        files: InboxMediaFiles | None = None,
        allows: Callable[[ConversationKey], bool] | None = None,
        spaces: Callable[[], tuple[tuple[int, str], ...]] | None = None,
        routes: Callable[[], tuple[ImageEmbeddingRoute, ...]] | None = None,
        image_max_side: int = DEFAULT_IMAGE_SIDE,
        image_compression_threshold_mb: float = DEFAULT_IMAGE_THRESHOLD_MB,
    ) -> None:
        self._path, self._call, self._enabled = path, call, enabled
        self._clock = clock or SystemClock()
        self._files = files
        self._allows = allows
        self._spaces = spaces
        self.vector_space = InboxVectorSpace(
            lambda: routes() if routes and self.enabled else (),
            image_max_side,
            image_compression_threshold_mb,
        )
        self.ready_digest = self.vector_space.ready_digest
        self.visual_candidates = self.vector_space.visual_candidates
        self.visual_current = self.vector_space.visual_current
        self._image_max_side = image_max_side
        self._image_compression_threshold_mb = image_compression_threshold_mb
        # 后台回填持有这一批的写权；此时按需索引跳过，等下一轮回填统一处理。
        self._backfilling = False
        with write_transaction(path, operation="inbox_images.open") as connection:
            for statement in _SCHEMA:
                connection.execute(statement)
            open_image_vectors(connection)

    @property
    def enabled(self) -> bool:
        """图片嵌入模型当前是否可用。"""
        return self._enabled() and (self._spaces is None or bool(self._spaces()))

    def _active_spaces(self) -> frozenset[str] | None:
        """A vector on any configured route is current. Route numbers may change."""
        return frozenset(space for _, space in self._spaces()) if self._spaces else None

    def prepare_picture_queries(self, connection: Connection) -> None:
        """Apply the current inbox route to both counts and rows in the read snapshot."""
        enabled = self.enabled
        spaces = self._active_spaces()
        now = self._clock.now().isoformat(timespec="microseconds")

        def allowed(
            platform: str, account: str, kind: str, recipient: str, group: str | None
        ) -> bool:
            return self._allows is None or self._allows(
                ConversationKey(platform, account, kind, recipient, group)
            )

        def current(space: str) -> bool:
            return spaces is None or space in spaces

        def status(space: str | None, retry_after: str | None) -> str:
            if space is not None and current(space):
                return "ready"
            if not enabled:
                return "disabled"
            if retry_after and retry_after > now:
                return "retry"
            return "stale" if space is not None else "missing"

        connection.create_function("picture_allowed", 5, allowed)
        connection.create_function("picture_space_current", 1, current, deterministic=True)
        connection.create_function("picture_caption", 2, _picture_caption, deterministic=True)
        connection.create_function(
            "picture_caption_origin", 2, _picture_caption_origin, deterministic=True
        )
        connection.create_function("picture_index_status", 2, status, deterministic=True)

    async def index(self, perception: Perception, attachment: MediaReference, image: bytes) -> None:
        """收到有效图片时保存向量；被网关拒绝或模型失败时保留原消息。"""
        if (
            self._backfilling
            or not self.enabled
            or perception.route is None
            or attachment.kind != "image"
        ):
            return
        try:
            # Backfill already selects missing vectors. On-demand reads can hit indexed history.
            if (
                not attachment.is_emoji
                and await asyncio.to_thread(self._unindexed_source, perception, attachment.file_id)
                is None
            ):
                return
            await self._index(perception, attachment, image)
        except (CallRejectedError, OrganCallError):
            return
        except SQLiteError:
            logger.exception("图片向量索引写入失败")

    async def backfill_batch(
        self,
        store: InboxStore,
        read: AttachmentReader,
        allows: Callable[[ConversationKey], bool],
        limit: int,
    ) -> tuple[bool, bool]:
        """按会话权限回填一批已收到但未建索引的图片（D125）。

        每批可以扫描比写入条数更多的候选，跳过读不到的附件继续往后找（D151）。

        Returns:
            （是否还有未建索引的图片，本批是否写入过向量）；本批没有写入任何向量时
            两者都为假，构建器结束本轮，不再连续空转。
        """
        if not self.enabled:
            return False, False
        if self._backfilling:
            return False, False
        self._backfilling = True
        try:
            now = self._clock.now()
            conversations = await asyncio.to_thread(store.visible_conversation_keys)
            remaining = limit
            scanned = min(max(limit * _SCAN_MULTIPLIER, _SCAN_MIN_CANDIDATES), _SCAN_MAX_CANDIDATES)
            written = 0
            skipped = 0
            for conversation in conversations:
                if remaining <= 0 or scanned <= 0:
                    break
                if not allows(conversation) or (self._allows and not self._allows(conversation)):
                    continue
                rows = await asyncio.to_thread(self._unindexed_images, conversation, scanned, now)
                scanned -= len(rows)
                for message_id, position, file_id in rows:
                    if remaining <= 0:
                        break
                    loaded = await asyncio.to_thread(
                        store.get_visible_image, conversation, message_id, position
                    )
                    if loaded is None or loaded[1].file_id != file_id or not allows(conversation):
                        continue
                    perception, attachment, _note = loaded
                    media = await read(perception, attachment)
                    if not self.enabled or not allows(conversation):
                        break
                    if media is None:
                        await asyncio.to_thread(
                            self._mark_retry, message_id, file_id, "读取附件失败", now, perception
                        )
                        skipped += 1
                        continue
                    data, _mime = media
                    try:
                        saved = await self._index(perception, attachment, data, allows)
                    except OrganCallError as error:
                        if not error.skipped_by_circuit:
                            raise
                        # 模型正在熔断冷却：本批立即停下，下一拍再试（D150、D151）。
                        return False, written > 0
                    if saved:
                        written += 1
                        remaining -= 1
                    elif saved is False:
                        await asyncio.to_thread(
                            self._mark_retry, message_id, file_id, "未保存向量", now, perception
                        )
                        skipped += 1
            if skipped:
                logger.debug("图片索引本轮跳过 %s 条暂不可用的附件", skipped)
            return written > 0, written > 0
        finally:
            self._backfilling = False

    def _unindexed_images(
        self, conversation: ConversationKey, limit: int, now: datetime
    ) -> list[tuple[int, int, str]]:
        """该会话中仍随可见入站消息保存、尚未建索引、也不在退避期内的图片。

        Returns:
            （消息序号，附件位置，附件地址）的列表。
        """
        stamp = now.isoformat(timespec="microseconds")
        with read_only_connection(self._path) as connection:
            self.prepare_picture_queries(connection)
            rows = connection.execute(
                f"""SELECT m.id, min(attachment.key), attachment.value ->> '$[1]'
                    FROM inbox_messages m JOIN json_each(m.attachments) attachment
                    WHERE m.direction = 'incoming' AND {USER_VISIBLE_INBOX_MESSAGE}
                    AND attachment.type = 'array' AND attachment.value ->> '$[0]' = 'image'
                    AND coalesce(attachment.value ->> '$[4]', '') = ''
                    AND json_type(attachment.value, '$[1]') = 'text'
                    AND attachment.value ->> '$[1]' <> ''
                    AND m.conversation_id IN (
                        SELECT c.id FROM inbox_conversations c WHERE {_CONVERSATION_KEY}
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM inbox_image_vectors v
                        WHERE v.message_id = m.id
                        AND v.attachment = attachment.value ->> '$[1]'
                        AND picture_space_current(v.space)
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM inbox_image_retries r
                        WHERE r.message_id = m.id
                        AND r.attachment = attachment.value ->> '$[1]'
                        AND r.retry_after > ?
                    )
                    GROUP BY m.id, attachment.value ->> '$[1]'
                    ORDER BY m.id, min(attachment.key) LIMIT ?""",
                (*conversation.parameters(), stamp, limit),
            ).fetchall()
        return [(int(row[0]), int(row[1]), str(row[2])) for row in rows]

    def _embedding_input(self, image: bytes, mime: str | None) -> bytes | None:
        """Keep D143 first-frame handling for animations at the embedding organ."""
        try:
            if mime is None:
                raise ValueError("无法识别图片格式。")
            if mime == "image/gif":
                return image
            if mime == "image/webp":
                with Image.open(BytesIO(image), formats=("WEBP",)) as webp:
                    if getattr(webp, "is_animated", False):
                        return image
            return prepare_vision_image(
                image, mime, self._image_max_side, threshold_mb=self._image_compression_threshold_mb
            )[0]
        except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
            logger.debug("图片损坏或超过尺寸限制，跳过向量请求", exc_info=True)
            return None

    async def _index(
        self,
        perception: Perception,
        attachment: MediaReference,
        image: bytes,
        allows: Callable[[ConversationKey], bool] | None = None,
    ) -> bool | None:
        """Return None for changed sources or routes, False for invalid images or vectors."""
        if attachment not in perception.attachments:
            return None
        original = (await asyncio.to_thread(sha256, image)).hexdigest()
        if not attachment.is_emoji:
            prepared = await asyncio.to_thread(self._embedding_input, image, image_mime(image))
            if prepared is None:
                return False
            image = prepared
        message_id = await asyncio.to_thread(self._unindexed_source, perception, attachment.file_id)
        if message_id is None or not self.enabled:
            return None
        key = ConversationKey.from_perception(perception)
        if allows and not allows(key):
            return None
        before = self._active_spaces()
        response = await self._call(OrganRequest("image_embedding", "", embedding_inputs=(image,)))
        if not self.enabled or (allows and not allows(key)):
            return None
        current = self._active_spaces()
        if len(response.embeddings) != 1 or not isinstance(
            space := response.metadata.get("embedding_space"), str
        ):
            return False
        if current is not None and space not in current:
            return None if current != before else False
        vector = response.embeddings[0]
        norm = hypot(*vector)
        if not norm or not isfinite(norm):
            return False
        proof = self.vector_space.proof(response.metadata, space, attachment, original)
        saved = await asyncio.to_thread(
            self._save,
            message_id,
            attachment.file_id,
            space,
            tuple(x / norm for x in vector),
            perception,
            proof,
        )
        return True if saved else None

    def _unindexed_source(
        self, perception: Perception, attachment: str, connection: Connection | None = None
    ) -> int | None:
        if connection is None:
            with read_only_connection(self._path) as database:
                self.prepare_picture_queries(database)
                return self._unindexed_source(perception, attachment, database)
        route = perception.route
        assert route is not None
        key = ConversationKey.from_perception(perception)
        row = connection.execute(
            f"""SELECT {_MESSAGE_COLUMNS} FROM inbox_messages m {_ALLOWED_CONVERSATION}
                WHERE {_CONVERSATION_KEY} AND m.message_id = ? AND m.direction = 'incoming'
                AND {USER_VISIBLE_INBOX_MESSAGE}
                AND NOT EXISTS (SELECT 1 FROM inbox_image_vectors v
                    WHERE v.message_id = m.id AND v.attachment = ?
                    AND picture_space_current(v.space))""",
            (*key.parameters(), route.message_id, attachment),
        ).fetchone()
        if row is None:
            return None
        current = _message(row).perception
        return (
            int(row["id"]) if same_image_source(current, perception, allow_renames=True) else None
        )

    def _mark_retry(
        self,
        message_id: int,
        attachment: str,
        reason: str,
        now: datetime,
        source: Perception | None = None,
    ) -> None:
        """记录一次读不到或没保存，并按次数延长退避（D151）。"""
        with write_transaction(self._path, operation="inbox_images.retry") as connection:
            if source is not None:
                self.prepare_picture_queries(connection)
                if (
                    not self.enabled
                    or self._unindexed_source(source, attachment, connection) != message_id
                ):
                    return
            row = connection.execute(
                "SELECT attempts FROM inbox_image_retries WHERE message_id=? AND attachment=?",
                (message_id, attachment),
            ).fetchone()
            attempts = (int(row["attempts"]) if row is not None else 0) + 1
            delay = min(_RETRY_BASE_SECONDS * 2 ** (attempts - 1), _RETRY_MAX_SECONDS)
            retry_after = (now + timedelta(seconds=delay)).isoformat(timespec="microseconds")
            connection.execute(
                "INSERT INTO inbox_image_retries(message_id, attachment, attempts,"
                " retry_after, reason) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(message_id, attachment) DO UPDATE SET"
                " attempts=excluded.attempts, retry_after=excluded.retry_after,"
                " reason=excluded.reason",
                (message_id, attachment, attempts, retry_after, reason),
            )

    def _save(
        self,
        message_id: int,
        attachment: str,
        space: str,
        vector: tuple[float, ...],
        source: Perception | None = None,
        proof: VectorInput | None = None,
    ) -> bool:
        with write_transaction(self._path, operation="inbox_images.save") as connection:
            self.prepare_picture_queries(connection)
            if source is not None and (
                not self.enabled
                or self._unindexed_source(source, attachment, connection) != message_id
            ):
                return False
            # Replace only stale rows. Updating in place preserves public similarity IDs.
            encoded = json.dumps(vector)
            result = connection.execute(
                """INSERT INTO inbox_image_vectors(message_id, attachment, space, vector)
                   SELECT id, ?, ?, ? FROM inbox_messages WHERE id=? AND picture_space_current(?)
                   ON CONFLICT(message_id, attachment) DO UPDATE
                   SET space=excluded.space, vector=excluded.vector
                   WHERE NOT picture_space_current(inbox_image_vectors.space)
                   RETURNING id""",
                (attachment, space, encoded, message_id, space),
            ).fetchone()
            if not result:
                return False
            self.vector_space.save(
                connection,
                result[0],
                message_id,
                attachment,
                space,
                encoded,
                len(vector),
                source,
                proof,
            )
            # 写成功说明附件又读得到了，退避记录随之失效（D151）。
            connection.execute(
                "DELETE FROM inbox_image_retries WHERE message_id=? AND attachment=?",
                (message_id, attachment),
            )
            return True

    @staticmethod
    def retention_vectors(connection: Connection, ids: str, *, remove: bool = False) -> int:
        """统计或清理这些原件专有的向量；不触碰全局表情目录和其他原件。"""
        if (
            connection.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='inbox_image_vectors'"
            ).fetchone()
            is None
        ):
            return 0
        scope = "FROM inbox_image_vectors WHERE message_id IN (SELECT value FROM json_each(?))"
        if not remove:
            return int(connection.execute("SELECT COUNT(*) " + scope, (ids,)).fetchone()[0])
        # Ordinary Inbox connections do not enable SQLite foreign-key enforcement.
        if connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='inbox_image_vector_meta'"
        ).fetchone():
            connection.execute(
                "DELETE FROM inbox_image_vector_meta WHERE vector_id IN (SELECT id " + scope + ")",
                (ids,),
            )
        removed = connection.execute("DELETE " + scope, (ids,)).rowcount
        if (
            connection.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='inbox_image_retries'"
            ).fetchone()
            is not None
        ):
            # 原文删掉后，它的退避记录也没有意义了；预览计数仍然只算向量（D151）。
            connection.execute(
                "DELETE FROM inbox_image_retries"
                " WHERE message_id IN (SELECT value FROM json_each(?))",
                (ids,),
            )
        return removed

    def browse(self, before: int | None, limit: int) -> list[dict[str, Any]]:
        """按收录顺序显示来源会话、消息时间和附件引用。"""
        rows, _total = self.browse_page(before, limit)
        return rows

    def coverage_by_conversation(self) -> list[tuple[ConversationKey, str | None, int]]:
        """只读统计仍随可见入站消息保存的图片；调用方必须再检查会话路由。"""
        with read_only_connection(self._path) as connection:
            rows = connection.execute(_COVERAGE)
            return [
                (
                    ConversationKey(platform, account, kind, recipient, temporary or None),
                    space,
                    total,
                )
                for platform, account, kind, recipient, temporary, space, total in rows
            ]

    def browse_page(self, before: int | None, limit: int) -> tuple[list[dict[str, Any]], int]:
        """返回收件箱图片当前页和不受翻页游标影响的总条数。"""
        with closing(open_connection(self._path)) as connection:
            self.prepare_picture_queries(connection)
            connection.execute("BEGIN")
            total = connection.execute("SELECT count(*) " + _SOURCE).fetchone()[0]
            rows = connection.execute(
                "SELECT "
                + _PUBLIC_FIELDS
                + _SOURCE
                + " WHERE (? IS NULL OR v.id < ?) ORDER BY v.id DESC LIMIT ?",
                (before, before, limit),
            )
            return [dict(row) for row in rows], total

    def similar(self, source_id: int, limit: int) -> list[dict[str, Any]] | None:
        """按余弦相似度保存前几位，只比较来自同一模型空间的向量。"""
        from heapq import nlargest

        with closing(open_connection(self._path)) as connection:
            self.prepare_picture_queries(connection)
            connection.execute("BEGIN")
            source = connection.execute(
                "SELECT v.vector, v.space " + _SOURCE + " WHERE v.id = ?", (source_id,)
            ).fetchone()
            if source is None:
                return None
            query = json.loads(source["vector"])
            rows = connection.execute(
                "SELECT "
                + _PUBLIC_FIELDS
                + ", v.vector "
                + _SOURCE
                + " WHERE v.space = ? AND v.id <> ?",
                (source["space"], source_id),
            )

            def scored(row: Row) -> tuple[float, dict[str, Any]] | None:
                vector = json.loads(row["vector"])
                if len(vector) != len(query):
                    return None
                score = sumprod(query, vector)
                if not isfinite(score):
                    return None
                details = dict(row)
                del details["vector"]
                return score, details

            matches = (match for row in rows if (match := scored(row)) is not None)
            return [
                dict(details, score=score)
                for score, details in nlargest(
                    limit, matches, key=lambda item: (item[0], item[1]["id"])
                )
            ]

    def caption_source_edges(self, *, allow_similar: bool = True) -> frozenset[int]:
        """Read index endpoints once per batch, without scanning attachments (D428)."""
        # Separate MIN and MAX allow SQLite to seek the endpoints of each message_id index.
        queries = []
        with read_only_connection(self._path) as connection:
            if self._files and self._has_media_links(connection):
                queries.append(
                    "SELECT min(message_id) FROM inbox_media_links "
                    "UNION ALL SELECT max(message_id) FROM inbox_media_links"
                )
            if (
                allow_similar
                and self.enabled
                and self._spaces is not None
                and primary_image_space(self._spaces())
            ):
                queries.append(
                    "SELECT min(message_id) FROM inbox_image_vectors "
                    "UNION ALL SELECT max(message_id) FROM inbox_image_vectors"
                )
            return frozenset(
                row[0]
                for query in queries
                for row in connection.execute(query)
                if row[0] is not None
            )

    @staticmethod
    def _has_media_links(connection: Connection) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='inbox_media_links'"
            ).fetchone()
            is not None
        )

    async def recall_exact_caption(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        digest: str,
        *,
        exclude_message_id: int | None = None,
    ) -> CaptionMatch | None:
        """Reuse an authorized original by digest without requesting an image embedding."""
        request = (conversation, visibility, digest)
        matches = await asyncio.to_thread(
            self.exact_captions_for, [request], exclude_message_id=exclude_message_id
        )
        return matches.get(request)

    async def recall_similar_caption(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        data: bytes,
        mime: str,
        preference: ModelPreference = ModelPreference.PREFERRED,
        *,
        exclude_message_id: int | None = None,
        min_score: float = 0.90,
        allow_similar: bool = True,
    ) -> CaptionMatch | None:
        """Recall a saved VLM caption for an ordinary image by exact digest or vector similarity.

        Only considers incoming, non-recalled, permitted, non-emoji attachments whose visibility
        is safe for the target conversation (same conversation, group, or user_only when target is
        user_only).
        """
        digest = (await asyncio.to_thread(sha256, data)).hexdigest()
        exact = await self.recall_exact_caption(
            conversation, visibility, digest, exclude_message_id=exclude_message_id
        )
        if exact is not None:
            return exact
        if not allow_similar or not self.enabled or self._spaces is None or not isfinite(min_score):
            return None
        space = primary_image_space(self._spaces())
        if space is None:
            return None
        data_for_model = await asyncio.to_thread(self._embedding_input, data, mime)
        if data_for_model is None:
            return None
        if exclude_message_id is not None and not await asyncio.to_thread(
            self._query_visible, conversation, exclude_message_id
        ):
            return None
        if (
            not self.enabled
            or primary_image_space(self._spaces()) != space
            or (self._allows and not self._allows(conversation))
        ):
            return None
        try:
            response = await self._call(
                OrganRequest(
                    "image_embedding",
                    "",
                    purpose=CallPurpose.OPTIONAL,
                    model_preference=preference,
                    embedding_inputs=(data_for_model,),
                    embedding_space=space,
                )
            )
        except (CallRejectedError, OrganCallError, OSError, ValueError):
            logger.debug("历史图片相似向量检索不可用")
            return None
        if (
            not self.enabled
            or primary_image_space(self._spaces()) != space
            or response.metadata.get("embedding_space") != space
            or len(response.embeddings) != 1
            or (self._allows and not self._allows(conversation))
        ):
            return None
        raw = response.embeddings[0]
        norm = hypot(*raw)
        if not norm or not isfinite(norm):
            return None
        query = tuple(x / norm for x in raw)
        return await asyncio.to_thread(
            self._similar_caption_by_vector,
            conversation,
            visibility,
            space,
            query,
            exclude_message_id,
            min_score,
        )

    def _query_visible(self, conversation: ConversationKey, message_id: int) -> bool:
        """Recheck the incoming query after resizing and before disclosing its pixels."""
        with read_only_connection(self._path) as connection:
            return _find_visible_message(connection, conversation, message_id) is not None

    def exact_captions_for(
        self,
        rows: Sequence[CaptionRequest],
        *,
        exclude_message_id: int | None = None,
    ) -> dict[CaptionRequest, CaptionMatch]:
        """Resolve a page of approved assets or one worker query without model calls."""
        if not rows or self._files is None:
            return {}
        with read_only_connection(self._path) as database:
            if not self._has_media_links(database):
                return {}
            self.prepare_picture_queries(database)
            return exact_captions(database, rows, exclude_message_id, self._files, self._allows)

    def _similar_caption_by_vector(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        space: str,
        query: tuple[float, ...],
        exclude_message_id: int | None,
        min_score: float,
    ) -> CaptionMatch | None:
        with read_only_connection(self._path) as database, database:
            self.prepare_picture_queries(database)
            database.execute("BEGIN")
            return similar_caption(
                database,
                conversation,
                visibility,
                space,
                query,
                exclude_message_id,
                min_score,
                self._allows,
            )

    def caption_current(
        self,
        match: CaptionMatch,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        *,
        exclude_message_id: int | None = None,
        target: Perception | None = None,
        target_position: int | None = None,
        digest: str | None = None,
    ) -> bool:
        """Revalidate a rendered suggestion, including its source space and both originals."""
        if match.kind == "similar":
            if (
                not self.enabled
                or self._spaces is None
                or primary_image_space(self._spaces()) != match.witness.space
            ):
                return False
        elif (
            digest is not None and digest != match.witness.digest
        ) or not match.witness.verified_original():
            return False
        with read_only_connection(self._path) as database, database:
            database.execute("BEGIN")
            if not source_current(
                database, match, conversation, visibility, exclude_message_id, self._allows
            ):
                return False
            if exclude_message_id is None:
                return target is None
            if target is None:
                row = _find_visible_message(database, conversation, exclude_message_id)
                return (
                    row is not None
                    and row["direction"] == "incoming"
                    and row["visibility"] == visibility
                )
            return (
                target.visibility is visibility
                and ConversationKey.from_perception(target) == conversation
                and target_position is not None
                and target_current(
                    database,
                    exclude_message_id,
                    target,
                    target_position,
                    None,
                    digest,
                    self._allows,
                )
            )
