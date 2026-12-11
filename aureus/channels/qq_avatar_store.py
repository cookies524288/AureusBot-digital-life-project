"""QQ 会话头像的磁盘缓存。元数据与原件同文件原子替换（D363）。"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from aureus.common.image_signatures import image_mime

MAX_AVATAR_BYTES = 128 * 1024
_HEADER_LIMIT = 512
_CACHE_FILE = re.compile(r"[a-f0-9]{64}\.avatar")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AvatarEntry:
    """一次查询的到期时刻和可用头像。"""

    expires: datetime
    media: tuple[bytes, str] | None


class AvatarStore:
    """一次替换同时发布有效期、内容校验值和头像，避免中途退出造成版本错配。"""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def read(self, key: str) -> AvatarEntry | None:
        """核验文件长度、格式和哈希，再恢复头像。"""
        path = self.directory / f"{key}.avatar"
        try:
            with path.open("rb") as stream:
                header = json.loads(stream.readline(_HEADER_LIMIT))
                expires = datetime.fromisoformat(header["expires"])
                data = stream.read(MAX_AVATAR_BYTES + 1)
            if expires.tzinfo is None or len(data) > MAX_AVATAR_BYTES:
                raise ValueError("头像大小或有效期无效")
            mime = image_mime(data)
            if sha256(data).hexdigest() != header["digest"] or (data and mime is None):
                raise ValueError("头像签名或校验值无效")
            return AvatarEntry(expires, (data, mime) if mime is not None else None)
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError) as error:
            logger.warning("QQ 头像缓存损坏，需要重新获取：%s", error)
            return None

    def write(self, key: str, entry: AvatarEntry) -> None:
        """在同目录完成写入后原子替换头像文件。"""
        data = entry.media[0] if entry.media else b""
        header = {"expires": entry.expires.isoformat(), "digest": sha256(data).hexdigest()}
        self.directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.directory, delete=False, delete_on_close=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(json.dumps(header).encode("ascii") + b"\n")
                stream.write(data)
                stream.close()
                temporary.replace(self.directory / f"{key}.avatar")
            finally:
                stream.close()
                temporary.unlink(missing_ok=True)

    def prune(self, now: datetime, retention: timedelta) -> None:
        """只清理有效期结束后超过保留期的自有缓存文件。"""
        for path in self.directory.glob("*.avatar"):
            if not _CACHE_FILE.fullmatch(path.name):
                continue
            entry = self.read(path.stem)
            if entry is not None and entry.expires + retention <= now:
                path.unlink(missing_ok=True)
