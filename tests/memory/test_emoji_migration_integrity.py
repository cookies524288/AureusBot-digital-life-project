"""用合成数据覆盖 MaiBot 表情合并和旧目录升级。"""

import json
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.emoji import EmojiStore, EmojiTags, ImportedEmoji
from aureus.memory.history import MemorySource
from tests.memory.test_emoji import _png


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


@pytest.mark.parametrize("registered", [True, False])
def test_restore_missing_original_preserves_catalog_and_rechecks_digest(
    tmp_path: Path, registered: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    data = _png("blue")
    digest = sha256(data).hexdigest()
    item = replace(_imported(digest, "1"), description="蓝色方块", is_registered=registered)
    store.import_records([item])
    store.refresh_sendable_pool()
    before = store.catalog_entry(f"asset:{digest}")
    assert before and not before.has_file and store.candidate_count() == 0
    other = _png("red")
    assert not store.restore_missing_media(digest, other)
    assert not store.restore_missing_media(sha256(other).hexdigest(), other)
    assert store.restore_missing_media(digest, data)
    assert store.catalog_entry(before.entry_key) == replace(
        before, has_file=True, media_type="image/png"
    )
    assert store.catalog_format_counts() == {"png": 1}
    assert store.candidate_count() == len(store.candidates()) == int(registered)
    assert store.read_sendable(digest) == (data if registered else None)

    def unexpected_write(_digest: str, _data: bytes) -> None:
        pytest.fail("已有原件不得再次写入")

    monkeypatch.setattr(store, "_write_media", unexpected_write)
    assert not store.restore_missing_media(digest, data)
    path = tmp_path / "attachments" / digest
    path.write_bytes(b"broken")
    assert not store.restore_missing_media(digest, data)
    assert path.read_bytes() == b"broken" and store.read_sendable(digest) is None


def test_incomplete_sticker_cannot_restore_a_missing_original(tmp_path: Path) -> None:
    store = _store(tmp_path)
    data = b"GIF89a"
    digest = sha256(data).hexdigest()
    store.import_records([replace(_imported(digest, "1"), description="蓝色方块")])
    with pytest.raises(ValueError):
        store.restore_missing_media(digest, data)
    assert not (tmp_path / "attachments" / digest).exists()
    assert store.catalog_format_counts() == {}


@pytest.mark.parametrize("change", ["ban", "remove", "reject"])
def test_excluded_original_stays_missing_on_collection_or_late_hit(
    tmp_path: Path, change: str
) -> None:
    store = _store(tmp_path)
    data = _png("blue")
    digest = sha256(data).hexdigest()
    store.import_records([_imported(digest, "1")])
    key = f"asset:{digest}"
    if change == "ban":
        assert store.update_catalog(digest, is_banned=True)
    elif change == "remove":
        assert store.set_removed([key], True)
    else:
        assert store.review_catalog(digest, "rejected")
    before = store.catalog_entry(key, removed=change == "remove")
    assert before and store.read_incoming_catalog_match(digest, exact=True) is None
    observed = store.collect(data, description="其他说明", tags=("其他标签",))
    assert not observed.has_file and observed.collection_count == before.collection_count + 1
    assert not store.collect(data, description="确认说明", tags=("标签",), register=True).has_file
    assert not store.restore_missing_media(digest, data)
    assert not (tmp_path / "attachments" / digest).exists()
    assert store.catalog_entry(key, removed=change == "remove") == replace(
        before, collection_count=before.collection_count + 1
    )


@pytest.mark.parametrize("imported", [True, False])
def test_edited_labels_matching_short_manual_text_are_preserved(
    tmp_path: Path, imported: bool
) -> None:
    store = _store(tmp_path)
    data = _png("blue")
    digest = sha256(data).hexdigest()
    if imported:
        store.import_records([replace(_imported(digest, "1"), description="蓝色方块")])
    else:
        store.upload(data)
    assert store.update_catalog(digest, description="蓝色", tags=("蓝色",))
    assert not store.needs_scene(digest)
    assert not store.fill_missing_scene(digest, "一片蓝色。")


@pytest.mark.parametrize("blank", [False, True])
def test_fill_sticker_scene_once_preserves_existing_tags_and_registration(
    tmp_path: Path, blank: bool
) -> None:
    store = _store(tmp_path)
    entry = store.collect(_png("blue"))
    digest = entry.digest
    assert digest and not store.needs_scene(digest)
    tags = EmojiTags(emotion=("平静",), content=("蓝色",))
    assert store.register_recognition(digest, tags)
    if blank:
        assert store.update_catalog(digest, description="")
        assert store.read_incoming_catalog_match(digest, exact=True) == ("", tags)
        assert store.read_incoming_catalog_match(digest, exact=False) is None
    else:
        assert store.update_catalog(digest, is_registered=True)
        assert store.write_vector(digest, "tag", "content", "test", (1.0,), expected_text="蓝色")
    before = store.catalog_entry(entry.entry_key)
    assert before and store.needs_scene(digest)
    assert not store.fill_missing_scene(digest, " ")
    assert not store.fill_missing_scene(digest, "平静，蓝色")
    scene = "整个画面是一片纯蓝色。"
    assert store.fill_missing_scene(digest, scene)
    assert not store.needs_scene(digest)
    assert not store.fill_missing_scene(digest, "迟到的画面。")
    assert store.catalog_entry(entry.entry_key) == replace(before, description=scene)
    assert store.read_incoming_catalog_match(digest, exact=True) == (scene, tags)
    if not blank:
        assert store.read_vector(digest, "tag", "content", "test") == (1.0,)


@pytest.mark.parametrize("change", ["edit", "ban", "remove", "reject"])
def test_late_sticker_scene_respects_catalog_maintenance(tmp_path: Path, change: str) -> None:
    store = _store(tmp_path)
    entry = store.collect(_png("green"))
    digest = entry.digest
    assert digest and store.register_recognition(digest, ("开心", "绿色"))
    assert store.needs_scene(digest)
    if change == "edit":
        assert store.update_catalog(digest, description="笑了,真好")
    elif change == "ban":
        assert store.update_catalog(digest, is_banned=True)
    elif change == "remove":
        assert store.set_removed([entry.entry_key], True)
    else:
        assert store.review_catalog(digest, "rejected")
    before = store.catalog_entry(entry.entry_key, removed=change == "remove")
    assert before and not store.needs_scene(digest)
    assert not store.fill_missing_scene(digest, "迟到的画面。")
    assert store.catalog_entry(entry.entry_key, removed=change == "remove") == before


def test_old_curation_template_must_match_both_axes(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = store.collect(_png("blue"), tags=("蓝色", "方块")).digest
    assert digest
    generated = "画面：蓝色、方块｜情绪：平静｜适用场景：表达平静时"
    assert store.fill_missing_tags(digest, EmojiTags(emotion=("平静",)), description=generated)
    assert store.needs_scene(digest)
    assert store.iter_incomplete_recognition(1)[0].digest == digest
    assert store.update_catalog(digest, description=generated.replace("蓝色、方块", "蓝色的方块"))
    assert not store.needs_scene(digest)
    assert store.iter_incomplete_recognition(1) == []
    assert not store.fill_missing_tags(digest, EmojiTags(), description="迟到的画面。")
    assert not store.fill_missing_scene(digest, "迟到的画面。")


@pytest.mark.parametrize("content", [(), ("方块",)])
def test_maintenance_keeps_generated_label_join_eligible_until_scene(
    tmp_path: Path, content: tuple[str, ...]
) -> None:
    store = _store(tmp_path)
    digest = store.collect(_png("red")).digest
    assert digest and store.register_recognition(digest, EmojiTags(("平静",), content))
    assert store.update_catalog(digest, is_registered=True)
    [before] = store.iter_incomplete_recognition(1)
    suggestion = EmojiTags(("开心",), ("红色",))
    assert not store.fill_missing_tags(digest, suggestion)
    assert not store.fill_missing_tags(digest, suggestion, description=before.description)
    assert store.iter_incomplete_recognition(1) == [before]
    assert store.needs_scene(digest)
    assert store.fill_missing_tags(digest, suggestion, description="整个画面是红色。")
    assert not store.iter_incomplete_recognition(1)
    assert not store.needs_scene(digest)
    [after] = store.candidates()
    assert after.grouped_tags == EmojiTags(("平静",), content or ("红色",))
    assert after.description == "整个画面是红色。"


def test_maintenance_restores_original_import_labels_when_saving_scene(tmp_path: Path) -> None:
    store = _store(tmp_path)
    data = _png("blue")
    digest = sha256(data).hexdigest()
    raw = {"image_type": "emoji", "description": "开心,喜悦,惊讶"}
    imported = replace(
        _imported(digest, "1"), description=raw["description"], original=json.dumps(raw)
    )
    assert store.import_records([imported]) == (1, 1)
    entry = store.collect(data)
    [before] = store.iter_incomplete_recognition(1)
    labels = EmojiTags(("其他",), ("蓝色",))
    assert not store.fill_missing_tags(digest, labels)
    assert store.iter_incomplete_recognition(1) == [before]
    assert store.fill_missing_tags(digest, labels, description="蓝色方块。")
    assert not store.iter_incomplete_recognition(1)
    after = store.catalog_entry(entry.entry_key)
    assert after and after.source == imported.source.encode()
    assert after.description == "蓝色方块。"
    assert after.grouped_tags == EmojiTags(("开心", "喜悦", "惊讶"), ("蓝色",))
    assert not after.is_registered and (after.collection_count, after.use_count) == (2, 3)


@pytest.mark.parametrize("processed", [True, None])
def test_maibot_tag_only_import_keeps_source_and_emotions(
    tmp_path: Path, processed: bool | None
) -> None:
    store = _store(tmp_path)
    data = _png("blue")
    digest = sha256(data).hexdigest()
    original: dict[str, str | bool] = {"image_type": "emoji", "description": "开心,喜悦,惊讶"}
    if processed is not None:
        original["vlm_processed"] = processed
    imported = replace(
        _imported(digest, "1"),
        description="开心,喜悦,惊讶",
        original=json.dumps(original, ensure_ascii=False),
        is_registered=True,
    )
    assert store.import_records([imported]) == (1, 1)
    entry = store.collect(data)
    assert store.needs_scene(digest)
    assert store.write_vector(
        digest, "tag", "content", "test", (1.0,), expected_text=entry.description
    )
    assert store.write_vector(digest, "image", "", "test", (1.0,))
    assert not store.fill_missing_scene(digest, "开心，喜悦，惊讶")
    scene = "画面为蓝色方块。"
    assert store.fill_missing_scene(digest, scene)
    assert not store.needs_scene(digest)
    tags = ("开心", "喜悦", "惊讶")
    assert store.read_incoming_catalog_match(digest, exact=True) == (scene, EmojiTags(emotion=tags))
    assert store.read_vector(digest, "tag", "content", "test") is None
    assert store.read_vector(digest, "image", "", "test") == (1.0,)
    [after] = store.browse("喜悦", 0, 10)
    assert after.description == scene and after.tags == tags and after.review == "approved"
    assert after.is_registered and (after.collection_count, after.use_count) == (2, 3)
    with closing(open_connection(tmp_path / "emoji.db", read_only=True)) as db:
        [source] = db.execute("SELECT source_key, original FROM emoji_sources")
        assert tuple(source) == (imported.source.encode(), imported.original)


@pytest.mark.parametrize(
    "text,image_type,processed",
    [
        ("笑脸", "emoji", True),
        ("开心,开心", "emoji", True),
        ("猫在笑,狗在跑", "emoji", True),
        ("小猫抬起爪子,跟你打招呼。", "emoji", True),
        ("开心,喜悦,惊讶", "photo", True),
        ("开心,喜悦,惊讶", "emoji", False),
    ],
)
def test_ambiguous_imported_descriptions_are_not_rewritten(
    tmp_path: Path, text: str, image_type: str, processed: bool
) -> None:
    store = _store(tmp_path)
    digest = "b" * 64
    raw = {"image_type": image_type, "description": text, "vlm_processed": processed}
    item = replace(_imported(digest, "1"), description=text, original=json.dumps(raw))
    assert store.import_records([item]) == (1, 1)
    assert not store.needs_scene(digest)
    assert not store.fill_missing_scene(digest, "新画面。")
    assert store.fill_missing_tags(digest, EmojiTags(("平静",), ("方块",)), description="新画面。")
    assert store.read_incoming_catalog_match(digest, exact=True) == (
        text,
        EmojiTags(("平静",), ("方块",)),
    )
    assert store.update_catalog(digest, description="笑了,真好")
    assert not store.needs_scene(digest)


def _published_sticker(store: EmojiStore, *, registered: bool) -> ImportedEmoji:
    data = _png("green")
    digest = sha256(data).hexdigest()
    description = "画面是一块纯绿色。"
    raw = {"image_type": "emoji", "description": description, "is_registered": registered}
    item = replace(
        _imported(digest, "1"),
        description=description,
        original=json.dumps(raw),
        is_registered=registered,
    )
    assert store.import_records([item]) == (1, 1)
    assert store.collect(data).digest == digest
    return item


@pytest.mark.parametrize("registered", [False, True])
def test_repeat_publication_adds_labels_once_without_changing_use_or_permission(
    tmp_path: Path, registered: bool
) -> None:
    store = _store(tmp_path)
    item = _published_sticker(store, registered=registered)
    digest = item.digest
    assert digest
    if registered:
        store.record_use(digest)
        assert store.write_vector(
            digest, "tag", "content", "space", (1.0,), expected_text=item.description
        )
        assert store.write_vector(digest, "image", "", "space", (1.0,))
    before = store.catalog_entry(f"asset:{digest}")
    assert before and before.use_count == 3 + int(registered)
    tags = EmojiTags(emotion=("开心",), content=("绿色", "方块"))
    assert store.import_records([item]) == (0, 0)
    assert store.fill_imported_tags([(item, tags), (item, tags)]) == 1
    assert store.fill_imported_tags([(item, EmojiTags(content=("重复修改",)))]) == 0
    assert store.catalog_entry(before.entry_key) == replace(
        before,
        tags=(*tags.emotion, *tags.content),
        emotion_tags=tags.emotion,
        content_tags=tags.content,
    )
    assert (store.read_sendable(digest) is not None) == registered
    assert store.read_incoming_catalog_match(digest, exact=True) == (item.description, tags)
    if registered:
        assert store.read_vector(digest, "tag", "content", "space") is None
        assert store.read_vector(digest, "image", "", "space") == (1.0,)


@pytest.mark.parametrize(
    "change",
    [
        "source",
        "original",
        "description",
        "partial",
        "tags",
        "cleared",
        "banned",
        "removed",
        "rejected",
    ],
)
def test_imported_labels_recheck_source_and_late_catalog_edits(tmp_path: Path, change: str) -> None:
    store = _store(tmp_path)
    item = _published_sticker(store, registered=False)
    digest = item.digest
    assert digest
    key = f"asset:{digest}"
    if change == "source":
        item = replace(item, source=replace(item.source, instance="different"))
    elif change == "original":
        item = replace(item, original='{"image_type":"emoji","description":"other"}')
    elif change == "description":
        assert store.update_catalog(digest, description="人工修改")
    elif change == "partial":
        assert store.fill_missing_tags(digest, EmojiTags(emotion=("欢喜",)))
    elif change in {"tags", "cleared"}:
        assert store.update_catalog(digest, tags=("保留",))
        if change == "cleared":
            assert store.update_catalog(digest, tags=())
    elif change == "banned":
        assert store.update_catalog(digest, is_banned=True)
    elif change == "removed":
        assert store.set_removed([key], True)
    else:
        assert store.review_catalog(digest, "rejected")
    before = store.catalog_entry(key, removed=change == "removed")
    assert before
    assert store.fill_imported_tags([(item, EmojiTags(content=("绿色",)))]) == 0
    assert store.catalog_entry(key, removed=change == "removed") == before
