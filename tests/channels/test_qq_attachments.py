"""QQAttachments 本地归档写失败时的故障隔离测试。"""

import errno
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from aureus.channels.qq_attachments import QQAttachments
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


class _FakeTransport:
    def __init__(self, image_bytes: bytes) -> None:
        self.socket: Any = object()
        self._image_bytes = image_bytes

    async def download_image(self, _socket: Any, _file_id: str) -> bytes:
        return self._image_bytes


class _FailingArchive:
    def __init__(self, error: Exception, on_save: Any = None) -> None:
        self._error = error
        self._on_save = on_save

    def read(self, _row: Any, _attachment: MediaReference) -> tuple[bytes, str] | None:
        return None

    def save(self, _row: Any, _attachment: MediaReference, _data: bytes, _mime: str) -> None:
        if self._on_save is not None:
            self._on_save()
        raise self._error


def _setup_inbox(tmp_path: Path) -> tuple[InboxStore, Perception, MediaReference]:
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
    return store, perception, attachment


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        OSError(errno.ENOSPC, "会话图片归档总量已达上限"),
        ValueError("会话图片超过单件上限或格式不符"),
    ],
)
async def test_read_returns_media_when_archive_save_fails(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    store, perception, attachment = _setup_inbox(tmp_path)
    attachments = QQAttachments(
        cast(Any, _FakeTransport(PNG)),
        cast(Any, object()),
        store,
        lambda _p: True,
        queue_limit=8,
    )
    attachments.archive = cast(InboxMediaArchive, _FailingArchive(error))

    with caplog.at_level(logging.WARNING, logger="aureus.channels.qq_attachments"):
        result = await attachments.read(perception, attachment)

    assert result == (PNG, "image/png")
    assert "QQ 会话图片归档失败，本次仍返回已下载原图" in caplog.text


@pytest.mark.asyncio
async def test_read_respects_authorization_when_archive_save_fails(tmp_path: Path) -> None:
    store, perception, attachment = _setup_inbox(tmp_path)
    authorized = True

    def revoke() -> None:
        nonlocal authorized
        authorized = False

    attachments = QQAttachments(
        cast(Any, _FakeTransport(PNG)),
        cast(Any, object()),
        store,
        lambda _perception: authorized,
        queue_limit=8,
    )
    attachments.archive = cast(
        InboxMediaArchive,
        _FailingArchive(OSError(errno.ENOSPC, "会话图片归档总量已达上限"), on_save=revoke),
    )

    result = await attachments.read(perception, attachment)
    assert result is None
