"""缩略图缓存清理与后台生成池的本地行为（D211）。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from aureus.memory.emoji_thumbnails import EmojiThumbnailCache


def _image(color: str) -> bytes:
    with Image.new("RGB", (8, 8), color) as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        return buffer.getvalue()


def test_cleanup_keeps_files_it_cannot_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = EmojiThumbnailCache(tmp_path, lambda: set())
    first = _image("red")
    second = _image("blue")
    first_digest = sha256(first).hexdigest()
    second_digest = sha256(second).hexdigest()
    cache.render(first_digest, first)
    cache.render(second_digest, second)
    blocked = tmp_path / "emoji_thumbnails" / f"{first_digest}.webp"
    original_unlink = Path.unlink

    def unlink(path: Path, *args: Any, **kwargs: Any) -> None:
        if path == blocked:
            raise PermissionError("文件正在发送")
        original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)

    assert cache.cleanup(clear=True) == (1, 1)
    assert blocked.exists()
    assert not (tmp_path / "emoji_thumbnails" / f"{second_digest}.webp").exists()


def test_close_is_idempotent(tmp_path: Path) -> None:
    cache = EmojiThumbnailCache(tmp_path, lambda: set())
    cache.close()
    cache.close()
