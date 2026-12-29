"""Offline D520 receipt identity, lifecycle and migration checks."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from alembic import command

from aureus.common import AureusPaths, ManualClock
from aureus.core import migrations
from aureus.core.portability import export_data, import_data
from aureus.core.schema_matching import normalize_sql
from aureus.heartbeat import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
    inbox_store,
)
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.perception import FORWARD_UNAVAILABLE, qq_message_text
from aureus.timeline.platform_history import LegacyPlatformHistory

NOW = datetime(2026, 12, 26, tzinfo=UTC)
PREVIOUS = "0039_history_jobs"
REVISION = "0040_sent_media"
DIGEST = "abc1" * 16
GROUP = VisibilityScope.GROUP
ROUTE = MessageRoute("100", "group", "200", "91")


def _receipt(identifier: str = "91") -> Perception:
    return Perception(
        "qq",
        "100",
        "[图片]",
        GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=replace(ROUTE, message_id=identifier),
        components=(MessageComponent("at", 0), MessageComponent("image", 1)),
    )


def _original(store: InboxStore) -> InboxMessage:
    row = store.add(
        replace(
            _receipt("90"),
            sender_id="300",
            attachments=(
                MediaReference("image", "first", True),
                MediaReference("image", "第二张.png"),
            ),
            components=(
                MessageComponent("image", 0, attachment_index=0),
                MessageComponent("image", 1, attachment_index=1),
            ),
        )
    )
    assert row is not None
    return row


def _definitions(path: Path) -> dict[str, str]:
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        return {
            name: normalize_sql(sql)
            for name, sql in db.execute(
                "SELECT name,sql FROM sqlite_master "
                "WHERE name LIKE '%inbox_sent_media%' AND sql IS NOT NULL"
            )
        }


def test_upgrade_fresh_standalone_parity_and_backup(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "previous")
    paths.data_dir.mkdir(parents=True)
    migrations._upgrade_database(paths.database_file, PREVIOUS)
    assert not _definitions(paths.database_file)
    with closing(sqlite3.connect(paths.database_file)) as db, db:
        db.execute(
            "INSERT INTO inbox_conversations VALUES(1,'qq','100','group','200','','room',NULL,NULL)"
        )
        db.execute(
            """INSERT INTO inbox_messages
            (id,conversation_id,message_id,sender_id,sender_name,content,visibility,trust,
             mentioned,timestamp,direction)
            VALUES(1,1,'91','100','bot','[表情]','group','verified_contact',0,?,'outgoing')""",
            (NOW.isoformat(),),
        )
    clock = ManualClock(NOW)
    result = migrations.prepare_database(paths, clock)
    assert result.from_version == PREVIOUS and result.to_version == migrations.target_version()
    assert result.backup_path and not _definitions(result.backup_path)
    expected = _definitions(paths.database_file)
    assert "inbox_sent_media" in expected
    fresh = AureusPaths(tmp_path / "fresh")
    assert migrations.prepare_database(fresh, clock).fresh
    assert _definitions(fresh.database_file) == expected
    standalone = tmp_path / "standalone.db"
    for _ in range(2):
        InboxStore(standalone, clock)
        assert _definitions(standalone) == expected
    store = InboxStore(paths.database_file, clock)
    row = store.get_message_by_id(1)
    assert row and row.perception.content == "[表情]" and not store.sent_media_for([row])


@pytest.mark.parametrize(
    "definition",
    [
        "CREATE TABLE inbox_sent_media(message_id INTEGER)",
        "CREATE VIEW inbox_sent_media AS SELECT 1",
        "CREATE TRIGGER inbox_sent_media_changed AFTER INSERT ON inbox_messages "
        "BEGIN SELECT 1; END",
    ],
)
def test_mismatched_definition_rejected_without_changing_database(
    tmp_path: Path, definition: str
) -> None:
    paths = AureusPaths(tmp_path / "previous")
    paths.data_dir.mkdir(parents=True)
    migrations._upgrade_database(paths.database_file, PREVIOUS)
    with closing(sqlite3.connect(paths.database_file)) as db, db:
        db.execute(definition)
    before = _definitions(paths.database_file)
    with pytest.raises(ValueError, match="inbox_sent_media"):
        InboxStore(paths.database_file, ManualClock(NOW))
    with pytest.raises(migrations.MigrationError) as failure:
        migrations.prepare_database(paths, ManualClock(NOW))
    assert "inbox_sent_media" in str(failure.value.__cause__)
    assert migrations.current_version(paths) == PREVIOUS
    assert _definitions(paths.database_file) == before


def test_downgrade_guard_and_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, restored = AureusPaths(tmp_path / "source"), AureusPaths(tmp_path / "restored")
    clock = ManualClock(NOW)
    monkeypatch.setenv("AUREUS_DB_PATH", str(source.database_file))
    source.ensure_directories()
    config = migrations._alembic_config()
    command.upgrade(config, PREVIOUS)
    store = InboxStore(source.database_file, clock)
    original = _original(store)
    media = inbox_store.SentMedia(1, "resend", DIGEST, original.id, "第二张.png", 1)
    sent = store.add_delivered(_receipt(), sender_name="bot", sent_media=(media,))
    assert sent is not None
    # A previous standalone open may already have installed the complete definition.
    command.upgrade(config, REVISION)
    before = _definitions(source.database_file)
    with pytest.raises(ValueError, match="媒体"):
        command.downgrade(config, PREVIOUS)
    assert migrations.current_version(source) == REVISION
    assert _definitions(source.database_file) == before
    result = export_data(source, tmp_path / "sent.zip", clock)
    import_data(restored, result.archive, clock)
    for _ in range(2):
        reopened = InboxStore(restored.database_file, clock)
        assert reopened.sent_media_for([sent]) == {sent.id: (media,)}
        assert _definitions(restored.database_file) == before
    store.mark_recalled(sent.conversation, "91")
    command.downgrade(config, PREVIOUS)
    assert not _definitions(source.database_file)
    command.upgrade(config, REVISION)
    assert _definitions(source.database_file) == before
    assert not store.sent_media_for([sent])


def test_offline_downgrade_cannot_emit_unchecked_drop() -> None:
    config = migrations._alembic_config()
    config.set_main_option("sqlalchemy.url", "sqlite://")
    output = StringIO()
    config.output_buffer = output
    with pytest.raises(ValueError, match="离线"):
        command.downgrade(config, f"{REVISION}:{PREVIOUS}", sql=True)
    assert "DROP " not in output.getvalue()


@pytest.mark.parametrize("nested", [False, True])
def test_forward_slots_block_downgrade_but_literal_text_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nested: bool
) -> None:
    paths = AureusPaths(tmp_path)
    clock = ManualClock(NOW)
    migrations.prepare_database(paths, clock)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    original = _original(InboxStore(paths.database_file, clock))
    card: dict[str, Any] = {"kind": "forward", "position": 0}
    slot = {"start": 0, "end": 4, "attachment_index": 0}
    if nested:
        card["forward_children"] = [{"text": "[图片]", "media_slots": [slot]}]
    else:
        card["forward_media_slots"] = [slot]
    with closing(sqlite3.connect(paths.database_file)) as db, db:
        db.execute(
            "UPDATE inbox_messages SET components=? WHERE id=?", (json.dumps([card]), original.id)
        )
    with pytest.raises(ValueError, match="媒体"):
        command.downgrade(migrations._alembic_config(), PREVIOUS)
    assert migrations.current_version(paths) == migrations.target_version()
    text = {"kind": "text", "position": 0, "text": json.dumps(card)}
    with closing(sqlite3.connect(paths.database_file)) as db, db:
        db.execute(
            "UPDATE inbox_messages SET components=? WHERE id=?", (json.dumps([text]), original.id)
        )
    command.downgrade(migrations._alembic_config(), PREVIOUS)


@pytest.mark.parametrize("source", ["vlm_direct", "vlm_exact"])
def test_new_note_blocks_downgrade_without_sent_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    paths = AureusPaths(tmp_path)
    clock = ManualClock(NOW)
    migrations.prepare_database(paths, clock)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    original = _original(InboxStore(paths.database_file, clock))
    with closing(sqlite3.connect(paths.database_file)) as db, db:
        db.execute(
            "UPDATE inbox_messages SET image_notes=? WHERE id=?",
            (json.dumps({"1": [source, "scene"]}), original.id),
        )
    with pytest.raises(ValueError, match="媒体"):
        command.downgrade(migrations._alembic_config(), PREVIOUS)
    assert migrations.current_version(paths) == migrations.target_version()
    with closing(sqlite3.connect(paths.database_file)) as db, db:
        db.execute(
            "UPDATE inbox_messages SET image_notes=? WHERE id=?",
            (json.dumps({"1": ["vlm", source]}), original.id),
        )
    command.downgrade(migrations._alembic_config(), PREVIOUS)


@pytest.mark.parametrize(
    "invalid",
    [
        {"component_position": -1},
        {"component_position": True},
        {"digest": DIGEST.upper()},
        {"digest": "a" * 63},
        {"kind": "other"},
        {"source_position": 2},
        {"kind": "resend"},
        {"source_file_id": "file"},
        {"asset_name": "a.png"},
        {"kind": "asset"},
        {"kind": "asset", "asset_name": "../name.png"},
        {"kind": "asset", "asset_name": "note.txt"},
        {"kind": "asset", "asset_name": "C:\\a.png"},
        {"source_inbox_id": 0, "source_file_id": "file", "source_position": 1},
        {"source_inbox_id": 1, "source_file_id": "file", "source_position": False},
        {"source_inbox_id": 1, "source_file_id": "base64://aa", "source_position": 0},
        {"source_inbox_id": 1, "source_file_id": "https://invalid", "source_position": 0},
    ],
)
def test_reject_malformed_identity_before_delivery(invalid: dict[str, Any]) -> None:
    valid = inbox_store.SentMedia(1, "sticker", DIGEST)
    with pytest.raises(ValueError):
        replace(valid, **invalid)


def test_check_constraints_and_foreign_keys(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    original = _original(store)
    sent = store.add_delivered(_receipt(), sender_name="bot")
    assert sent
    with closing(sqlite3.connect(store.database_path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        sql = """INSERT INTO inbox_sent_media
            (message_id,component_position,kind,digest,source_inbox_id,source_file_id,
             source_position,asset_name) VALUES(?,?,?,?,?,?,?,?)"""
        valid = (sent.id, 1, "resend", DIGEST, original.id, "第二张.png", 1, None)
        for column, value in (
            (0, 90),
            (1, -1),
            (1, 1.5),
            (2, "other"),
            (3, "x" * 64),
            (3, DIGEST.upper()),
            (3, "0"),
            (4, None),
            (4, 82),
            (5, None),
            (5, ""),
            (5, "base64://a"),
            (6, -1),
            (6, None),
            (7, "extra"),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql, (*valid[:column], value, *valid[column + 1 :]))
        for name in (None, "", "../test.png", "D:\\test.png", "https://test.png"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql, (sent.id, 1, "asset", DIGEST, None, None, None, name))
        db.execute(sql, valid)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql, valid)
        db.execute("DELETE FROM inbox_messages WHERE id=?", (original.id,))
        assert not db.execute("SELECT 1 FROM inbox_sent_media").fetchall()
        assert db.execute("SELECT id FROM inbox_messages").fetchall() == [(sent.id,)]
        db.execute(sql, (sent.id, 1, "sticker", DIGEST, None, None, None, None))
        db.execute("DELETE FROM inbox_messages WHERE id=?", (sent.id,))
        assert not db.execute("SELECT 1 FROM inbox_sent_media").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_batch_order_duplicate_receipt_and_stale_owner(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    source = _original(store)
    sticker = inbox_store.SentMedia(1, "sticker", DIGEST, source.id, "first", 0)
    asset = inbox_store.SentMedia(3, "asset", DIGEST, asset_name="素材 (2).png")
    receipt = replace(
        _receipt(),
        components=(
            *_receipt().components,
            MessageComponent("text", 2, text="caption"),
            MessageComponent("image", 3),
        ),
    )
    sent = store.add_delivered(receipt, sender_name="bot", sent_media=(asset, sticker))
    assert sent
    duplicate = store.add_delivered(
        receipt, sender_name="bot", sent_media=(replace(sticker, digest="0" * 64),)
    )
    assert duplicate is None
    other = store.add_delivered(
        replace(_receipt(), route=replace(ROUTE, recipient_id="201")),
        sender_name="bot",
        sent_media=(
            replace(sticker, source_inbox_id=None, source_file_id=None, source_position=None),
        ),
    )
    assert other
    assert store.sent_media_for([source, other, sent]) == {
        sent.id: (sticker, asset),
        other.id: (inbox_store.SentMedia(1, "sticker", DIGEST),),
    }
    assert not store.sent_media_for([replace(sent, conversation=other.conversation)])
    assert not store.sent_media_for([replace(sent, perception=replace(receipt, sender_id="300"))])
    assert not store.sent_media_for(
        [replace(sent, perception=replace(receipt, route=replace(ROUTE, message_id="92")))]
    )
    store.mark_recalled(sent.conversation, "91")
    assert store.get_message_by_id(other.id)
    assert not store.sent_media_for([sent])


def test_reject_mismatched_links_atomically(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    source = _original(store)
    valid = inbox_store.SentMedia(1, "resend", DIGEST, source.id, "第二张.png", 1)
    for receipt, links in (
        (replace(_receipt(), sender_id="300"), (valid,)),
        (replace(_receipt(), channel="other"), (valid,)),
        (replace(_receipt(), visibility=VisibilityScope.PRIVATE), (valid,)),
        (replace(_receipt(), route=replace(ROUTE, recipient_id="201")), (valid,)),
        (replace(_receipt(), route=replace(ROUTE, message_id="")), (valid,)),
        (_receipt(), (replace(valid, component_position=0),)),
        (_receipt(), (replace(valid, component_position=2),)),
        (_receipt(), (replace(valid, source_inbox_id=100),)),
        (_receipt(), (replace(valid, source_file_id="changed"),)),
        (_receipt(), (replace(valid, source_file_id="first", source_position=0),)),
        (_receipt(), (replace(valid, source_position=0),)),
        (_receipt(), (valid, valid)),
    ):
        with pytest.raises(ValueError, match="媒体"):
            store.add_delivered(receipt, sender_name="bot", sent_media=links)
        assert store.message_high_water() == store.committed_message_id() == source.id
    store.mark_recalled(source.conversation, "90")
    with pytest.raises(ValueError, match="媒体"):
        store.add_delivered(_receipt(), sender_name="bot", sent_media=(valid,))
    assert store.find_platform_message(source.conversation, "91") is None


@pytest.mark.parametrize(
    "change", ["recalled", "sender", "file", "direction", "owner", "content", "components", "trust"]
)
def test_identity_changes_invalidate_link_only(tmp_path: Path, change: str) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    source = _original(store)
    media = inbox_store.SentMedia(1, "resend", DIGEST, source.id, "第二张.png", 1)
    sent = store.add_delivered(_receipt(), sender_name="bot", sent_media=(media,))
    assert sent
    assert store.sent_media_for([sent]) == {sent.id: (media,)}
    if change == "recalled":
        store.mark_recalled(source.conversation, "90")
    else:
        with closing(sqlite3.connect(store.database_path)) as db, db:
            if change == "sender":
                db.execute("UPDATE inbox_messages SET sender_id='400' WHERE id=?", (source.id,))
            elif change == "content":
                db.execute("UPDATE inbox_messages SET content='edited' WHERE id=?", (source.id,))
            elif change == "components":
                db.execute("UPDATE inbox_messages SET components='[]' WHERE id=?", (source.id,))
            elif change == "trust":
                db.execute("UPDATE inbox_messages SET trust='unverified' WHERE id=?", (source.id,))
            elif change == "file":
                db.execute(
                    """UPDATE inbox_messages SET attachments=json_set(attachments,
                              '$[1][1]','replacement') WHERE id=?""",
                    (source.id,),
                )
            elif change == "direction":
                db.execute(
                    "UPDATE inbox_messages SET direction='archived' WHERE id=?", (source.id,)
                )
            else:
                db.execute("UPDATE inbox_messages SET components='[]' WHERE id=?", (sent.id,))
    assert store.get_message_by_id(sent.id)
    store = InboxStore(store.database_path, ManualClock(NOW))
    assert not store.sent_media_for([sent])
    with closing(sqlite3.connect(store.database_path)) as db:
        assert not db.execute("SELECT 1 FROM inbox_sent_media").fetchall()


@pytest.mark.parametrize("change", ["sender_id", "content"])
def test_original_changed_before_receipt_is_rejected(tmp_path: Path, change: str) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    source = _original(store)
    media = inbox_store.SentMedia(1, "resend", DIGEST, source.id, "第二张.png", 1)
    with closing(sqlite3.connect(store.database_path)) as db, db:
        db.execute(f"UPDATE inbox_messages SET {change}='changed' WHERE id=?", (source.id,))
    with pytest.raises(ValueError, match="媒体"):
        store.add_delivered(_receipt(), sender_name="bot", sent_media=(media,), media_source=source)
    assert store.committed_message_id() == store.message_high_water() == source.id


@pytest.mark.parametrize("edit", [False, True])
def test_forward_expansion_keeps_only_verified_original(tmp_path: Path, edit: bool) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    text = MessageComponent("text", 0, text="sample")
    direct = MessageComponent("image", 1, attachment_index=0)
    forward = MessageComponent("forward", 2, text=FORWARD_UNAVAILABLE, forward_id="card")
    parts = (text, direct, forward)
    source = store.add(
        replace(
            _receipt("90"),
            sender_id="300",
            content=qq_message_text(parts),
            components=parts,
            attachments=(MediaReference("image", "file"),),
        )
    )
    assert source
    media = inbox_store.SentMedia(1, "resend", DIGEST, source.id, "file", 0)
    sent = store.add_delivered(
        _receipt(), sender_name="bot", sent_media=(media,), media_source=source
    )
    assert sent
    expanded = (
        replace(text, text="edited") if edit else text,
        direct,
        replace(forward, text="expanded", forward_preview="preview", attachment_indices=(1,)),
    )
    updated = replace(
        source.perception,
        components=expanded,
        content=qq_message_text(expanded),
        attachments=(
            *source.perception.attachments,
            MediaReference("image", "quoted", forward_sender="speaker"),
        ),
    )
    assert store.enrich_forwards(source, updated, current=lambda: True)
    assert not store.enrich_forwards(source, updated, current=lambda: True)
    assert store.sent_media_for([sent]) == ({} if edit else {sent.id: (media,)})
    if not edit:
        with closing(sqlite3.connect(store.database_path)) as db, db:
            db.execute("UPDATE inbox_messages SET sender_nickname='new' WHERE id=?", (source.id,))
        assert store.sent_media_for([sent]) == {sent.id: (media,)}
        assert store.add_delivered(
            _receipt("92"), sender_name="bot", sent_media=(media,), media_source=source
        )


def test_retention_clears_source_without_removing_later_receipt(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    clock = ManualClock(NOW)
    migrations.prepare_database(paths, clock)
    store = InboxStore(paths.database_file, clock)
    source = _original(store)
    store.mark_read([source.id])
    clock.advance(timedelta(days=1))
    media = inbox_store.SentMedia(1, "sticker", DIGEST, source.id, "first", 0)
    sent = store.add_delivered(_receipt(), sender_name="bot", sent_media=(media,))
    assert sent
    retention = HistoryRetention(store, LegacyPlatformHistory(store.database_path), clock, None)
    preview = retention.preview(source.conversation, GROUP, clock.now().date())
    assert preview and preview.originals == 1
    retention.publish(preview)
    assert retention.confirm(preview, lambda: True) == "completed"
    assert not store.get_message_by_id(source.id)
    assert store.get_message_by_id(sent.id) == sent
    assert not store.sent_media_for([sent])
    assert store.add(source.perception) is None
    newer = store.add(_receipt("92"))
    assert newer and newer.id > sent.id
    with closing(sqlite3.connect(paths.database_file)) as db:
        assert not db.execute("SELECT 1 FROM inbox_sent_media").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
