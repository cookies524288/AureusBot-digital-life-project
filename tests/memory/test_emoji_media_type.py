"""表情格式列：写入原件时按文件头登记，统计不再打开附件（D211）。"""

from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.memory.emoji import EmojiMaterial, EmojiStore, ImportedEmoji
from aureus.memory.history import MemorySource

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
