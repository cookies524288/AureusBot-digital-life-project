"""D522 bounded, independent subscribers with synthetic clocks and media."""

import asyncio
from contextlib import suppress
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.deferred_image import DeferredImage
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.image_recognition import (
    RECOGNITION_ADMISSION,
    RECOGNITION_ATTEMPTS,
    RecognitionTicket,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception
from aureus.heartbeat.round_trace import BackgroundImageTrace
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_image_description_worker import KEY, NOW, _source
from tests.heartbeat.test_vision_selection import image_bytes

OTHER = ConversationKey("qq", "bot", "group", "other")
PRIVATE = ConversationKey("qq", "bot", "private", "sender")


def _row(
    store: InboxStore, name: str, chat: ConversationKey = KEY, *, sticker: bool = False
) -> InboxMessage:
    source = _source(name, conversation=chat, emoji=sticker)
    if chat.kind == "private":
        source = replace(
            source,
            visibility=VisibilityScope.USER_ONLY,
            route=MessageRoute(chat.account_id, chat.kind, chat.recipient_id, name),
        )
    row = store.add(source)
    assert row
    return row


def _start(
    worker: ImageDescriptionWorker, row: InboxMessage, *, history: bool = False, **kwargs: Any
) -> RecognitionTicket:
    record = inbox_message_to_record(row)
    return worker.start(
        row.conversation,
        row.perception.visibility,
        1,
        [record] if history else (),
        [] if history else [record],
        [] if history else [row.perception],
        **kwargs,
    )


def _note(store: InboxStore, row: InboxMessage) -> InboxImageNote | None:
    stored = store.get_visible_image(row.conversation, row.id, 0)
    assert stored
    return stored[2]


async def _shared(_source: Perception, _item: MediaReference) -> tuple[bytes, str]:
    return b"shared", "image/png"


@pytest.mark.asyncio
async def test_live_join_and_observer_detach_do_not_wait_on_index_permit(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    first, second = _row(store, "one"), _row(store, "two", OTHER)
    started, release, indexing, index_permit = (asyncio.Event() for _ in range(4))
    traces: list[BackgroundImageTrace] = []
    calls: list[str] = []
    indexed: list[str] = []

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        admission = RECOGNITION_ADMISSION.get()
        assert admission
        admission()
        started.set()
        await release.wait()
        return "共享说明"

    async def index(_source: Perception, item: MediaReference, _data: bytes) -> None:
        indexed.append(item.file_id)
        indexing.set()
        await index_permit.wait()

    worker = ImageDescriptionWorker(
        store, _shared, describe=describe, index_image=index, on_update=traces.append
    )
    owner = _start(worker, first)
    listener = _start(worker, first)
    assert owner.sequence == listener.sequence
    try:
        async with asyncio.timeout(3):
            await started.wait()
            assert owner.admitted == listener.pending == {(first.id, 0)}
            owner.changed.clear()
            assert listener.changed.is_set()
            owner.detach()
            owner.detach()
            await owner.done.wait()
            assert owner.changed.is_set() and not listener.done.is_set()
            joined = _start(worker, second)
            await joined.changed.wait()
            assert joined.admitted == joined.pending == {(second.id, 0)}
            release.set()
            await indexing.wait()
            await asyncio.gather(listener.done.wait(), joined.done.wait())
            assert listener.ready == {(first.id, 0)}
            assert joined.ready == {(second.id, 0)}
            assert not joined.admitted and not listener.pending
            assert (
                _note(store, first)
                == _note(store, second)
                == InboxImageNote("vlm_direct", "共享说明")
            )
    finally:
        release.set()
        index_permit.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert calls == ["one"] and indexed == ["one", "two"]
    assert [
        (event.conversation, event.inference_count, event.joined_count)
        for event in traces
        if event.status == "completed"
    ] == [(KEY, 1, 0), (OTHER, 0, 1)]
    assert worker.trace and worker.trace.conversation == OTHER
    assert not worker._live and not worker._tasks and not worker._completed


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["withdraw", "prior", "grant", "scope", "generation", "last"])
async def test_permissions_and_originals_belong_to_individual_subscribers(
    tmp_path: Path, change: str
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    first, second = _row(store, "first"), _row(store, "next", OTHER)
    grants = {KEY, OTHER}
    generation = 0
    started, joined, release, cancelled = (asyncio.Event() for _ in range(4))
    calls: list[str] = []

    def trace(event: BackgroundImageTrace) -> None:
        if event.joined_count:
            joined.set()

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        started.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
        return "识别结果"

    worker = ImageDescriptionWorker(
        store,
        _shared,
        describe=describe,
        allows=grants.__contains__,
        generation=lambda: generation,
        on_update=trace,
    )
    first_ticket = _start(worker, first)
    prior = InboxImageNote("vlm", "先到说明")
    try:
        async with asyncio.timeout(3):
            await started.wait()
            second_ticket = _start(worker, second)
            await joined.wait()
            if change == "withdraw":
                store.mark_recalled(KEY, "first")
            elif change == "prior":
                assert store.save_image_note(first.id, first.perception, 0, prior)
            elif change == "generation":
                generation += 1
            elif change == "grant":
                grants.remove(KEY)
                worker.cancel_disallowed(grants.__contains__)
            else:
                worker.cancel_scope(KEY, first.perception.visibility)
            assert not cancelled.is_set()
            if change == "last":
                worker.cancel_scope(OTHER)
                await cancelled.wait()
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert calls == ["first"] and not first_ticket.ready
    if change == "withdraw":
        assert store.get_visible_image(KEY, first.id, 0) is None
    else:
        assert _note(store, first) == (prior if change == "prior" else None)
    if change in {"last", "generation"}:
        assert not second_ticket.ready and _note(store, second) is None
    else:
        assert second_ticket.ready == {(second.id, 0)}
        assert _note(store, second) == InboxImageNote("vlm_direct", "识别结果")


@pytest.mark.asyncio
async def test_repeated_cancellation_releases_join_slots_immediately(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    owner, follower = _row(store, "one"), _row(store, "two", OTHER)
    started, release = asyncio.Event(), asyncio.Event()

    async def describe(*_: object) -> str:
        admit = RECOGNITION_ADMISSION.get()
        assert admit
        admit()
        started.set()
        await release.wait()
        return "共享结果"

    worker = ImageDescriptionWorker(
        store, _shared, describe=describe, max_images=1, history_limit=1
    )
    _start(worker, owner)
    try:
        async with asyncio.timeout(3):
            await started.wait()
            for _ in range(12):
                joined = _start(worker, follower)
                await joined.changed.wait()
                assert joined.admitted == {(follower.id, 0)}
                worker.cancel_scope(OTHER)
                assert joined.outcomes == {(follower.id, 0): "cancelled"}
                assert worker._flight and len(worker._flight.subscribers) == len(worker._live) == 1
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert _note(store, owner) and _note(store, follower) is None


@pytest.mark.asyncio
async def test_incompatible_scope_mime_and_model_preference_get_independent_results(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    rows = [
        _row(store, "public"),
        _row(store, "private", PRIVATE),
        _row(store, "gif"),
        _row(store, "preference", OTHER),
        _row(store, "public-copy", OTHER),
    ]
    calls: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        return b"identical", "image/gif" if item.file_id == "gif" else "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        return item.file_id

    worker = ImageDescriptionWorker(store, read, describe=describe)
    for index, row in enumerate(rows):
        _start(
            worker,
            row,
            preference=ModelPreference.CHEAPER if index == 3 else ModelPreference.PREFERRED,
        )
    await asyncio.wait_for(worker.wait(), 3)
    assert calls == ["public", "private", "gif", "preference"]
    assert [_note(store, row) for row in rows] == [
        InboxImageNote("vlm_direct", name) for name in [*calls, "public"]
    ]


@pytest.mark.asyncio
async def test_deferred_transform_and_sticker_are_part_of_the_key(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    image = image_bytes("green", size=(80, 80))
    rows = [_row(store, str(i), sticker=i == 3) for i in range(5)]
    inputs: list[bytes | None] = []
    traces: list[BackgroundImageTrace] = []

    async def call(request: OrganRequest) -> OrganResponse:
        inputs.append(request.media_bytes)
        attempts = RECOGNITION_ATTEMPTS.get()
        assert attempts
        attempts(1)
        return OrganResponse(
            "vlm",
            '{"description":"贴纸","emotion_tags":["开心"],"content_tags":["绿"]}'
            if request.context.get("task")
            else "图片",
        )

    worker = ImageDescriptionWorker(store, _shared, describe=None, on_update=traces.append)
    for row, side, threshold in zip(rows, (32, 64, 64, 32, 32), (0, 0, 1, 0, 0), strict=True):
        deferred = DeferredImage(
            row.id,
            row.perception,
            0,
            image,
            "image/png",
            ModelPreference.PREFERRED,
            call,
            image_max_side=side,
            image_compression_threshold_mb=threshold,
        )
        _start(worker, row, deferred=[deferred])
    await asyncio.wait_for(worker.wait(), 3)
    assert len(inputs) == 4 and len(set(inputs[:3])) == 3
    assert sum(trace.inference_count for trace in traces if trace.status == "completed") == 4
    assert all(_note(store, row) for row in rows)


@pytest.mark.asyncio
async def test_flood_discards_oldest_history_then_reports_current_capacity(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    owner = _row(store, "owner")
    old, newer = _row(store, "old"), _row(store, "newer")
    current = [_row(store, f"new-{i}", OTHER) for i in range(12)]
    started, release = asyncio.Event(), asyncio.Event()
    traces: list[BackgroundImageTrace] = []
    calls: list[str] = []
    reads: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        reads.append(item.file_id)
        if item.file_id == "owner":
            started.set()
            await release.wait()
        return item.file_id.encode(), "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        return "图片"

    worker = ImageDescriptionWorker(
        store, read, describe=describe, history_limit=1, max_images=1, on_update=traces.append
    )
    _start(worker, owner)
    try:
        async with asyncio.timeout(3):
            await started.wait()
            a = _start(worker, old, history=True)
            b = _start(worker, newer, history=True)
            tickets = [_start(worker, row) for row in current[:3]]
            assert a.done.is_set() and a.reason == "capacity" and not b.done.is_set()
            tickets.extend(_start(worker, row) for row in current[3:])
            assert b.done.is_set() and b.reason == "capacity"
            assert all(not ticket.done.is_set() for ticket in tickets[:4])
            assert len(worker._live) == 1 + 2 * (1 + 1)
            assert worker._buffers() == 1
            for ticket, row in zip(tickets[4:], current[4:], strict=True):
                assert ticket.done.is_set() and ticket.outcomes == {(row.id, 0): "capacity"}
            assert len([event for event in traces if event.reason_code == "capacity"]) == 10
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert calls == ["owner", "new-0", "new-1", "new-2", "new-3"]
    assert not {"old", "newer"}.intersection(reads)
    assert all(ticket.done.is_set() for ticket in tickets)
    assert not worker._live and not worker._tasks and not worker._batches


@pytest.mark.asyncio
async def test_joined_targets_count_toward_global_queue_capacity(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    rows = [_row(store, f"candidate-{i}") for i in range(6)]
    started, release = asyncio.Event(), asyncio.Event()

    async def describe(*_: object) -> str:
        admit = RECOGNITION_ADMISSION.get()
        assert admit
        admit()
        started.set()
        await release.wait()
        return "共享"

    worker = ImageDescriptionWorker(
        store, _shared, describe=describe, max_images=1, history_limit=1
    )
    first = _start(worker, rows[0])
    try:
        async with asyncio.timeout(3):
            await started.wait()
            tickets = [_start(worker, row) for row in rows[1:5]]
            await asyncio.gather(*(ticket.changed.wait() for ticket in tickets))
            assert all(ticket.admitted for ticket in tickets)
            refused = _start(worker, rows[5])
            assert refused.done.is_set() and refused.reason == "capacity"
            assert worker._flight and len(worker._flight.subscribers) == 5
            assert not worker._buffers() and worker._flight.data == b"shared"
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert first.ready and all(ticket.ready for ticket in tickets)
    assert _note(store, rows[5]) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("replacement", [False, True])
async def test_full_raw_slots_allow_an_earlier_reference_to_run(
    tmp_path: Path, replacement: bool
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    owner, early, later = [_row(store, str(i)) for i in range(3)]
    a, b = image_bytes("red"), image_bytes("blue")
    started, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        if item.file_id == "0":
            started.set()
            await release.wait()
            return b"zero", "image/png"
        return (b if replacement else a), "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        return "图片"

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append("1" if request.media_bytes == a else "2")
        return OrganResponse("vlm", "图片")

    def deferred(row: InboxMessage, data: bytes, *, reference: bool) -> DeferredImage:
        return DeferredImage(
            row.id,
            row.perception,
            0,
            data,
            "image/png",
            ModelPreference.PREFERRED,
            call,
            source_digest=sha256(data).hexdigest() if reference else None,
        )

    worker = ImageDescriptionWorker(store, read, describe=describe, history_limit=1, max_images=1)
    _start(worker, owner)
    try:
        await asyncio.wait_for(started.wait(), 3)
        # The reader has reserved the sole queue buffer. Only an original with
        # a digest can legally wait behind it.
        linked = _start(worker, early, deferred=[deferred(early, a, reference=True)])
        refused = _start(worker, later, deferred=[deferred(later, b, reference=False)])
        assert refused.outcomes == {(later.id, 0): "capacity"}
        assert worker._buffers() == 1
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert calls == (["0"] if replacement else ["0", "1"])
    assert bool(linked.ready) is not replacement
    assert _note(store, later) is None


@pytest.mark.asyncio
async def test_full_waiting_deferred_buffer_does_not_block_earlier_current_reference(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    owner, first, second, joiner = [_row(store, str(i)) for i in range(4)]
    started, release, queued = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls: list[str] = []
    image = image_bytes("green")

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        if item.file_id == "3":
            return b"0", "image/png"
        if item.file_id == "2":
            return image, "image/png"
        return item.file_id.encode(), "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        if item.file_id == "0":
            started.set()
            await release.wait()
        return "图片"

    async def call(_request: OrganRequest) -> OrganResponse:
        calls.append("2")
        return OrganResponse("vlm", "图片")

    def update(trace: BackgroundImageTrace) -> None:
        if not trace.joined_count or queued.is_set():
            return
        # The joiner released its buffer but the reader has not yielded its
        # task slot. Queue a reference and a sole raw buffer in this turn.
        _start(worker, first)
        entry = DeferredImage(
            second.id, second.perception, 0, image, "image/png", ModelPreference.PREFERRED, call
        )
        _start(worker, second, deferred=[entry])
        queued.set()

    worker = ImageDescriptionWorker(
        store, read, describe=describe, history_limit=1, max_images=1, on_update=update
    )
    _start(worker, owner)
    try:
        await asyncio.wait_for(started.wait(), 3)
        _start(worker, joiner)
        await asyncio.wait_for(queued.wait(), 3)
        assert worker._buffers() == 1
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert calls == ["0", "1", "2"]
    assert not worker._live and not worker._tasks


@pytest.mark.asyncio
async def test_failed_attempt_has_bounded_suppression_and_no_retained_payload(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    calls: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        return item.file_id.split("-")[0].encode(), "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        raise ValueError("private synthetic payload")

    worker = ImageDescriptionWorker(store, read, describe=describe, max_images=1, history_limit=1)
    for name in ("a", "a-copy", "b", "c", "d", "e", "f"):
        ticket = _start(worker, _row(store, name))
        await asyncio.wait_for(worker.wait(), 3)
        assert not ticket.pending and not ticket.ready and ticket.done.is_set()
        assert worker.trace and worker.trace.status == "failed"
        assert "private synthetic payload" not in worker.trace.reason
        assert not worker._tasks and not worker._live and not worker._completed
        assert len(worker._failed) <= 4 and worker._flight is None and not worker._buffers()
    assert calls == list("abcdef")


@pytest.mark.asyncio
@pytest.mark.parametrize("committed", [False, True])
async def test_writer_crossing_cancellation_never_reissues_a_write_or_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    row = _row(store, "race")
    loop = asyncio.get_running_loop()
    writing = asyncio.Event()
    release = Event()
    writes: list[int] = []
    calls: list[str] = []
    original = store.save_image_note

    def save(
        identifier: int, source: Perception, position: int, note: InboxImageNote, **kwargs: Any
    ) -> bool:
        writes.append(identifier)
        saved = committed and original(identifier, source, position, note, **kwargs)
        loop.call_soon_threadsafe(writing.set)
        assert release.wait(5)
        return saved or original(identifier, source, position, note, **kwargs)

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        calls.append(item.file_id)
        return "注释"

    monkeypatch.setattr(store, "save_image_note", save)
    worker = ImageDescriptionWorker(store, _shared, describe=describe)
    ticket = _start(worker, row)
    try:
        await asyncio.wait_for(writing.wait(), 3)
        worker.cancel_scope(KEY)
        assert ticket.done.is_set() and not ticket.ready
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert bool(_note(store, row)) == committed
    assert writes == [row.id] and calls == ["race"]
    assert not worker._tasks


@pytest.mark.asyncio
async def test_stale_completion_cannot_evict_reopened_key_or_change_observer(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    row = _row(store, "original")
    started = asyncio.Event()
    traces: list[BackgroundImageTrace] = []
    calls = 0

    async def describe(*_: object) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            with suppress(asyncio.CancelledError):
                await asyncio.Event().wait()
            return "旧说明"
        return "新说明"

    worker = ImageDescriptionWorker(store, _shared, describe=describe, on_update=traces.append)
    old = _start(worker, row)
    await asyncio.wait_for(started.wait(), 3)
    worker.cancel()
    new = _start(worker, row)
    await asyncio.wait_for(worker.wait(), 3)
    assert calls == 2 and old.sequence < new.sequence
    assert old.outcomes == {(row.id, 0): "cancelled"} and new.ready == {(row.id, 0)}
    assert _note(store, row) == InboxImageNote("vlm_direct", "新说明")
    assert [
        (trace.submission_sequence, trace.status) for trace in traces if trace.status != "running"
    ] == [(old.sequence, "cancelled"), (new.sequence, "completed")]
    assert worker.trace and worker.trace.submission_sequence == new.sequence
    assert not worker._tasks and not worker._live and not worker._batches


@pytest.mark.asyncio
async def test_one_failed_sticker_mutation_cannot_fail_the_other_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    rows = [_row(store, "one", sticker=True), _row(store, "two", OTHER, sticker=True)]
    image = image_bytes("red")
    calls: list[str] = []
    original = DeferredImage.apply

    async def apply(item: DeferredImage, *args: Any) -> InboxImageNote | None:
        if item.identifier == rows[0].id:
            raise ValueError("private synthetic details")
        return await original(item, *args)

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request.organ_id)
        return OrganResponse(
            "vlm", '{"description":"小猫","emotion_tags":["开心"],"content_tags":["猫"]}'
        )

    monkeypatch.setattr(DeferredImage, "apply", apply)
    worker = ImageDescriptionWorker(store, _shared, describe=None)
    tickets: list[RecognitionTicket] = []
    for row in rows:
        entry = DeferredImage(
            row.id, row.perception, 0, image, "image/png", ModelPreference.PREFERRED, call
        )
        tickets.append(_start(worker, row, deferred=[entry]))
    await asyncio.wait_for(worker.wait(), 3)
    assert calls == ["vlm"]
    assert tickets[0].outcomes == {(rows[0].id, 0): "failed"}
    assert tickets[1].ready == {(rows[1].id, 0)}
    assert _note(store, rows[0]) is None and _note(store, rows[1]) == InboxImageNote("vlm", "小猫")


@pytest.mark.asyncio
async def test_cancellation_waits_for_final_attempt_receipt_only_once(tmp_path: Path) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    row = _row(store, "late")
    started, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    traces: list[BackgroundImageTrace] = []

    async def describe(*_: object) -> str:
        started.set()
        with suppress(asyncio.CancelledError):
            await asyncio.Event().wait()
        cancelled.set()
        await release.wait()
        counter = RECOGNITION_ATTEMPTS.get()
        assert counter
        counter(2)
        return "迟到"

    worker = ImageDescriptionWorker(
        store, _shared, describe=None, describe_current=describe, on_update=traces.append
    )
    ticket = _start(worker, row)
    try:
        await asyncio.wait_for(started.wait(), 3)
        worker.cancel()
        await asyncio.wait_for(cancelled.wait(), 3)
        worker.cancel()
        assert ticket.done.is_set() and not ticket.ready
        assert [(trace.status, trace.inference_count) for trace in traces] == [("running", 0)]
    finally:
        release.set()
        await asyncio.wait_for(worker.wait(), 3)
    assert [(trace.status, trace.inference_count) for trace in traces] == [
        ("running", 0),
        ("cancelled", 2),
    ]
    assert _note(store, row) is None and not worker._tasks
