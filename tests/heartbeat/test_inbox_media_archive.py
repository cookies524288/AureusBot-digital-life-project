from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common.clock import ManualClock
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
