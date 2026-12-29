"""表情格式列：写入原件时按文件头登记，统计不再打开附件（D211）。"""

import logging
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.emoji import EmojiMaterial, EmojiStore, ImportedEmoji
from aureus.memory.history import MemorySource
from aureus.memory.workbench_id_backfill import EmojiMediaTypeSource, WorkbenchIdBackfill

NOW = datetime(2026, 11, 29, tzinfo=UTC)


def _image(fmt: str, color: str) -> bytes:
    with Image.new("RGB", (8, 8), color) as image, BytesIO() as buffer:
        image.save(buffer, fmt)
        return buffer.getvalue()


def _store(tmp_path: Path) -> EmojiStore:
    store = EmojiStore(tmp_path / "emoji.db", tmp_path / "media", ManualClock(NOW))
    store.open()
    return store


def _media_types(tmp_path: Path) -> dict[str, str | None]:
    with closing(open_connection(tmp_path / "emoji.db", read_only=True)) as connection:
        return {
            row["digest"]: row["media_type"]
            for row in connection.execute("SELECT digest, media_type FROM emoji_assets")
        }


def test_new_asset_records_media_type(tmp_path: Path) -> None:
    store = _store(tmp_path)
    uploaded = {
        fmt: store.upload(_image(fmt, color), registration_description=fmt)
        for fmt, color in (("PNG", "red"), ("GIF", "green"), ("WEBP", "blue"))
    }
    collected = store.collect(_image("GIF", "yellow"))
    material = _image("PNG", "purple")
    store.import_materials(
        [EmojiMaterial(sha256(material).hexdigest(), material, "素材", "synthetic")],
        confirmed=True,
        register=False,
    )

    media_types = _media_types(tmp_path)
    assert media_types[uploaded["PNG"][0]] == "image/png"
    assert media_types[uploaded["GIF"][0]] == "image/gif"
    assert media_types[uploaded["WEBP"][0]] == "image/webp"
    assert collected.digest is not None
    assert media_types[collected.digest] == "image/gif"
    assert media_types[sha256(material).hexdigest()] == "image/png"


def test_imported_records_keep_media_type_null(tmp_path: Path) -> None:
    """迁移记录只写入目录元数据、没有原件，格式留给启动整理任务（D211 第一条）。"""
    store = _store(tmp_path)
    digest = sha256(_image("PNG", "orange")).hexdigest()
    store.import_records(
        [
            ImportedEmoji(
                MemorySource("legacy", "main", "emoji", (digest,)),
                digest,
                "旧表情",
                True,
                False,
                1,
                0,
                None,
                None,
                "{}",
            )
        ]
    )

    assert _media_types(tmp_path)[digest] is None


def test_media_type_column_is_added_to_existing_database(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.open()
    with closing(open_connection(tmp_path / "emoji.db", read_only=True)) as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(emoji_assets)")}
    assert "media_type" in columns


def _unique_png(number: int) -> bytes:
    color = (number % 256, (number // 256) % 256, 7)
    with Image.new("RGB", (24, 24), color) as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        return buffer.getvalue()


def _seed_legacy_assets(tmp_path: Path, count: int) -> list[str]:
    """按升级前的表结构写入只有元数据、没有格式列内容的记录。"""
    attachments = tmp_path / "media" / "attachments"
    attachments.mkdir(parents=True, exist_ok=True)
    digests: list[str] = []
    for number in range(count):
        data = _unique_png(number)
        digest = sha256(data).hexdigest()
        (attachments / digest).write_bytes(data)
        digests.append(digest)
    with write_transaction(tmp_path / "emoji.db", operation="test.seed_legacy") as connection:
        connection.executemany(
            """INSERT INTO emoji_assets
               (digest, description, tags, is_registered, is_banned, collection_count,
                use_count, first_collected_at, last_used_at)
               VALUES (?, ?, '[]', 0, 0, 1, 0, 0, NULL)""",
            ((digest, f"旧表情 {number}") for number, digest in enumerate(digests)),
        )
        connection.execute(
            """INSERT INTO emoji_assets
               (digest, description, tags, is_registered, is_banned, collection_count,
                use_count, first_collected_at, last_used_at)
               VALUES (?, '原件已丢失', '[]', 0, 0, 1, 0, 0, NULL)""",
            (sha256(b"missing-original").hexdigest(),),
        )
    return digests


def test_media_type_backfill_in_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = _store(tmp_path)
    _seed_legacy_assets(tmp_path, 450)
    batches: list[list[str]] = []
    original = store.assign_media_types

    def spied(digests: list[str]) -> None:
        batches.append(list(digests))
        original(digests)

    monkeypatch.setattr(store, "assign_media_types", spied)
    backfill = WorkbenchIdBackfill([EmojiMediaTypeSource(store)])
    with caplog.at_level(logging.INFO):
        backfill.run()

    assert [len(batch) for batch in batches] == [200, 200, 51]
    assert backfill.progress().done == 451
    assert backfill.progress().total == 451
    media_types = _media_types(tmp_path)
    assert list(media_types.values()).count("image/png") == 450
    assert media_types[sha256(b"missing-original").hexdigest()] is None
    assert "1 条没有可读原件" in caplog.text
