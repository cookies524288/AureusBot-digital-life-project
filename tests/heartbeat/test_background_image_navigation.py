"""D522 navigation, revocation and scope-specific terminal records on a real Heartbeat."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command

from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Heartbeat, MediaReference, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _ReplyJob, _RoundTrace
from aureus.heartbeat.events import EVENT_BACKGROUND_IMAGES
from aureus.heartbeat.image_recognition import RecognitionTicket
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.round_trace import BackgroundImageTrace
from aureus.heartbeat.session_notes import SessionSettings, SessionSettingsStore
from aureus.identity import Identity
from aureus.organs import (
    CallAttempt,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.safety import CallRejectedError, EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_vision_selection import image_bytes

_AVAILABLE = frozenset({"planner", "replyer", "vlm"})


class _Pictures:
    def __init__(self) -> None:
        self.active = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.calls = 0
        self.original = image_bytes("red", size=(8, 4))
        self.fail = ""

    async def call(self, request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "vlm" and request.media_bytes == self.original
        self.calls += 1
        self.active.set()
        attempt = CallAttempt("vlm", "synthetic", 9, 4)
        if self.fail == "budget":
            raise CallRejectedError("vlm", "限额")
        if self.fail == "provider":
            raise OrganCallError("vlm", ["合成故障"], [attempt, attempt])
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise OrganCallCancelled([attempt]) from None
        return OrganResponse("vlm", "红色横幅", attempts=[attempt])


@dataclass
class _Rig:
    heart: Heartbeat
    store: InboxStore
    timeline: TimelineDatabase
    settings: SessionSettingsStore
    pictures: _Pictures
    reads: list[str]

    def add(self, room: str, message_id: str = "photo") -> InboxMessage:
        row = self.store.add(
            Perception(
                "qq",
                "owner",
                "图片",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", room, message_id),
                attachments=(MediaReference("image", room),),
            )
        )
        assert row
        return row

    def schedule(
        self, row: InboxMessage
    ) -> tuple[Callable[[], RecognitionTicket | None], _RoundTrace]:
        self.heart._navigation.current = PlatformConversationEntry(row.conversation, "合成会话")
        strategy = self.heart._current_strategy()
        trace = _RoundTrace(7)
        job = _ReplyJob(
            strategy,
            (),
            [inbox_message_to_record(row)],
            "",
            "",
            "",
            strategy,
            None,
            False,
            lambda *_: ("", ""),
            history_route=row.conversation,
            history_visibility=row.perception.visibility,
            media_sources=(row.perception,),
            round_trace=trace,
        )
        start = self.heart._schedule_background_images(job, trace.id)
        assert start
        return start, trace

    async def traces(self) -> list[dict[str, object]]:
        await self.heart._wait_for_background_images()
        await self.heart.flush_channel_records()
        return [
            e.metadata["background_images"]
            for e in self.timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
        ]


@pytest_asyncio.fixture
async def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_Rig]:
    path = tmp_path / "synthetic.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    clock = ManualClock(datetime(2026, 12, 6, tzinfo=UTC))
    writer = DatabaseWriteQueue(path)
    timeline = TimelineDatabase(path, clock, write_queue=writer)
    timeline.open()
    store = InboxStore(path, clock, write_queue=writer)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    config = HeartbeatConfig(message_debounce_mode="off")
    settings = SessionSettingsStore(path, clock, config, writer, timeline)
    pictures = _Pictures()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=pictures,
        identity=Identity.model_validate(_IDENTITY),
        config=config,
        vision=VisionConfig(enabled=False),
        session_settings=settings,
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    reads: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        reads.append(item.file_id)
        return pictures.original, "image/png"

    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.platform == "qq")
    heart.set_inbox_attachment_reader(read)
    heart.update_available_organs(_AVAILABLE)
    heart.wake_up()
    try:
        yield _Rig(heart, store, timeline, settings, pictures, reads)
    finally:
        pictures.release.set()
        await heart.shut_down()
        timeline.close()
        writer.close()


@pytest.mark.asyncio
async def test_navigation_invalidates_unsubmitted_same_route_callback(rig: _Rig) -> None:
    old, other, new = rig.add("room"), rig.add("other"), rig.add("room", "return")
    start_a, trace_a = rig.schedule(old)
    start_b, trace_b = rig.schedule(other)
    start_c, trace_c = rig.schedule(new)
    start_a()
    start_b()
    rig.pictures.release.set()
    start_c()
    start_c()
    [saved] = await rig.traces()
    assert trace_a.image_submission_sequence is trace_b.image_submission_sequence is None
    assert saved["submission_sequence"] == trace_c.image_submission_sequence
    assert rig.reads == ["room"] and rig.pictures.calls == 1
    for row in (old, other, new):
        image = rig.store.get_visible_image(row.conversation, row.id, 0)
        assert image and image[2] == (
            InboxImageNote("vlm_direct", "红色横幅") if row == new else None
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["route", "settings", "clear", "detach", "reload", "vlm-off", "pause", "halt"]
)
async def test_revocation_cannot_be_undone_by_immediate_restore(rig: _Rig, change: str) -> None:
    source = rig.add("room")
    other = rig.add("other")
    heart = rig.heart
    start, trace = rig.schedule(source)
    start()
    await asyncio.wait_for(rig.pictures.active.wait(), 2)
    # Changing the foreground window does not cancel the old subscriber.
    heart._navigation.current = PlatformConversationEntry(other.conversation, "新窗口")
    assert not rig.pictures.cancelled.is_set()
    if change == "route":
        heart.set_inbox_route_filter(lambda key: key != source.conversation)
        heart.set_inbox_route_filter(lambda _: True)
    elif change == "settings":
        scope = source.conversation.language_scope_key()
        await rig.settings.set_settings(scope, SessionSettings(enabled=False))
        await rig.settings.set_settings(scope, SessionSettings())
    elif change == "clear":
        cleared = await clear_working_memory(
            heart, source.perception, before_id=source.id + 1, hard=False
        )
        assert source.id in cleared
    elif change == "detach":
        heart.detach_channel("qq")
        heart.attach_channel("qq", lambda _: None)
    elif change == "pause":
        heart.set_maintenance_paused(True)
        heart.set_maintenance_paused(False)
    elif change == "halt":
        assert heart.halt()
        assert heart.resume()
    else:
        if change == "vlm-off":
            heart.update_available_organs(_AVAILABLE - {"vlm"})
        heart.update_available_organs(_AVAILABLE)
    await asyncio.wait_for(rig.pictures.cancelled.wait(), 2)
    [snapshot] = await rig.traces()
    assert snapshot["status"] == "cancelled" and snapshot["inference_count"] == 1
    assert snapshot["submission_sequence"] == trace.image_submission_sequence
    image = rig.store.get_visible_image(source.conversation, source.id, 0)
    assert image and image[2] is None
    assert heart.live_background_image_snapshot(source.conversation) is None
    if change == "reload":
        rig.pictures.release.set()
        retry, updated = rig.schedule(source)
        retry()
        records = await rig.traces()
        assert len(records) == 2 and rig.pictures.calls == 2
        assert updated.image_submission_sequence != trace.image_submission_sequence
        assert {e["status"] for e in records} == {"cancelled", "completed"}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure,count", [("budget", 0), ("provider", 2)])
async def test_terminal_trace_counts_only_reported_provider_attempts(
    rig: _Rig, failure: str, count: int
) -> None:
    rig.pictures.fail = failure
    start, _ = rig.schedule(rig.add("room"))
    start()
    [record] = await rig.traces()
    assert record["status"] == "failed" and record["inference_count"] == count


@pytest.mark.asyncio
async def test_shared_call_keeps_the_other_subscriber_after_navigation_and_clear(
    rig: _Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = rig.add("room"), rig.add("other")
    joined = asyncio.Event()
    worker = rig.heart._background_image_worker
    assert worker

    def record(trace: BackgroundImageTrace) -> None:
        rig.heart._record_background_images(trace)
        if trace.conversation == second.conversation and trace.joined_count:
            joined.set()

    monkeypatch.setattr(worker, "_on_update", record)
    start_a, trace_a = rig.schedule(first)
    start_a()
    await asyncio.wait_for(rig.pictures.active.wait(), 2)
    start_b, trace_b = rig.schedule(second)
    start_b()
    await asyncio.wait_for(joined.wait(), 2)
    assert rig.heart.live_background_image_snapshot(first.conversation)
    assert rig.heart.live_background_image_snapshot(second.conversation)
    await clear_working_memory(rig.heart, first.perception, before_id=first.id + 1, hard=False)
    assert not rig.pictures.cancelled.is_set()
    assert rig.heart.live_background_image_snapshot(first.conversation) is None
    assert rig.heart.live_background_image_snapshot(second.conversation)
    rig.pictures.release.set()
    events = await rig.traces()
    assert rig.pictures.calls == 1
    assert (
        len(events) == 2 and trace_b.image_submission_sequence != trace_a.image_submission_sequence
    )
    completed = next(event for event in events if event["status"] == "completed")
    assert completed["submission_sequence"] == trace_b.image_submission_sequence
    assert completed["joined_count"] == 1 and completed["inference_count"] == 0
    cancelled = next(event for event in events if event["status"] == "cancelled")
    assert cancelled["inference_count"] == 1
    image = rig.store.get_visible_image(second.conversation, second.id, 0)
    assert image and image[2] == InboxImageNote("vlm_direct", "红色横幅")
