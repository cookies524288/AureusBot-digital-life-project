"""收件箱普通图片的内容寻址原件和消息引用（D363）。"""

import errno
from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection
from tempfile import NamedTemporaryFile

from aureus.common import Clock
from aureus.common.image_signatures import image_mime
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.inbox_media_schema import initialize_media_schema
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.inbox_notes import OBSERVED_CAPTIONS, read_attachment_note
from aureus.heartbeat.inbox_queries import _KEY, _MESSAGES, InboxMessage, _message
from aureus.heartbeat.perception import MediaReference, same_image_source


class OriginalImageChangedError(ValueError):
    """A platform cache identifier returned bytes different from its verified original."""


class InboxMediaArchive:
    """数据库事务串行化归档和回收，只有仍与消息匹配的附件能取回原图。"""

    def __init__(
        self,
        database: Path,
        directory: Path,
        clock: Clock,
        *,
        max_bytes: int,
        total_bytes: int,
        retention_days: int,
    ) -> None:
        self._database = database
        self._files = InboxMediaFiles(directory, max_bytes)
        self._clock = clock
        self._total_bytes = total_bytes
        self._retention = timedelta(days=retention_days)
        self._next_cleanup: datetime | None = None
        self.on_archive: Callable[[Connection, InboxMessage, list[int]], None] | None = None
        with write_transaction(database, operation="inbox.media_schema") as connection:
            initialize_media_schema(connection)

    @staticmethod
    def _positions(
        connection: Connection,
        row: InboxMessage,
        attachment: MediaReference,
        digest: str | None = None,
    ) -> list[int]:
        if attachment.kind != "image" or attachment.is_emoji:
            return []
        current = connection.execute(
            f"{_MESSAGES} WHERE {_KEY} AND m.id=? "
            "AND m.direction IN ('incoming','outgoing','archived')",
            (*row.conversation.parameters(), row.id),
        ).fetchone()
        if current is None or not same_image_source(_message(current).perception, row.perception):
            return []
        positions = [i for i, item in enumerate(row.perception.attachments) if item == attachment]
        if digest is not None:
            links = {
                position: (file_id, prior)
                for position, file_id, prior in connection.execute(
                    "SELECT position,file_id,digest FROM inbox_media_links WHERE message_id=?",
                    (row.id,),
                )
            }
            if any(i in links and links[i] != (attachment.file_id, digest) for i in positions):
                raise OriginalImageChangedError("会话图片与已确认的原件不一致")
            # A previously unarchived caption cannot prove a later download is identical.
            for i in positions:
                if (
                    i not in links
                    and (note := read_attachment_note(current["image_notes"], i))
                    and note.source in OBSERVED_CAPTIONS
                ):
                    raise ValueError("已有图片说明缺少原件摘要，不能补绑")
        return positions

    def read(self, row: InboxMessage, attachment: MediaReference) -> tuple[bytes, str] | None:
        """重验原件和消息归属，损坏或缺失时保留索引以供补下载。"""
        with write_transaction(self._database, operation="inbox.media_read") as connection:
            positions = self._positions(connection, row, attachment)
            if not positions:
                return None
            asset = connection.execute(
                "SELECT digest, mime, size FROM inbox_media_assets "
                "JOIN inbox_media_links USING(digest) "
                "WHERE message_id=? AND position=? AND file_id=?",
                (row.id, positions[0], attachment.file_id),
            ).fetchone()
            if asset is None:
                return None
            digest, mime, size = asset
            data = self._files.read(digest, mime, size)
            connection.execute(
                "UPDATE inbox_media_assets SET available=? WHERE digest=? AND available!=?",
                (data is not None, digest, data is not None),
            )
            return (data, mime) if data is not None else None

    def save(self, row: InboxMessage, attachment: MediaReference, data: bytes, mime: str) -> None:
        """保存已验证来源的普通图片，多条消息引用同一份字节。"""
        digest = sha256(data).hexdigest()
        with write_transaction(self._database, operation="inbox.media_save") as connection:
            positions = self._positions(connection, row, attachment, digest)
            if len(data) > self._files.max_bytes or image_mime(data) != mime:
                raise ValueError("会话图片超过单件上限或格式不符")
            if not positions:
                return
            now = self._clock.now()
            if self._next_cleanup is None or now >= self._next_cleanup:
                self._cleanup_expired_unlinked(connection, now)
            if self._files.read(digest, mime, len(data)) is None:
                if len(data) > self._total_bytes:
                    raise OSError(errno.ENOSPC, "会话图片归档总量已达上限")
                used = connection.execute(
                    "SELECT COALESCE(SUM(size),0) FROM inbox_media_assets "
                    "WHERE available=1 AND digest!=?",
                    (digest,),
                ).fetchone()[0]
                if used + len(data) > self._total_bytes:
                    used = self._evict_for_space(
                        connection, digest, used, self._total_bytes - len(data)
                    )
                if used + len(data) > self._total_bytes:
                    raise OSError(errno.ENOSPC, "会话图片归档总量已达上限")
                path = self._files.path(digest)
                path.parent.mkdir(parents=True, exist_ok=True)
                # Online exports exclude hidden staging files until the atomic rename.
                with NamedTemporaryFile(
                    dir=path.parent, prefix=".inbox-", delete=False, delete_on_close=False
                ) as stream:
                    temporary = Path(stream.name)
                try:
                    temporary.write_bytes(data)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            connection.execute(
                "INSERT INTO inbox_media_assets VALUES(?,?,?,1,?) ON CONFLICT(digest) "
                "DO UPDATE SET available=1, saved_at=excluded.saved_at",
                (digest, mime, len(data), now.isoformat()),
            )
            connection.executemany(
                "INSERT INTO inbox_media_links VALUES(?,?,?,?) "
                "ON CONFLICT(message_id,position) DO NOTHING",
                [(row.id, i, attachment.file_id, digest) for i in positions],
            )
            if self.on_archive:
                self.on_archive(connection, row, positions)

    def _cleanup_expired_unlinked(self, connection: Connection, now: datetime) -> None:
        cutoff = (now - self._retention).isoformat()
        rows = connection.execute(
            "SELECT digest FROM inbox_media_assets a WHERE saved_at<=? AND NOT EXISTS "
            "(SELECT 1 FROM inbox_media_links l WHERE l.digest=a.digest)",
            (cutoff,),
        ).fetchall()
        for (digest,) in rows:
            self._files.path(digest).unlink(missing_ok=True)
            connection.execute("DELETE FROM inbox_media_assets WHERE digest=?", (digest,))
        self._next_cleanup = now + timedelta(days=1)

    def _evict_for_space(
        self, connection: Connection, exclude_digest: str, used: int, target_used: int
    ) -> int:
        # 先清理已无消息引用的归档，再按时间淘汰最旧原件并保留引用以便后续按需补下载（D363）。
        unlinked = connection.execute(
            "SELECT digest, size, available FROM inbox_media_assets a "
            "WHERE digest!=? AND NOT EXISTS "
            "(SELECT 1 FROM inbox_media_links l WHERE l.digest=a.digest) "
            "ORDER BY saved_at ASC, rowid ASC",
            (exclude_digest,),
        ).fetchall()
        for item_digest, size, available in unlinked:
            if used <= target_used:
                return used
            self._files.path(item_digest).unlink(missing_ok=True)
            connection.execute("DELETE FROM inbox_media_assets WHERE digest=?", (item_digest,))
            if available:
                used -= size
        if used <= target_used:
            return used
        linked = connection.execute(
            "SELECT digest, size FROM inbox_media_assets "
            "WHERE available=1 AND digest!=? ORDER BY saved_at ASC, rowid ASC",
            (exclude_digest,),
        ).fetchall()
        for item_digest, size in linked:
            if used <= target_used:
                break
            self._files.path(item_digest).unlink(missing_ok=True)
            connection.execute(
                "UPDATE inbox_media_assets SET available=0 WHERE digest=?",
                (item_digest,),
            )
            used -= size
        return used

    def cleanup(self) -> None:
        """仅回收已过保留期且不再被任何消息使用的原件。"""
        with write_transaction(self._database, operation="inbox.media_cleanup") as connection:
            self._cleanup_expired_unlinked(connection, self._clock.now())
