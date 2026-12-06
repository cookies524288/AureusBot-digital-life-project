"""用合成数据覆盖 MaiBot 表情合并和旧目录升级。"""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.emoji import EmojiStore, ImportedEmoji
from aureus.memory.history import MemorySource


def _store(tmp_path: Path) -> EmojiStore:
    store = EmojiStore(
        tmp_path / "emoji.db", tmp_path, ManualClock(datetime(2026, 12, 6, tzinfo=UTC))
    )
    store.open()
    return store


def _imported(digest: str, source: str) -> ImportedEmoji:
    return ImportedEmoji(
        MemorySource("legacy", "main", "images", (source,)),
        digest,
        "",
        False,
        False,
        1,
        3,
        50.0,
        None,
        "{}",
    )


def test_same_digest_merges_sources_and_infers_review_from_final_status(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with Image.new("RGB", (8, 8), "blue") as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        data = buffer.getvalue()
    digest = sha256(data).hexdigest()
    attachments = tmp_path / "attachments"
    attachments.mkdir()
    (attachments / digest).write_bytes(data)
    banned = replace(_imported(digest, "1"), is_banned=True, is_registered=True)
    registered = replace(
        _imported(digest, "2"),
        description="  蓝色  ",
        is_registered=True,
        collection_count=2,
        use_count=7,
        collected_at=35.0,
        last_used_at=80.0,
    )
    duplicate = replace(_imported(digest, "3"), description="其他描述", last_used_at=55.0)
    banned_only = replace(_imported("e" * 64, "4"), is_banned=True, is_registered=True)
    records = (banned, registered, duplicate, banned_only)

    assert store.import_records(records) == (4, 2)
    assert store.import_records(records) == (0, 0)
    [entry] = store.browse("", 0, 10, "registered")
    assert entry.digest == digest
    assert entry.review == "approved"
    assert entry.description == "蓝色"
    assert entry.media_type == "image/png"
    assert (entry.collection_count, entry.use_count) == (4, 7)
    assert (entry.collected_at, entry.last_used_at) == (35.0, 80.0)
    assert not store.unregister_curation_duplicate(digest)
    [rejected] = store.browse("", 0, 10, "banned")
    assert (rejected.is_registered, rejected.review) == (False, "rejected")


def test_reimport_keeps_explicit_rejection_and_existing_flags(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = "a" * 64
    assert store.import_records([_imported(digest, "1")]) == (1, 1)
    assert store.review_catalog(digest, "rejected") is not None
    assert store.update_catalog(digest, is_banned=True)

    record = replace(_imported(digest, "2"), is_registered=True, description="补齐说明")
    assert store.import_records([record]) == (1, 0)
    entry = store.catalog_entry(f"asset:{digest}")
    assert entry is not None
    assert (entry.is_registered, entry.is_banned, entry.review) == (False, True, "rejected")
    assert entry.description == "补齐说明"


def test_reopen_repairs_legacy_flags_and_missing_reviews_idempotently(tmp_path: Path) -> None:
    store = _store(tmp_path)
    database = tmp_path / "emoji.db"
    with write_transaction(database, operation="test.legacy_emoji") as connection:
        connection.executemany(
            """INSERT INTO emoji_assets
               (digest, description, tags, is_registered, is_banned, collection_count, use_count)
               VALUES (?, '', '[]', ?, ?, 0, 0)""",
            [("a", 1, 0), ("b", 1, 1), ("c", 1, 0), ("d", 0, 0)],
        )
        connection.execute("INSERT INTO emoji_reviews VALUES ('c', 'rejected')")

    for _ in range(2):
        store.open()
        with closing(open_connection(database, read_only=True)) as connection:
            states = connection.execute(
                """SELECT digest, is_registered, is_banned, verdict, version
                   FROM emoji_assets LEFT JOIN emoji_reviews USING (digest)
                   LEFT JOIN emoji_registration_versions USING (digest) ORDER BY digest"""
            )
            assert [tuple(row) for row in states] == [
                ("a", 1, 0, "approved", None),
                ("b", 0, 1, "rejected", 1),
                ("c", 1, 0, "rejected", None),
                ("d", 0, 0, None, None),
            ]


def test_banning_unregisters_even_with_explicit_conflicting_flags(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = "a" * 64
    store.import_records([replace(_imported(digest, "1"), is_registered=True)])
    assert store.update_catalog(digest, is_banned=True, is_registered=True)
    entry = store.catalog_entry(f"asset:{digest}")
    assert entry is not None
    assert (entry.is_registered, entry.is_banned, entry.review) == (False, True, "approved")
