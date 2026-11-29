"""表情目录只按当前页读取文件头，不随总数读取原图。"""

from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import aureus.memory.emoji as emoji_module
from aureus.common import ManualClock
from aureus.memory.emoji import EmojiStore


def _image(color: str) -> bytes:
    with Image.new("RGB", (8, 8), color) as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        return buffer.getvalue()


def _store(tmp_path: Path) -> EmojiStore:
    store = EmojiStore(
        tmp_path / "emoji.db", tmp_path / "media", ManualClock(datetime(2026, 1, 1, tzinfo=UTC))
    )
    store.open()
    for color in ("red", "green", "blue", "yellow", "purple"):
        store.upload(_image(color), registration_description=color)
    return store


def _count_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], list[str]]:
    full_reads: list[str] = []
    header_reads: list[str] = []
    original_read_media = EmojiStore.read_media
    original_header = emoji_module._file_media_type

    def counted_read_media(store: EmojiStore, digest: str) -> bytes | None:
        full_reads.append(digest)
        return original_read_media(store, digest)

    def counted_header(path: Path | None) -> str | None:
        header_reads.append(path.name if path is not None else "")
        return original_header(path)

    monkeypatch.setattr(EmojiStore, "read_media", counted_read_media)
    monkeypatch.setattr(emoji_module, "_file_media_type", counted_header)
    return full_reads, header_reads


def test_emoji_list_reads_only_page_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    full_reads, header_reads = _count_reads(monkeypatch)

    rows, total = store.browse_page("", 0, 2)

    assert total == 5
    assert len(rows) == 2
    assert full_reads == []
    assert len(header_reads) == 2


def test_emoji_single_entry_reads_one_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    full_reads, header_reads = _count_reads(monkeypatch)
    [row] = store.browse_page("", 0, 1)[0]
    full_reads.clear()
    header_reads.clear()

    entry = store.catalog_entry(row.entry_key)

    assert entry is not None and entry.digest == row.digest
    assert full_reads == []
    assert len(header_reads) == 1


def test_emoji_format_counts_read_no_media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(tmp_path)
    full_reads, header_reads = _count_reads(monkeypatch)
    original_open = Path.open
    opened: list[str] = []

    def counted_open(path: Path, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(path))
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted_open)

    assert store.catalog_format_counts() == {"png": 5}
    assert full_reads == []
    assert header_reads == []
    assert opened == []


def test_candidate_count_without_file_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    [missing] = store.candidates()[:1]
    assert missing.digest is not None
    (tmp_path / "media" / "attachments" / missing.digest).unlink()
    store.refresh_sendable_pool()
    assert store.candidate_count() == 4

    original_open = Path.open
    opened: list[str] = []

    def counted_open(path: Path, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(path))
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted_open)

    assert store.candidate_count() == 4
    assert opened == []
