"""3.278 T2. Bind only verified original positions and confirmed sends."""

import json
import sqlite3
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from aureus.channels.qq_inbound import apply_forward_data
from aureus.common import ManualClock
from aureus.common.image_memory_schema import open_image_memory
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.image_memory_source import ImageMemorySource, caption_visible
from aureus.heartbeat.image_positions import image_positions
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore, SentMedia
from aureus.heartbeat.memory_summary_source import platform_material
from aureus.heartbeat.perception import (
    FORWARD_UNAVAILABLE,
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from aureus.memory.emoji import EmojiStore
from aureus.memory.image_occurrences import get_occurrence, record_occurrence
from aureus.memory.summary_protocol import source_revision
from tests.heartbeat.image_memory_cases import ASKED, OBSERVED, pixels

_PHOTO = MediaReference("image", "photo.png")
_STICKER = MediaReference("image", "sticker.png", True)
_GROUP = MessageRoute("100", "group", "300", "original")
_PRIVATE = MessageRoute("100", "private", "200", "original")
_DATA = pixels("original")
_DIGEST = sha256(_DATA).hexdigest()


def message(*attachments: MediaReference, route: MessageRoute = _GROUP) -> Perception:
    return Perception(
        "qq",
        "200",
        "之前的照片",
        VisibilityScope.GROUP if route.kind == "group" else VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_CONTACT,
        route=route,
        source_timestamp=int(OBSERVED.timestamp()),
        attachments=attachments,
        components=(
            MessageComponent("text", 0, text="之前的照片"),
            *(
                MessageComponent("image", i + 1, attachment_index=i)
                for i in range(len(attachments))
            ),
        ),
    )


@pytest.fixture
def store(tmp_path: Path) -> InboxStore:
    return InboxStore(tmp_path / "test.db", ManualClock(ASKED))


def save(store: InboxStore, source: Perception) -> InboxMessage:
    row = store.add(source)
    assert row is not None
    return row


def test_confirmed_media_bindings(store: InboxStore, tmp_path: Path) -> None:
    files = InboxMediaFiles(tmp_path / "images", 4096)
    archive = InboxMediaArchive(
        store.db_path,
        files.directory,
        ManualClock(ASKED),
        max_bytes=files.max_bytes,
        total_bytes=8192,
        retention_days=30,
    )
    assets = ApprovedAssets(tmp_path / "approved")
    image = assets.root / "100" / "group" / "300" / "asset.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(_DATA)
    reader = ImageMemorySource(store, lambda _: True, lambda _: True, files=files, assets=assets)
    original = save(store, message(_PHOTO, _PHOTO))
    archive.save(original, _PHOTO, _DATA, "image/png")
    receipt = replace(
        message(),
        sender_id="100",
        route=replace(_GROUP, message_id="receipt"),
        components=(
            MessageComponent("reply", 0, target_message_id="trigger"),
            MessageComponent("at", 1, target_account_id="200"),
            MessageComponent("image", 2),
            MessageComponent("image", 3),
        ),
    )
    sent = store.add_delivered(
        receipt,
        sender_name="助手",
        media_source=original,
        sent_media=(
            SentMedia(2, "resend", _DIGEST, original.id, _PHOTO.file_id, 1),
            SentMedia(3, "asset", _DIGEST, asset_name="asset.png"),
        ),
    )
    assert sent and store.add_delivered(receipt, sender_name="助手") is None
    assert reader.capture(sent, 1, "segment") is None
    assert reader.capture(sent, 2, "attachment") is None
    assert reader.capture(sent, True, "segment") is None
    first, second, resend, asset = reader.capture_many([original, sent])
    assert resend.origin == asset.origin == "sent"
    assert resend.speaker_id == asset.speaker_id == "100"
    assert resend.location.path == "2" and asset.location.path == "3"
    assert json.loads(resend.attachment_id) == ["resend", original.id, 1, "photo.png", None]
    assert json.loads(asset.attachment_id)[-1] == "asset.png"
    assert first.digest == second.digest == resend.digest == asset.digest == _DIGEST
    assert first.location != second.location
    assert reader.current_many([resend, asset], "original") == {resend, asset}
    assert not reader.current(resend, "delivery")
    other = store.add_delivered(
        replace(receipt, route=replace(_GROUP, message_id="legacy")), sender_name="助手"
    )
    assert other and not reader.capture_many([other])
    image.write_bytes(pixels("replaced"))
    assert reader.current(asset, "recall") and not reader.current(asset, "original")
    files.path(_DIGEST).unlink()
    assert reader.current(resend, "recall") and not reader.current(resend, "original")
    store.mark_recalled(original.conversation, "original")
    assert reader.current_many([first, second, resend, asset], "recall") == {asset}


def test_occurrence_revision_and_transaction(store: InboxStore, tmp_path: Path) -> None:
    reader = ImageMemorySource(store, lambda _: True, lambda _: True)
    row = save(store, message(_PHOTO, _PHOTO))
    private = save(store, message(_PHOTO, route=_PRIVATE))
    first, second, other = reader.capture_many([row, private])
    assert not first.digest and not second.digest
    assert (
        first.source_revision == second.source_revision == source_revision(platform_material(row))
    )
    assert first.observed_at == OBSERVED and first.speaker_id == "200"
    assert (
        first.message_id == other.message_id
        and first.location.owner_key != other.location.owner_key
    )
    assert not caption_visible(other, row.conversation, VisibilityScope.GROUP)
    assert caption_visible(first, private.conversation, VisibilityScope.USER_ONLY)
    with store.write_tx("test.bind") as conn:
        open_image_memory(conn)
        pending = record_occurrence(conn, first, ASKED)
        sibling = record_occurrence(conn, second, ASKED)
        assert pending.id != sibling.id
        assert reader.current(first, "learning", connection=conn)
        with pytest.raises(ValueError, match="文件核验"):
            reader.current(first, "original", connection=conn)
    archive = InboxMediaArchive(
        store.db_path,
        tmp_path / "archive",
        ManualClock(ASKED),
        max_bytes=4096,
        total_bytes=8192,
        retention_days=30,
    )
    archive.save(row, _PHOTO, _DATA, "image/png")
    assert store.save_image_note(row.id, row.perception, 0, InboxImageNote("vlm_direct", "画面"))
    with store.write_tx("test.refresh") as conn:
        conn.execute("UPDATE inbox_messages SET sender_nickname='新昵称' WHERE id=?", (row.id,))
        refreshed = reader.capture(row, 0, "attachment", connection=conn)
        assert refreshed is not None and refreshed == replace(first, digest=_DIGEST)
        active = record_occurrence(conn, refreshed, ASKED)
        assert active.id == pending.id and active.revision > pending.revision
        assert reader.current(first, "learning", connection=conn)
    with pytest.raises(RuntimeError, match="rollback"), store.write_tx("test.edit") as conn:
        conn.execute("UPDATE inbox_messages SET content='changed' WHERE id=?", (row.id,))
        assert not reader.current(active.witness, "learning", connection=conn)
        assert reader.capture(row, 0, "attachment", connection=conn) is None
        raise RuntimeError("rollback")
    for _ in range(2):
        reopened = InboxStore(store.db_path, ManualClock(ASKED))
        with reopened.read_connection() as conn:
            assert get_occurrence(conn, active.id) == active
            assert ImageMemorySource(reopened, lambda _: True, lambda _: True).current(
                active.witness, "recall", connection=conn
            )
    with store.write_tx("test.edit") as conn:
        conn.execute(
            "UPDATE inbox_messages SET attachments=json_set(attachments, '$[0][1]', 'new.png') "
            "WHERE id=?",
            (row.id,),
        )
    assert not reader.current(active.witness, "recall")
    assert not reader.capture_many([row])


def test_exact_sticker_identity_and_permissions(store: InboxStore, tmp_path: Path) -> None:
    catalog = EmojiStore(store.db_path, tmp_path / "emoji", ManualClock(ASKED))
    catalog.open()
    digest, _ = catalog.upload(_DATA, registration_description="小猫鼓掌")
    row = save(store, message(_STICKER))
    assert store.save_image_note(row.id, row.perception, 0, InboxImageNote("emoji_catalog", digest))
    allowed = learning = True
    revision = "1"
    reader = ImageMemorySource(
        store,
        lambda _: allowed,
        lambda _: learning,
        delivers=lambda _: True,
        grant_revision=lambda *_: revision,
        emoji_store=catalog,
    )
    [pending] = reader.capture_many([row])
    assert pending.kind == "sticker" and pending.digest is None
    assert not reader.current(pending, "original")
    assert store.save_image_note(
        row.id, row.perception, 0, InboxImageNote("emoji_catalog", digest, exact_emoji=True)
    )
    [verified] = reader.capture_many([row])
    assert verified.digest == _DIGEST
    assert reader.current(verified, "original") and reader.current(verified, "delivery")
    learning = False
    assert not reader.capture_many([row]) and reader.current(verified, "recall")
    learning, revision = True, "2"
    assert not reader.current(verified, "learning")
    assert reader.current(verified, "recall")
    [renewed] = reader.capture_many([row])
    assert renewed.generation_key == verified.generation_key
    assert catalog.update_catalog(digest, is_banned=True)
    assert not reader.current(renewed, "delivery") and not reader.current(renewed, "original")
    assert reader.current(renewed, "recall")
    allowed = False
    assert not reader.current(renewed, "recall")
    assert not reader.capture_many([row], purpose="original")


def test_nested_positions_keep_parent_identity(store: InboxStore) -> None:
    reader = ImageMemorySource(store, lambda _: True, lambda _: True)
    card = MessageComponent("forward", 1, text=FORWARD_UNAVAILABLE, forward_id="outer")
    source = replace(
        message(_PHOTO),
        content=FORWARD_UNAVAILABLE,
        components=(MessageComponent("image", 0, attachment_index=0), card),
    )
    row = save(store, source)
    [direct] = reader.capture_many([row])
    picture = {"type": "image", "data": {"file": _PHOTO.file_id}}

    def forward(name: str) -> dict[str, object]:
        return {"type": "forward", "data": {"id": name}}

    outer = [{"name": "甲", "content": [picture, forward("child"), forward("another")]}]
    inner = [{"name": "乙", "content": [picture, picture]}]
    apply_forward_data(store, row, {"outer": outer}, lambda: True)
    assert reader.capture_many([row]) == (direct,)
    expanded = store.get_messages_by_ids([row.id])[row.id]
    apply_forward_data(store, expanded, {"child": inner}, lambda: True, (1, (1,)))
    current = store.get_messages_by_ids([row.id])[row.id]
    batch = reader.capture_many([current])
    assert len(batch) == 4
    assert batch[0] == direct
    assert [item.reported_speaker for item in batch] == [None, "甲", "乙", "乙"]
    assert all(item.speaker_id == "200" and item.origin == "forward" for item in batch[1:])
    assert [item.component_path for item in image_positions(current)] == [
        "0",
        "1.0",
        "1.0.0",
        "1.0.1",
    ]
    apply_forward_data(store, current, {"another": inner}, lambda: True, (1, (2,)))
    assert reader.current_many(batch, "recall") == set(batch)
    with store.write_tx("test.parent") as conn:
        conn.execute(
            "UPDATE inbox_messages SET components=json_set(components,'$[1].forward_id','changed') "
            "WHERE id=?",
            (row.id,),
        )
    assert not reader.current_many(batch[1:], "recall")
    with store.write_tx("test.ambiguous") as conn:
        conn.execute(
            "UPDATE inbox_messages SET components=json_insert(components,"
            "'$[1].attachment_indices[#]',2) WHERE id=?",
            (row.id,),
        )
    changed = store.get_messages_by_ids([row.id])[row.id]
    assert reader.capture(changed, 2, "attachment") is None
    assert reader.capture(changed, 3, "attachment") is not None


def test_unverified_and_broken_sources(store: InboxStore) -> None:
    reader = ImageMemorySource(store, lambda _: True, lambda _: True)
    bad = save(store, replace(message(_PHOTO), trust=TrustLevel.UNVERIFIED))
    assert not reader.capture_many([bad])
    row = save(store, message(_PHOTO, route=_PRIVATE))
    with store.write_tx("test.fault") as conn:
        conn.execute("DROP TABLE inbox_media_links")
        with pytest.raises(sqlite3.OperationalError, match="inbox_media_links"):
            reader.capture(row, 0, "attachment", connection=conn)
