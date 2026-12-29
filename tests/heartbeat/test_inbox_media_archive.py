from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from aureus.common.clock import ManualClock
from aureus.common.sqlite import open_connection
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import (
    MediaReference,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"payload"


def _row(tmp_path: Path):
    clock = ManualClock(datetime(2026, 12, 11, tzinfo=UTC))
    store = InboxStore(tmp_path / "inbox.db", clock)
    attachment = MediaReference("image", "remote-1")
    perception = Perception(
        "qq",
        "u1",
        "图",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "private", "u1", "m1"),
        attachments=(attachment,),
    )
    row = store.add(perception, sender_name="u1", conversation_name="u1")
    assert row is not None
    return clock, store, row, attachment


def test_archive_round_trip_and_deduplicates(tmp_path: Path) -> None:
    clock, _, row, attachment = _row(tmp_path)
    archive = InboxMediaArchive(
        tmp_path / "inbox.db",
        tmp_path / "media",
        clock,
        max_bytes=100,
        total_bytes=1000,
        retention_days=30,
    )
    archive.save(row, attachment, PNG, "image/png")
    assert archive.read(row, attachment) == (PNG, "image/png")
    assert len(list((tmp_path / "media").iterdir())) == 1


def test_archive_rejects_corruption_and_keeps_reference(tmp_path: Path) -> None:
    clock, _, row, attachment = _row(tmp_path)
    archive = InboxMediaArchive(
        tmp_path / "inbox.db",
        tmp_path / "media",
        clock,
        max_bytes=100,
        total_bytes=1000,
        retention_days=30,
    )
    archive.save(row, attachment, PNG, "image/png")
    next((tmp_path / "media").iterdir()).write_bytes(b"broken")
    assert archive.read(row, attachment) is None
    with (tmp_path / "inbox.db").open("rb"):
        pass


def test_archive_cleanup_preserves_live_and_removes_unlinked(tmp_path: Path) -> None:
    clock, store, row, attachment = _row(tmp_path)
    archive = InboxMediaArchive(
        tmp_path / "inbox.db",
        tmp_path / "media",
        clock,
        max_bytes=100,
        total_bytes=1000,
        retention_days=1,
    )
    archive.save(row, attachment, PNG, "image/png")
    clock.advance(timedelta(days=2))
    archive.cleanup()
    assert archive.read(row, attachment) == (PNG, "image/png")
    store.mark_recalled(row.conversation, "m1")
    archive.cleanup()
    assert not list((tmp_path / "media").iterdir())


def _add_message(store: InboxStore, message_id: str):
    attachment = MediaReference("image", f"remote-{message_id}")
    perception = Perception(
        "qq",
        "u1",
        "图",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "private", "u1", message_id),
        attachments=(attachment,),
    )
    row = store.add(perception, sender_name="u1", conversation_name="u1")
    assert row is not None
    return row, attachment


def test_archive_evicts_unlinked_then_oldest_linked_when_total_limit_reached(
    tmp_path: Path,
) -> None:
    clock = ManualClock(datetime(2026, 12, 11, tzinfo=UTC))
    database = tmp_path / "inbox.db"
    media_dir = tmp_path / "media"
    store = InboxStore(database, clock)
    img1 = b"\x89PNG\r\n\x1a\n" + b"aaaa"  # 12 bytes
    img2 = b"\x89PNG\r\n\x1a\n" + b"bbbb"  # 12 bytes
    img3 = b"\x89PNG\r\n\x1a\n" + b"cccc"  # 12 bytes
    img4 = b"\x89PNG\r\n\x1a\n" + b"dddd"  # 12 bytes
    archive = InboxMediaArchive(
        database,
        media_dir,
        clock,
        max_bytes=100,
        total_bytes=24,
        retention_days=30,
    )
    row1, att1 = _add_message(store, "m1")
    row2, att2 = _add_message(store, "m2")
    archive.save(row1, att1, img1, "image/png")
    clock.advance(timedelta(minutes=1))
    archive.save(row2, att2, img2, "image/png")

    # Recalling m1 unlinks img1; saving img3 should evict unlinked img1 first and keep img2.
    store.mark_recalled(row1.conversation, "m1")
    clock.advance(timedelta(minutes=1))
    row3, att3 = _add_message(store, "m3")
    archive.save(row3, att3, img3, "image/png")

    digest1 = sha256(img1).hexdigest()
    digest2 = sha256(img2).hexdigest()
    digest3 = sha256(img3).hexdigest()
    assert not (media_dir / digest1).exists()
    assert (media_dir / digest2).exists()
    assert (media_dir / digest3).exists()
    assert archive.read(row2, att2) == (img2, "image/png")
    assert archive.read(row3, att3) == (img3, "image/png")

    # Both img2 and img3 are linked; saving img4 should evict oldest linked img2.
    clock.advance(timedelta(minutes=1))
    row4, att4 = _add_message(store, "m4")
    archive.save(row4, att4, img4, "image/png")

    digest4 = sha256(img4).hexdigest()
    assert not (media_dir / digest2).exists()
    assert (media_dir / digest3).exists()
    assert (media_dir / digest4).exists()
    assert archive.read(row2, att2) is None
    assert archive.read(row3, att3) == (img3, "image/png")
    assert archive.read(row4, att4) == (img4, "image/png")
    with open_connection(database) as connection:
        row = connection.execute(
            "SELECT available FROM inbox_media_assets WHERE digest=?", (digest2,)
        ).fetchone()
        link = connection.execute(
            "SELECT digest FROM inbox_media_links WHERE message_id=?", (row2.id,)
        ).fetchone()
    assert row is not None and row[0] == 0
    assert link is not None and link[0] == digest2


def test_archive_rejects_single_image_larger_than_total_limit_without_evicting(
    tmp_path: Path,
) -> None:
    clock, store, row, attachment = _row(tmp_path)
    media_dir = tmp_path / "media"
    archive = InboxMediaArchive(
        tmp_path / "inbox.db",
        media_dir,
        clock,
        max_bytes=100,
        total_bytes=20,
        retention_days=30,
    )
    archive.save(row, attachment, PNG, "image/png")
    oversized = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    other, other_attachment = _add_message(store, "large")
    with pytest.raises(OSError) as exc_info:
        archive.save(other, other_attachment, oversized, "image/png")
    assert exc_info.value.errno == 28
    with pytest.raises(ValueError, match="原件不一致"):
        archive.save(row, attachment, PNG + b"x", "image/png")
    assert archive.read(row, attachment) == (PNG, "image/png")


def test_archive_runs_periodic_cleanup_during_save(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 11, tzinfo=UTC))
    database = tmp_path / "inbox.db"
    media_dir = tmp_path / "media"
    store = InboxStore(database, clock)
    archive = InboxMediaArchive(
        database,
        media_dir,
        clock,
        max_bytes=100,
        total_bytes=1000,
        retention_days=1,
    )
    row1, att1 = _add_message(store, "m1")
    archive.save(row1, att1, PNG, "image/png")
    store.mark_recalled(row1.conversation, "m1")

    clock.advance(timedelta(days=2))
    row2, att2 = _add_message(store, "m2")
    img2 = b"\x89PNG\r\n\x1a\n" + b"fresh"
    archive.save(row2, att2, img2, "image/png")

    assert not (media_dir / sha256(PNG).hexdigest()).exists()
    assert (media_dir / sha256(img2).hexdigest()).exists()
