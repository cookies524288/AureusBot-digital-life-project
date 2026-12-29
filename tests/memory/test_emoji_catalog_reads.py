"""表情目录使用入库格式，只读取当前页。"""

import sqlite3
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import aureus.memory.emoji_store as emoji_module
from aureus.common import ManualClock
from aureus.memory.emoji import EmojiStore, ImportedEmoji
from aureus.memory.history import MemorySource


def _image(color: str, image_format: str = "PNG") -> bytes:
    with Image.new("RGB", (8, 8), color) as image, BytesIO() as buffer:
        image.save(buffer, image_format)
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


def test_emoji_list_does_not_read_file_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)

    def refuse_open(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("列表不能打开附件。")

    monkeypatch.setattr(Path, "open", refuse_open)
    monkeypatch.setattr(emoji_module, "_file_media_type", refuse_open)

    rows, total = store.browse_page("", 0, 2)

    assert total == 5
    assert len(rows) == 2
    assert all(row.media_type == "image/png" and row.has_file for row in rows)


def test_emoji_format_filter_paginates_in_sql(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    store.upload(_image("cyan", "GIF"), registration_description="gif")
    original = EmojiStore._catalog_record
    hydrated: list[str] = []

    def record(store: EmojiStore, row: Any, removed: bool, attachments: Path | None) -> Any:
        hydrated.append(row["digest"])
        return original(store, row, removed, attachments)

    monkeypatch.setattr(EmojiStore, "_catalog_record", record)
    rows, total = store.browse_page("", 2, 2, image_format="png")

    assert total == 5
    assert len(rows) == 2
    assert hydrated == [row.digest for row in rows]


def test_emoji_format_filter_matches_previous(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.upload(_image("cyan", "GIF"), registration_description="gif")
    rows, _ = store.browse_page("", 0, 100, sort="most_used")
    expected = [row for row in rows if _file_type(tmp_path, row.digest) == "image/png"]
    assert store.browse_page("", 1, 2, sort="most_used", image_format="png") == (
        expected[1:3],
        len(expected),
    )


def _file_type(tmp_path: Path, digest: str | None) -> str | None:
    return emoji_module._file_media_type(
        tmp_path / "media" / "attachments" / digest if digest else None
    )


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


def test_workbench_entry_reads_id_and_record_in_one_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    [row] = store.browse_page("", 0, 1)[0]
    identifier = store.workbench_ids([row.entry_key])[row.entry_key]
    connections: list[sqlite3.Connection] = []
    connect = sqlite3.connect

    def counted_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = connect(*args, **kwargs)
        connections.append(connection)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", counted_connect)
        assert store.workbench_entry(identifier) == row
    assert len(connections) == 1
    assert store.set_removed([row.entry_key], True)
    removed = store.workbench_entry(identifier)
    assert removed is not None and removed.is_removed
    assert store.catalog_entry(row.entry_key) is None
    assert store.workbench_entry(-1) is None


def test_workbench_entry_preserves_source_without_asset(tmp_path: Path) -> None:
    store = _store(tmp_path)
    source = MemorySource("fixture", "main", "images", (17,))
    record = ImportedEmoji(
        source, None, "", False, False, 1, 0, None, None, '{"description": "缺少原件"}'
    )
    assert store.import_records([record]) == (1, 0)
    key = f"source:{source.encode()}"
    identifier = store.workbench_ids([key])[key]
    entry = store.workbench_entry(identifier)
    assert entry is not None and entry.entry_key == key
    assert entry.digest is None and entry.description == "缺少原件"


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
