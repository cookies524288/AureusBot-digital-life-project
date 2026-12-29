"""D185 C：后台普通图片描述 worker 的隔离、上限和取消语义。"""

import asyncio
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.emoji_match import EmojiImageMatcher
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.inbox_media import DeferredImage, InboxMedia
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.round_trace import CURRENT_TRACE, BackgroundImageTrace
from aureus.memory import EmojiStore, EmojiTags
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_vision_selection import image_bytes

NOW = datetime(2026, 11, 28, tzinfo=UTC)
KEY = ConversationKey("qq", "bot", "group", "room")


def _source(
    message_id: str,
    *,
    emoji: bool = False,
    visibility: VisibilityScope = VisibilityScope.GROUP,
    conversation: ConversationKey = KEY,
) -> Perception:
    return Perception(
        "qq",
        "sender",
        "看图",
        visibility,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", conversation.recipient_id, message_id),
        attachments=(MediaReference("image", message_id, emoji),),
    )


def _record(
    message_id: int, *, visibility: VisibilityScope = VisibilityScope.GROUP
) -> TimelineRecord:
    return TimelineRecord(
        id=message_id,
        timestamp=NOW,
        actor_type=ActorType.PERSON,
        actor_id="sender",
        event_type="message",
        content="看图",
        visibility=visibility,
        metadata={"inbox_message_id": message_id},
    )


def _store_message(store: InboxStore, platform_id: str, *, emoji: bool = False) -> int:
    message = store.add(_source(platform_id, emoji=emoji))
    assert message is not None
    return message.id


@pytest.mark.asyncio
async def test_worker_describes_only_visible_recent_non_emoji_images_and_saves_notes(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    ordinary = _store_message(store, "ordinary")
    existing = _store_message(store, "existing")
    assert store.save_image_note(existing, _source("existing"), 0, InboxImageNote("vlm", "旧说明"))
    recalled = _store_message(store, "recalled")
    store.mark_recalled(KEY, "recalled")
    emoji = _store_message(store, "emoji", emoji=True)
    hidden_source = _source("hidden", visibility=VisibilityScope.PRIVATE)
    hidden = store.add(hidden_source)
    assert hidden is not None
    other_source = _source("other", conversation=ConversationKey("qq", "bot", "group", "else"))
    other = store.add(other_source)
    assert other is not None
    read_ids: list[str] = []
    described: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        read_ids.append(attachment.file_id)
        return attachment.file_id.encode(), "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        assert CURRENT_TRACE.get() is None
        described.append(attachment.file_id)
        return f"说明 {attachment.file_id}"

    worker = ImageDescriptionWorker(store, read, describe=describe)
    token = CURRENT_TRACE.set(object())
    try:
        worker.start(
            KEY,
            VisibilityScope.GROUP,
            1,
            [_record(ordinary), _record(existing)],
            [_record(recalled), _record(emoji), _record(hidden.id), _record(other.id)],
            [_source("recalled"), _source("emoji", emoji=True), hidden_source, other_source],
        )
        await worker.wait()
        assert CURRENT_TRACE.get() is not None
    finally:
        CURRENT_TRACE.reset(token)

    assert read_ids == ["ordinary"]
    assert described == ["ordinary"]
    saved = store.get_visible_image(KEY, ordinary, 0)
    assert saved is not None and saved[2] is not None and saved[2].value == "说明 ordinary"
    assert worker.trace is not None and worker.trace.status == "completed"
    assert worker.trace.image_count == 1
    assert worker.trace.duration_ms is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("busy", [True, False])
async def test_round_id_does_not_order_inbox_images_after_timeline_notices(
    tmp_path: Path, busy: bool
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    started, release = asyncio.Event(), asyncio.Event()
    reads: list[str] = []
    traces: list[BackgroundImageTrace] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        if attachment.file_id == "first" and busy:
            started.set()
            await release.wait()
        return attachment.file_id.encode(), "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        return "说明"

    worker = ImageDescriptionWorker(store, read, describe=describe, on_update=traces.append)
    first = _record(_store_message(store, "first"))
    notice = first.model_copy(update={"id": 90, "metadata": {"message_id": "poke:90"}})
    worker.start(KEY, first.visibility, notice.id, [first], [notice], [])
    try:
        if busy:
            await asyncio.wait_for(started.wait(), 3)
        else:
            await worker.wait()
        for name in ("second", "third"):
            source = _source(name)
            source = replace(
                source,
                attachments=(
                    *source.attachments,
                    MediaReference("image", "quoted", forward_sender="other"),
                ),
            )
            row = store.add(source)
            assert row
            record = inbox_message_to_record(row)
            # A repeated submission of the same batch must not repeat the read.
            for _ in range(2):
                worker.start(KEY, record.visibility, 2, (), [record], [source])
    finally:
        release.set()
        await worker.wait()
    assert reads == ["first", "second", "third"]
    # D522 gives current submissions priority over a historical read that has
    # not entered the model yet. Round IDs belong to two unrelated namespaces.
    completed = [
        (trace.round_id, trace.submission_sequence)
        for trace in traces
        if trace.status == "completed"
    ]
    assert completed == ([(2, 2), (2, 3), (90, 1)] if busy else [(90, 1), (2, 2), (2, 3)])


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["ready", "recalled", "cancelled", "index-only"])
async def test_busy_worker_rechecks_same_chat_images_before_draining(
    tmp_path: Path, state: str
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    started, release = asyncio.Event(), asyncio.Event()
    described: list[str] = []
    indexed: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        if attachment.file_id == "first":
            started.set()
            await release.wait()
        return attachment.file_id.encode(), "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        described.append(attachment.file_id)
        return "caption"

    async def index(source: Perception, attachment: MediaReference, data: bytes) -> None:
        indexed.append(attachment.file_id)

    worker = ImageDescriptionWorker(
        store, read, describe=describe, index_image=index, max_images=1, history_limit=1
    )
    first = _record(_store_message(store, "first"))
    worker.start(KEY, first.visibility, 1, (), [first], [_source("first")])
    try:
        await asyncio.wait_for(started.wait(), 3)
        second = _record(_store_message(store, "second"))
        worker.start(
            KEY,
            second.visibility,
            2,
            [first],
            [second],
            [_source("second")],
            vlm_enabled=state != "index-only",
        )
        if state == "recalled":
            store.mark_recalled(KEY, "second")
        elif state == "cancelled":
            worker.cancel()
        assert not described and not indexed
    finally:
        release.set()
        await worker.wait()
    initial = [] if state == "cancelled" else ["first"]
    assert described == initial + (["second"] if state == "ready" else [])
    assert indexed == initial + (["second"] if state in ("ready", "index-only") else [])
    if state == "ready":
        assert worker.trace and worker.trace.round_id == 2 and worker.trace.image_count == 1
        saved = store.get_visible_image(KEY, second.id, 0)
        assert saved and saved[2] == InboxImageNote("vlm_direct", "caption")


@pytest.mark.asyncio
async def test_emoji_collection_reuses_first_recognition_and_drains_next_round(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    catalog.open()
    started, release = asyncio.Event(), asyncio.Event()
    red, blue = (image_bytes(color, size=(4, 4)) for color in ("red", "blue"))
    calls: list[bytes | None] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return (blue if attachment.file_id == "next" else red), "image/png"

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request.media_bytes)
        assert request.context["task"] == "emoji_grouped_tags"
        started.set()
        await release.wait()
        return OrganResponse("vlm", '{"emotion_tags":["开心"],"content_tags":["挥手"]}')

    matcher = EmojiImageMatcher(catalog, call, HeartbeatConfig(), lambda: ())
    media = InboxMedia(call, catalog, store, image_matcher=matcher, collect_emojis=True)
    media.available = frozenset({"vlm"})
    media.read = read
    worker = ImageDescriptionWorker(store, read, describe=None)

    async def enqueue(round_id: int, source: Perception) -> TimelineRecord:
        message = store.add(source)
        assert message is not None
        record = inbox_message_to_record(message)
        deferred: list[DeferredImage] = []
        assert await media.enrich(
            [record], [source], ModelPreference.PREFERRED, deferred=deferred
        ) == [record]
        worker.start(KEY, source.visibility, round_id, (), [record], [source], deferred=deferred)
        return record

    first = _source("first", emoji=True)
    duplicate = MediaReference("image", "copy", is_emoji=True)
    try:
        async with asyncio.timeout(5):
            pair = await enqueue(1, replace(first, attachments=(*first.attachments, duplicate)))
            await started.wait()
            following = await enqueue(2, _source("next", emoji=True))
            assert calls == [red]
    finally:
        release.set()
        await worker.wait()
    assert calls == [red, blue]
    assert worker.trace and worker.trace.round_id == 2 and worker.trace.status == "completed"
    for record, position, data in ((pair, 0, red), (pair, 1, red), (following, 0, blue)):
        saved = store.get_visible_image(KEY, record.id, position)
        assert saved and saved[2] == InboxImageNote(
            "emoji_catalog", sha256(data).hexdigest(), exact_emoji=True
        )
    assert catalog.catalog_counts()["known"] == 2
    assert not catalog.candidates()
    [visible] = await media.cached_descriptions([pair], KEY)
    assert visible.content.count("【表情包】开心，挥手") == 2
    catalog.set_status(sha256(red).hexdigest(), is_registered=True, is_banned=True)
    assert await media.cached_descriptions([pair], KEY) == [pair]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario",
    [
        "duplicate",
        "legacy-reply",
        "vlm-off",
        "robot",
        "wrong-bytes",
        "edited-before",
        "edited-during",
        "marked-during",
        "withdrawn",
        "banned",
        "replaced-note",
        "cancelled",
    ],
)
async def test_exact_sticker_scene_requires_current_message_and_unchanged_catalog(
    tmp_path: Path, scenario: str
) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    catalog.open()
    image = image_bytes("red", size=(4, 4))
    digest = catalog.collect(image).digest
    tags = EmojiTags(("惊讶",), ("猫",))
    assert digest and catalog.register_recognition(digest, tags)
    [before] = catalog.browse("", 0, 1)
    started, release = asyncio.Event(), asyncio.Event()
    robot = scenario == "robot"
    calls: list[bytes | None] = []

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return image, "image/png"

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request.media_bytes)
        started.set()
        with suppress(asyncio.CancelledError):
            await release.wait()
        response = '{"emotion_tags":["意外"],"content_tags":["橘猫"]}'
        if scenario != "legacy-reply":
            response = '{"description":"橘猫瞪大眼，嘴巴张开。",' + response[1:]
        return OrganResponse("vlm", response)

    media = InboxMedia(
        call,
        catalog,
        store,
        image_matcher=EmojiImageMatcher(catalog, call, HeartbeatConfig(), lambda: ()),
        robot_sender=lambda *_: robot,
    )
    if scenario != "vlm-off":
        media.available = frozenset({"vlm"})
    media.read = read
    worker = ImageDescriptionWorker(store, read, describe=None)

    async def enqueue(number: int) -> TimelineRecord:
        source = _source(str(number), emoji=True)
        message = store.add(source)
        assert message
        record = inbox_message_to_record(message)
        deferred: list[DeferredImage] = []
        [shown] = await media.enrich(
            [record], [source], ModelPreference.PREFERRED, deferred=deferred
        )
        assert "【表情包】惊讶，猫" in shown.content
        assert len(deferred) == int(scenario not in {"robot", "vlm-off"})
        snapshot = store.get_visible_image(KEY, message.id, 0)
        assert snapshot and snapshot[2] == InboxImageNote("emoji_catalog", digest, exact_emoji=True)
        if scenario == "wrong-bytes":
            deferred[0] = replace(deferred[0], data=image_bytes("blue", size=(4, 4)))
        if scenario == "edited-before":
            assert catalog.update_catalog(digest, description="人工说明")
        worker.start(KEY, source.visibility, number, (), [record], [source], deferred=deferred)
        return record

    skip = scenario in {"robot", "vlm-off", "edited-before", "wrong-bytes"}
    try:
        async with asyncio.timeout(5):
            first = await enqueue(1)
            if not skip:
                await started.wait()
                if scenario in {"duplicate", "legacy-reply"}:
                    await enqueue(2)
                elif scenario == "withdrawn":
                    store.mark_recalled(KEY, "1")
                elif scenario == "marked-during":
                    robot = True
                elif scenario == "edited-during":
                    assert catalog.update_catalog(digest, description="人工说明")
                elif scenario == "banned":
                    catalog.set_status(digest, is_registered=False, is_banned=True)
                elif scenario == "replaced-note":
                    assert store.save_image_note(
                        first.id,
                        _source("1", emoji=True),
                        0,
                        InboxImageNote("emoji_catalog", digest),
                    )
                elif scenario == "cancelled":
                    worker.cancel()
    finally:
        release.set()
        await worker.wait()
    assert calls == ([] if skip else [image])
    [after] = catalog.browse("", 0, 1)
    assert after.grouped_tags == tags and after.collection_count == before.collection_count
    assert not catalog.allows_send(digest)
    expected = before.description
    if scenario == "duplicate":
        expected = "橘猫瞪大眼，嘴巴张开。"
    elif scenario.startswith("edited-"):
        expected = "人工说明"
    assert after.description == expected
    if scenario in {"duplicate", "legacy-reply", "edited-during"}:
        [cached] = await media.cached_descriptions([first], KEY)
        assert f"【表情包】{expected}" in cached.content


@pytest.mark.asyncio
async def test_worker_caps_eight_and_deduplicates_actual_bytes(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    records: list[TimelineRecord] = []
    sources: list[Perception] = []
    payloads: dict[str, bytes] = {}
    for index in range(11):
        platform_id = f"image-{index}"
        identifier = _store_message(store, platform_id)
        records.append(_record(identifier))
        sources.append(_source(platform_id))
        payloads[platform_id] = b"same" if index >= 9 else platform_id.encode()
    read_ids: list[str] = []
    described: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        read_ids.append(attachment.file_id)
        return payloads[attachment.file_id], "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        described.append(attachment.file_id)
        return "ok"

    worker = ImageDescriptionWorker(store, read, describe=describe)
    worker.start(KEY, VisibilityScope.GROUP, 2, (), records, sources)
    await worker.wait()

    assert read_ids == [f"image-{index}" for index in range(10, 1, -1)]
    assert described == [file_id for file_id in read_ids if file_id != "image-9"]
    assert worker.trace is not None and worker.trace.image_count == 8


@pytest.mark.asyncio
async def test_worker_limits_combined_history_and_current_to_latest_twenty(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    history: list[TimelineRecord] = []
    messages: list[TimelineRecord] = []
    sources: list[Perception] = []
    for index in range(10):
        platform_id = f"history-{index}"
        identifier = _store_message(store, platform_id)
        history.append(_record(identifier))
    for index in range(11):
        platform_id = f"current-{index}"
        identifier = _store_message(store, platform_id)
        messages.append(_record(identifier))
        sources.append(_source(platform_id))
    read_ids: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        read_ids.append(attachment.file_id)
        return attachment.file_id.encode(), "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        return "ok"

    worker = ImageDescriptionWorker(store, read, describe=describe, max_images=20)
    worker.start(KEY, VisibilityScope.GROUP, 8, history, messages, sources)
    await worker.wait()

    assert read_ids == [
        *(f"current-{index}" for index in range(10, -1, -1)),
        *(f"history-{index}" for index in range(9, 0, -1)),
    ]
    assert worker.trace is not None and worker.trace.image_count == 20


@pytest.mark.asyncio
async def test_worker_index_only_does_not_publish_description_trace(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    identifier = _store_message(store, "index-only")
    indexed: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return b"index-bytes", "image/png"

    async def index(source: Perception, attachment: MediaReference, data: bytes) -> None:
        indexed.append(attachment.file_id)

    worker = ImageDescriptionWorker(store, read, describe=None, index_image=index)
    worker.start(
        KEY,
        VisibilityScope.GROUP,
        9,
        (),
        [_record(identifier)],
        [_source("index-only")],
        vlm_enabled=False,
    )
    await worker.wait()

    assert indexed == ["index-only"]
    assert worker.trace is None


@pytest.mark.asyncio
async def test_worker_cancellation_prevents_late_note_and_index(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    identifier = _store_message(store, "cancel")
    started = asyncio.Event()
    indexed = False

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return b"cancel-bytes", "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        started.set()
        with suppress(asyncio.CancelledError):
            await asyncio.Event().wait()
        return "迟到说明"

    async def index(source: Perception, attachment: MediaReference, data: bytes) -> None:
        nonlocal indexed
        indexed = True

    worker = ImageDescriptionWorker(store, read, describe=describe, index_image=index)
    worker.start(KEY, VisibilityScope.GROUP, 3, (), [_record(identifier)], [_source("cancel")])
    await started.wait()
    worker.cancel()
    await worker.wait()

    saved = store.get_visible_image(KEY, identifier, 0)
    assert saved is not None and saved[2] is None
    assert not indexed
    assert worker.trace is not None and worker.trace.status == "cancelled"


@pytest.mark.asyncio
async def test_stale_task_cannot_publish_over_new_conversation_trace(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    first_id = _store_message(store, "first")
    second_key = ConversationKey("qq", "bot", "group", "other")
    second_source = _source("second", conversation=second_key)
    second = store.add(second_source)
    assert second is not None
    started = asyncio.Event()
    traces: list[BackgroundImageTrace] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return b"data-" + attachment.file_id.encode(), "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        if attachment.file_id == "first":
            started.set()
            await asyncio.Event().wait()
        return "ok"

    worker = ImageDescriptionWorker(store, read, describe=describe, on_update=traces.append)
    worker.start(KEY, VisibilityScope.GROUP, 4, (), [_record(first_id)], [_source("first")])
    await started.wait()
    worker.cancel_scope(KEY, VisibilityScope.GROUP)
    worker.start(
        second_key,
        VisibilityScope.GROUP,
        5,
        (),
        [_record(second.id)],
        [second_source],
    )
    await worker.wait()
    assert [(trace.conversation, trace.status) for trace in traces] == [
        (KEY, "running"),
        (KEY, "cancelled"),
        (second_key, "running"),
        (second_key, "completed"),
    ]


@pytest.mark.asyncio
async def test_switch_does_not_block_on_an_inflight_note_transaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    first_id = _store_message(store, "first")
    second_key = ConversationKey("qq", "bot", "group", "other")
    second_source = _source("second", conversation=second_key)
    second = store.add(second_source)
    assert second is not None
    loop = asyncio.get_running_loop()
    first_writing = asyncio.Event()
    second_describing = asyncio.Event()
    release_write = Event()
    write_ids: list[int] = []
    original_save = store.save_image_note

    def save(
        identifier: int, source: Perception, position: int, note: InboxImageNote, **kwargs: Any
    ) -> bool:
        write_ids.append(identifier)
        if identifier == first_id:
            loop.call_soon_threadsafe(first_writing.set)
            assert release_write.wait(timeout=5)
        return original_save(identifier, source, position, note, **kwargs)

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return attachment.file_id.encode(), "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        if attachment.file_id == "second":
            second_describing.set()
        return "说明"

    monkeypatch.setattr(store, "save_image_note", save)
    worker = ImageDescriptionWorker(store, read, describe=describe)
    worker.start(KEY, VisibilityScope.GROUP, 10, (), [_record(first_id)], [_source("first")])
    try:
        await asyncio.wait_for(first_writing.wait(), timeout=2)
        worker.start(
            second_key, VisibilityScope.GROUP, 11, (), [_record(second.id)], [second_source]
        )
        await asyncio.wait_for(second_describing.wait(), timeout=2)
        assert write_ids == [first_id]
    finally:
        release_write.set()
        await worker.wait()

    assert write_ids == [first_id, second.id]
    assert worker.trace is not None and worker.trace.status == "completed"


@pytest.mark.asyncio
async def test_direct_observation_cannot_attach_to_different_archived_bytes(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    archive = InboxMediaArchive(
        path, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )
    row = store.add(_source("changed"))
    assert row
    [item] = row.perception.attachments
    archive.save(row, item, image_bytes("red", size=(4, 4)), "image/png")
    blue = image_bytes("blue", size=(4, 4))

    async def read(_source: Perception, _item: MediaReference) -> tuple[bytes, str]:
        return blue, "image/png"

    async def describe(_source: Perception, _item: MediaReference, data: bytes, _mime: str) -> str:
        assert data == blue
        return "蓝色方块"

    worker = ImageDescriptionWorker(store, read, describe=describe)
    worker.start(KEY, VisibilityScope.GROUP, 1, (), [_record(row.id)], [row.perception])
    await worker.wait()
    assert worker.trace and worker.trace.status == "failed"
    snapshot = store.get_visible_image(KEY, row.id, 0)
    assert snapshot and snapshot[2] is None


def _submit(worker: ImageDescriptionWorker, row: InboxMessage) -> None:
    worker.start(
        row.conversation,
        row.perception.visibility,
        1,
        (),
        [inbox_message_to_record(row)],
        [row.perception],
    )


@pytest.mark.asyncio
async def test_shared_work_survives_navigation(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    other = ConversationKey("qq", "bot", "group", "other")
    first = store.add(_source("one"))
    second = store.add(_source("two", conversation=other))
    assert first and second
    shared = image_bytes("green")
    started, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def read(_source: Perception, _item: MediaReference) -> tuple[bytes, str]:
        return shared, "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        started.set()
        await release.wait()
        return "构建成功"

    worker = ImageDescriptionWorker(store, read, describe=describe)
    _submit(worker, first)
    try:
        await asyncio.wait_for(started.wait(), 2)
        _submit(worker, second)
        _submit(worker, first)
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 2)
    notes = []
    for row in (first, second):
        saved = store.get_visible_image(row.conversation, row.id, 0)
        assert saved is not None
        notes.append(saved[2] is not None and saved[2].value == "构建成功")
    assert (len(calls), notes) == (1, [True, True])
