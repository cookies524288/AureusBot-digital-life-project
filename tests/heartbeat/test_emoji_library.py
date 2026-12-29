"""表情审批、登记与候选用同一份真实目录状态。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import ManualClock
from aureus.memory.emoji import EmojiReviewResult, EmojiStore, EmojiTags


def _store(root: Path, limit: int = 200, auto_register: bool = True) -> EmojiStore:
    store = EmojiStore(
        root / "memory.db",
        root,
        ManualClock(datetime(2026, 1, 1, tzinfo=UTC)),
        registration_limit=limit,
        review_auto_register=auto_register,
    )
    store.open()
    return store


def _upload(store: EmojiStore, number: int, registered: bool = False) -> str:
    with Image.new("RGB", (1, 1), (number, 0, 0)) as image, BytesIO() as data:
        image.save(data, "PNG")
        return store.upload(
            data.getvalue(),
            registration_description="共同描述",
            tags=("共同标签",),
            is_registered=registered,
        )[0]


def test_many_approved_but_unregistered_are_not_sendable(tmp_path: Path) -> None:
    store = _store(tmp_path, limit=1)
    digests = [_upload(store, number) for number in range(5)]
    with ThreadPoolExecutor() as workers:
        results = list(
            workers.map(lambda digest: store.review_catalog(digest, "approved"), digests)
        )
    [candidate] = store.candidates()
    for digest, result in zip(digests, results, strict=True):
        assert result == EmojiReviewResult(
            "approved",
            digest == candidate.digest,
            None if digest == candidate.digest else "capacity_full",
        )
        assert (store.read_sendable(digest) is not None) == (digest == candidate.digest)


def test_review_approved_auto_registers_when_slot_available(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = _upload(store, 0)
    assert store.review_catalog(digest, "approved") == EmojiReviewResult("approved", True)
    assert store.candidates()[0].digest == digest
    assert store.review_catalog(digest, "rejected") == EmojiReviewResult("rejected", True)
    assert not store.candidates() and store.is_registered(digest)


def test_disabled_auto_registration_preserves_approval(tmp_path: Path) -> None:
    store = _store(tmp_path, auto_register=False)
    digest = _upload(store, 0)
    assert store.review_catalog(digest, "approved") == EmojiReviewResult(
        "approved", False, "auto_register_disabled"
    )
    assert not store.candidates()


@pytest.mark.parametrize("auto_register", [True, False])
@pytest.mark.parametrize("full", [True, False])
def test_first_recognition_preserves_manual_registration_choice(
    tmp_path: Path, auto_register: bool, full: bool
) -> None:
    store = _store(tmp_path, limit=1, auto_register=auto_register)
    occupant = _upload(store, 0, registered=True) if full else None
    with Image.new("RGB", (2, 2), "blue") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        original = buffer.getvalue()
    entry = store.collect(original)
    digest = entry.digest
    assert digest and store.catalog_counts()["unknown"] == 1
    tags = EmojiTags(emotion=("惊讶",), content=("蓝色",))
    assert store.register_recognition(digest, tags)
    assert not store.register_recognition(digest, ("迟到的结果",))
    assert store.read_incoming_catalog_match(digest, exact=True) == ("惊讶，蓝色", tags)
    assert store.read_incoming_catalog_match(digest, exact=False) is None
    assert not store.collect(original).is_registered
    store = _store(tmp_path, limit=1, auto_register=auto_register)
    [known] = store.browse("", 0, 10, "known")
    assert known.review == "unreviewed" and known.grouped_tags == tags
    assert store.registration_count() == int(full)
    assert store.read_sendable(digest) is None
    if occupant:
        with pytest.raises(ValueError, match="登记容量已满"):
            store.update_catalog(digest, is_registered=True)
        assert store.update_catalog(occupant, is_registered=False)
    assert store.update_catalog(digest, is_registered=True)
    [candidate] = store.candidates()
    assert candidate.digest == digest and candidate.review == "approved"
    assert store.read_sendable(digest) == original
    assert store.update_catalog(digest, is_banned=True)
    assert not store.candidates() and store.read_incoming_catalog_match(digest, exact=True) is None
    assert store.collect(original).is_banned
    [banned] = store.browse("", 0, 10, "banned")
    assert banned.review == "approved" and banned.grouped_tags == tags


def test_approval_without_description_remains_waiting_for_description(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with Image.new("RGB", (2, 2), "purple") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        digest, _ = store.upload(
            buffer.getvalue(), registration_description="", is_registered=False
        )
    assert store.review_catalog(digest, "approved") == EmojiReviewResult(
        "approved", False, "missing_description"
    )
    assert not store.candidates()


def test_tag_vector_writes_preserve_unchanged_axes_and_invalidate_changed_axes(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    digest = _upload(store, 0, registered=True)
    assert store.fill_missing_tags(digest, EmojiTags(emotion=("joy",), content=("celebration",)))
    assert store.write_vector(
        digest, "tag", "emotion", "text-space", (1.0, 0.0), expected_text="joy"
    )
    assert store.write_vector(
        digest, "tag", "content", "text-space", (0.0, 1.0), expected_text="共同标签"
    )

    assert store.update_catalog(digest, tags=("celebration", "party"))
    assert store.read_vector(digest, "tag", "emotion", "text-space") == (1.0, 0.0)
    assert store.read_vector(digest, "tag", "content", "text-space") is None

    description_digest = _upload(store, 1, registered=True)
    assert store.update_catalog(description_digest, tags=())
    assert store.write_vector(
        description_digest,
        "tag",
        "content",
        "text-space",
        (0.0, 1.0),
        expected_text="共同描述",
    )
    assert store.update_catalog(description_digest, description="新描述")
    assert store.read_vector(description_digest, "tag", "content", "text-space") is None


def test_legacy_database_migration_preserves_flat_tags_as_content(tmp_path: Path) -> None:
    database = tmp_path / "memory.db"
    media = tmp_path / "media"
    media.mkdir()
    attachments = media / "attachments"
    attachments.mkdir()
    with Image.new("RGB", (2, 2), "orange") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        original = buffer.getvalue()
    digest = sha256(original).hexdigest()
    (attachments / digest).write_bytes(original)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE emoji_assets (
                digest TEXT PRIMARY KEY, description TEXT NOT NULL, tags TEXT NOT NULL,
                is_registered INTEGER NOT NULL, is_banned INTEGER NOT NULL,
                collection_count INTEGER NOT NULL, use_count INTEGER NOT NULL,
                first_collected_at REAL, last_used_at REAL
            )"""
        )
        connection.execute(
            "INSERT INTO emoji_assets VALUES (?, ?, ?, 0, 0, 1, 0, 1.0, NULL)",
            (digest, "旧描述", json.dumps(["旧标签"], ensure_ascii=False)),
        )

    store = EmojiStore(database, media, ManualClock(datetime(2026, 1, 1, tzinfo=UTC)))
    store.open()
    entry = store.catalog_entry(f"asset:{digest}")
    assert entry is not None
    assert entry.grouped_tags == EmojiTags(content=("旧标签",))
    assert entry.vector_text("emotion") is None
    assert entry.vector_text("content") == "旧标签"


def test_emotion_only_grouped_tags_are_not_reinterpreted_as_content(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with Image.new("RGB", (2, 2), "green") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        entry = store.collect(buffer.getvalue())
    assert entry.digest is not None
    assert store.register_recognition(entry.digest, EmojiTags(emotion=("喜悦",))) is True
    recognized = store.catalog_entry(entry.entry_key)
    assert recognized is not None
    assert recognized.grouped_tags == EmojiTags(emotion=("喜悦",))
    assert recognized.vector_text("emotion") == "喜悦"
    assert recognized.vector_text("content") is None


def test_batch_register_approved_skips_bad_media_and_obeys_batch_limit(tmp_path: Path) -> None:
    store = _store(tmp_path, limit=1, auto_register=False)
    digests = [_upload(store, number) for number in range(3)]
    for digest in digests:
        result = store.review_catalog(digest, "approved")
        assert result == EmojiReviewResult("approved", False, "auto_register_disabled")

    first, second, third = sorted(digests)
    broken = second
    (tmp_path / "attachments" / broken).unlink()
    store._review_auto_register = True
    result = store.batch_register_approved(limit=2)
    assert result == {
        "registered": 1,
        "capacity_blocked": 0,
        "media_unavailable": 1,
    }
    assert store.is_registered(first if first != broken else third)
    assert not store.is_registered(broken)
    assert not store.is_registered(third if third != broken else first)
    with pytest.raises(ValueError, match="找不到可用原件"):
        store.review_catalog(broken, "approved")
    assert store.candidates()[0].digest != broken


def test_batch_register_approved_skips_malformed_media_and_continues(tmp_path: Path) -> None:
    store = _store(tmp_path, limit=1, auto_register=False)
    valid = _upload(store, 0)
    assert store.review_catalog(valid, "approved") == EmojiReviewResult(
        "approved", False, "auto_register_disabled"
    )

    malformed = b"\x89PNG\r\n\x1a\nnot a png image"
    malformed_digest = sha256(malformed).hexdigest()
    store._attachments.mkdir(parents=True, exist_ok=True)
    (store._attachments / malformed_digest).write_bytes(malformed)
    with sqlite3.connect(tmp_path / "memory.db") as connection:
        connection.execute(
            """INSERT INTO emoji_assets
               (digest, description, tags, is_registered, is_banned, collection_count,
                use_count, first_collected_at, last_used_at)
               VALUES (?, ?, '[]', 0, 0, 1, 0, 1.0, NULL)""",
            (malformed_digest, "损坏原件"),
        )
        connection.execute("INSERT INTO emoji_reviews VALUES (?, 'approved')", (malformed_digest,))

    assert store.read_media(malformed_digest) == malformed
    with pytest.raises(ValueError, match="损坏或无法完整读取"):
        store.review_catalog(malformed_digest, "approved")
    result = store.batch_register_approved(limit=2)
    assert result == {"registered": 1, "capacity_blocked": 0, "media_unavailable": 1}
    assert store.is_registered(valid)
    assert not store.is_registered(malformed_digest)


def test_candidates_do_not_collapse_on_shared_tags(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digests = {_upload(store, number, True) for number in range(100)}
    assert {record.digest for record in store.candidates()} == digests
    assert store.candidate_count() == 100


def test_manual_ban_and_full_catalog_recovery_preserve_review_and_tags(tmp_path: Path) -> None:
    store = _store(tmp_path, limit=1)
    digest = _upload(store, 11)
    key = f"asset:{digest}"
    assert store.update_catalog(digest, tags=("笑", "开心"), is_banned=True)
    store.open()
    item = store.catalog_entry(key)
    assert item is not None and item.review == "unreviewed"
    assert store.review_catalog(digest, "approved") == EmojiReviewResult(
        "approved", False, "banned"
    )
    with pytest.raises(ValueError, match="先单独解封"):
        store.update_catalog(digest, is_registered=True, is_banned=False)
    assert not store.allows_send(digest) and store.registration_count() == 0
    assert store.update_catalog(digest, is_banned=False)
    assert not store.allows_send(digest)
    assert store.update_catalog(digest, is_registered=True)
    assert store.registration_count() == 1 and store.read_sendable(digest)
    assert store.review_catalog(digest, "rejected")
    assert store.registration_count() == 1 and not store.allows_send(digest)
    assert store.review_catalog(digest, "approved")
    assert store.set_removed([key], True)
    assert not store.allows_send(digest) and store.registration_count() == 0
    other = _upload(store, 12, registered=True)
    with pytest.raises(ValueError, match="超过表情登记容量"):
        store.set_removed([key], False)
    assert store.allows_send(other) and store.registration_count() == 1
    assert store.update_catalog(other, is_registered=False)
    assert store.set_removed([key], False)
    assert store.registration_count() == 1 and store.read_sendable(digest)
    item = store.catalog_entry(key)
    assert item and item.tags == ("笑", "开心") and item.description == "共同描述"
    assert store.update_catalog(digest, is_banned=True)
    assert not store.allows_send(digest) and store.registration_count() == 0
