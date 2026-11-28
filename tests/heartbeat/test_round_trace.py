"""阶段计时基于单调时钟，且只在收到真实投递回执后记投递用时。"""

from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.heartbeat import (
    EVENT_BACKGROUND_IMAGES,
    EVENT_REPLY_REFERENCE,
    BackgroundImageTrace,
    MessageKind,
    Perception,
    TrustLevel,
    round_timing,
)
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_main_loop import Factory, ScriptedOrgans
from tests.heartbeat.test_thought_deadline import factory as factory


@pytest.mark.asyncio
async def test_stage_timings_present_and_monotonic(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monotonic = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: monotonic)

    class TimedOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            nonlocal monotonic
            if request.organ_id == "planner":
                monotonic += 2
            elif request.organ_id == "replyer":
                monotonic += 3
            return await super().call(request)

    harness = factory.make(
        TimedOrgans("第一段。<n>第二段。"), split_reply_enabled=True, reply_split_mode="explicit"
    )
    heartbeat = harness.heartbeat
    heartbeat.attach_channel("web", harness.sent.append)
    heartbeat.wake_up()
    assert heartbeat.submit(
        Perception(
            channel="web",
            sender_id="fake",
            content="收到后分两段回复。",
            visibility=VisibilityScope.USER_ONLY,
            trust=TrustLevel.VERIFIED_USER,
        )
    )
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    [reference] = harness.records(EVENT_REPLY_REFERENCE)
    before_delivery = reference.metadata["stage_timings"]
    assert before_delivery == {
        "inbox_wait_ms": 0,
        "debounce_ms": 0,
        "context_ms": 0,
        "planner_ms": 2000,
        "replyer_ms": 3000,
        "split_ms": 0,
    }
    [first] = harness.sent
    assert first.kind is MessageKind.REPLY and first.confirm_delivery is not None
    assert harness.records(EVENT_REPLY_DELIVERED) == []
    monotonic += 1
    first.confirm_delivery()
    first.confirm_delivery()
    monotonic += 0.25
    await heartbeat.beat()
    [first_record] = harness.records(EVENT_REPLY_DELIVERED)
    assert first_record.metadata["stage_timings"] == {**before_delivery, "first_delivery_ms": 6000}
    assert first_record.metadata["total_first_token_ms"] == 6000
    assert first_record.metadata["organ_calls"] == reference.metadata["organ_calls"]
    assert "actions" not in first_record.metadata

    harness.clock.advance(timedelta(seconds=3600))
    await heartbeat.beat()
    second = harness.sent[-1]
    assert second.content == "第二段。" and second.confirm_delivery is not None
    monotonic += 0.25
    second.confirm_delivery()
    monotonic += 1
    await heartbeat.beat()
    _, last_record = harness.records(EVENT_REPLY_DELIVERED)
    assert last_record.metadata["total_first_token_ms"] == 6000
    assert last_record.metadata["stage_timings"] == {
        **before_delivery,
        "first_delivery_ms": 6000,
        "last_delivery_ms": 6500,
    }
    assert harness.records(EVENT_REPLY_REFERENCE)[0].metadata["stage_timings"] == before_delivery


def test_round_wait_reports_only_debounce_window_not_later_queue_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 11)
    timing = round_timing.RoundTiming(queued_at=5, debounce_until=7)
    assert timing.metadata() == {"inbox_wait_ms": 6000, "debounce_ms": 2000}


@pytest.mark.asyncio
async def test_background_trace_persists_only_terminal_status_at_original_round(
    factory: Factory,
) -> None:
    harness = factory.make()
    heartbeat = harness.heartbeat
    heartbeat.wake_up()
    first = ConversationKey("qq", "fixture", "group", "one")
    second = replace(first, recipient_id="two")
    running = BackgroundImageTrace(first, 10, VisibilityScope.GROUP, 2, "running", 18)
    heartbeat._record_background_images(replace(running, image_count=0))
    assert heartbeat.live_background_image_snapshot() is None
    heartbeat._record_background_images(running)
    await heartbeat.flush_channel_records()
    assert harness.records(EVENT_BACKGROUND_IMAGES) == []
    assert heartbeat.live_background_image_snapshot(first) == running.snapshot()
    assert heartbeat.live_background_image_snapshot(second) is None
    assert heartbeat.live_round_snapshot() is None

    current = replace(running, conversation=second, round_id=11)
    terminal = replace(running, status="failed", reason="描述失败", duration_ms=80)
    heartbeat._record_background_images(current)
    heartbeat._record_background_images(terminal)
    assert heartbeat.live_background_image_snapshot(second) == current.snapshot()
    assert heartbeat.live_background_image_snapshot(first) is None
    await heartbeat.shut_down(finalize=False)
    cancelled = replace(current, status="cancelled", reason="后台任务已取消")
    heartbeat._record_background_images(cancelled)
    await heartbeat.finalize_shutdown()

    old, new = harness.records(EVENT_BACKGROUND_IMAGES)
    assert (old.metadata["round_id"], new.metadata["round_id"]) == (10, 11)
    assert old.metadata["background_images"] == terminal.snapshot()
    assert new.metadata["background_images"] == cancelled.snapshot()
    assert old.visibility is new.visibility is VisibilityScope.GROUP
    assert "organ_calls" not in old.metadata and "total_first_token_ms" not in old.metadata
    assert heartbeat.live_background_image_snapshot() is None
