"""Read D363 originals for both live Inbox access and portable snapshots."""

import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection

from aureus.common.image_signatures import image_mime

_DIGEST = re.compile("[a-f0-9]{64}")


@dataclass(frozen=True)
class InboxMediaFiles:
    """Resolve and verify content-addressed originals without updating availability."""

    directory: Path
    max_bytes: int

    def path(self, digest: str) -> Path:
        """Keep every original directly inside the configured archive directory."""
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise ValueError("收件箱图片摘要无效")
        if self.directory.resolve() != self.directory.absolute():
            raise ValueError("会话图片目录不能经过链接")
        return self.directory / digest

    def read(self, digest: str, mime: str, size: int) -> bytes | None:
        """Return only matching bytes, even if a concurrent eviction removes the file."""
        return self._read_original(self.path(digest), mime, size)

    def _read_original(self, path: Path, mime: str, size: int) -> bytes | None:
        if path.is_symlink() or not isinstance(size, int) or not 0 < size <= self.max_bytes:
            return None
        try:
            if path.stat().st_size != size:
                return None
            with path.open("rb") as stream:
                data = stream.read(size + 1)
        except FileNotFoundError:
            return None
        if len(data) == size and image_mime(data) == mime and sha256(data).hexdigest() == path.name:
            return data
        return None

    def snapshot(self, database: Connection) -> dict[Path, bytes | None]:
        """Read each linked digest once from a SQLite snapshot, marking evictions as absent."""
        links = database.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbox_media_links'"
        ).fetchone()
        if links is None:  # Older databases predate D363.
            return {}
        originals: dict[Path, bytes | None] = {}
        for digest, mime, size, available in database.execute(
            "SELECT DISTINCT l.digest, a.mime, a.size, a.available FROM inbox_media_links l "
            "LEFT JOIN inbox_media_assets a USING(digest)"
        ):
            path = self.path(digest)
            if available == 0:
                originals[path] = None
                continue
            data = self._read_original(path, mime, size)
            if data is None:
                raise ValueError(f"收件箱图片原件缺失或与数据库快照不符（{digest}）。")
            originals[path] = data
        return originals
