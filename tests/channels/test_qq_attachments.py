"""QQAttachments 本地归档写失败时的故障隔离测试。"""

import errno
import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

import pytest

from aureus.channels.qq_attachments import QQAttachments
from aureus.common.clock import ManualClock
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.perception import (
    MediaReference,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from aureus.organs import OrganRequest, OrganResponse
from tests.channels.test_native_chat_actions import png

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


@pytest.mark.asyncio
async def test_replaced_download_cannot_rebind_original_or_reach_reindex(tmp_path: Path) -> None:
    store, source, item = _setup_inbox(tmp_path)
    clock = ManualClock(datetime(2026, 12, 11, tzinfo=UTC))
    path = tmp_path / "inbox.db"
    directory = tmp_path / "media"
    archive = InboxMediaArchive(
        path, directory, clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )
    first = store.get_message_by_id(1)
    assert first is not None
    original = png("yellow")
    wrong = png("purple")
    archive.save(first, item, original, "image/png")
    assert store.save_image_note(first.id, source, 0, InboxImageNote("vlm_direct", "黄色"))
    old = directory / sha256(original).hexdigest()
    old.unlink()
    transport = _FakeTransport(wrong)
    attachments = QQAttachments(cast(Any, transport), cast(Any, object()), store, lambda _: True, 8)
    attachments.archive = archive
    assert await attachments.read(source, item) is None
    assert not (directory / sha256(wrong).hexdigest()).exists()
    calls: list[OrganRequest] = []

    async def embed(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse(
            request.organ_id, "", embeddings=((1.0,),), metadata={"embedding_space": "mock"}
        )

    index = InboxImageIndex(path, embed, lambda: True, clock=clock, spaces=lambda: ((1, "mock"),))
    assert await index.backfill_batch(store, attachments.read, lambda _: True, 1) == (False, False)
    transport._image_bytes = original
    assert await index.backfill_batch(store, attachments.read, lambda _: True, 1) == (False, False)
    assert not calls and not old.exists()
    clock.advance(timedelta(minutes=31))
    assert await index.backfill_batch(store, attachments.read, lambda _: True, 1) == (True, True)
    assert [request.embedding_inputs for request in calls] == [(original,)]
    assert archive.read(first, item) == (original, "image/png")
    assert old.read_bytes() == original
