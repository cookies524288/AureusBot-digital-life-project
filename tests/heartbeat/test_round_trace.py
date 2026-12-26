"""阶段计时基于单调时钟，且只在收到真实投递回执后记投递用时。"""

import asyncio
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
from aureus.heartbeat.events import EVENT_INNER_MONOLOGUE, EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_main_loop import Factory, ScriptedOrgans, said
from tests.heartbeat.test_thought_deadline import factory as factory
from tests.planner_fixtures import plan_response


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

    harness = factory.make(TimedOrgans("第一段。///第二段。"), split_reply_enabled=True)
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
        "memory_recall_ms": 0,
        "expression_recall_ms": 0,
        "planner_ms": 2000,
        "replyer_ms": 3000,
        "split_ms": 0,
        "channel_wait_ms": 0,
    }
    assert reference.metadata.get("total_end_to_end_ms") is None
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
    assert first_record.metadata["total_end_to_end_ms"] == 6000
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


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True], ids=["complete", "cancel"])
async def test_live_snapshot_includes_suggestion_before_reply_finishes(
    factory: Factory, cancel: bool
) -> None:
    planner_started = asyncio.Event()
    allow_planning = asyncio.Event()
    replyer_started = asyncio.Event()
    allow_reply = asyncio.Event()
    suggestion = {
        "should_reply": True,
        "intent": "",
        "reason": "对方在等确认",
        "monologue": "我想先确认收到 再问下一步",
        "length": "短",
    }

    class WaitingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                planner_started.set()
                await allow_planning.wait()
                return plan_response(
                    request,
                    {
                        "reply": True,
                        "intent": suggestion["intent"],
                        "reason": suggestion["reason"],
                        "monologue": "我想先确认收到 再问下一步",
                        "length": suggestion["length"],
                    },
                )
            if request.organ_id == "replyer":
                replyer_started.set()
                await allow_reply.wait()
            return await super().call(request)

    harness = factory.make(WaitingOrgans("合成回复"))
    heartbeat = harness.heartbeat
    heartbeat.wake_up()
    assert heartbeat.submit(said("只作为规划输入，不出现在建议"))
    await heartbeat.beat()
    try:
        await asyncio.wait_for(planner_started.wait(), 2)
        before = heartbeat.live_round_snapshot()
        assert before is not None and before["suggestion"] is None
        allow_planning.set()
        await asyncio.wait_for(replyer_started.wait(), 2)
        current = heartbeat.live_round_snapshot()
        assert current is not None and current["id"] == before["id"]
        assert current["suggestion"] == suggestion
        assert harness.records(EVENT_REPLY_REFERENCE) == []
        assert harness.sent == []
        if cancel:
            assert heartbeat.cognitive_state and heartbeat.cognitive_state.current_task
            heartbeat.set_maintenance_paused(True)
            assert not heartbeat.cognitive_state.current_task
        else:
            allow_reply.set()
            await heartbeat.wait_for_thought()
        await heartbeat.beat()
        assert heartbeat.live_round_snapshot() is None
        if cancel:
            assert harness.sent == [] and harness.records(EVENT_REPLY_REFERENCE) == []
        else:
            [record] = harness.records(EVENT_REPLY_REFERENCE)
            assert record.content == "建议回复\n依据：对方在等确认\n建议篇幅：短"
            [entry] = harness.records(EVENT_INNER_MONOLOGUE)
            assert record.metadata["reply_monologue_event_id"] == entry.id
            assert entry.content == suggestion["monologue"]
            assert entry.content not in str(record.metadata) + record.content

        planner_started.clear()
        allow_planning.clear()
        if cancel:
            heartbeat.set_maintenance_paused(False)
            assert heartbeat.cognitive_state and not heartbeat.cognitive_state.current_task
        assert heartbeat.submit(said("下一轮合成来信"))
        await heartbeat.beat()
        await asyncio.wait_for(planner_started.wait(), 2)
        following = heartbeat.live_round_snapshot()
        assert following is not None and following["suggestion"] is None
    finally:
        allow_planning.set()
        allow_reply.set()
        await heartbeat.wait_for_thought()


@pytest.mark.asyncio
async def test_silence_suggestion_is_distinct_from_no_plan(factory: Factory) -> None:
    class SilentOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.organ_id != "replyer"
            if request.context.get("task") == "plan":
                return plan_response(request, {"reply": False})
            return await super().call(request)

    harness = factory.make(SilentOrgans())
    heartbeat = harness.heartbeat
    heartbeat.wake_up()
    assert heartbeat.submit(said("不要求回复的合成来信"))
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    current = heartbeat.live_round_snapshot()
    assert current is not None and current["suggestion"] == {
        "should_reply": False,
        "intent": "",
        "reason": "",
        "monologue": "",
        "length": None,
    }
    await heartbeat.beat()
    [record] = harness.records(EVENT_REPLY_REFERENCE)
    assert record.content == "建议不回复"
    assert harness.sent == [] and heartbeat.live_round_snapshot() is None


def test_round_wait_reports_only_debounce_window_not_later_queue_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 11)
    timing = round_timing.RoundTiming(queued_at=5, debounce_until=7)
    assert timing.metadata() == {
        "inbox_wait_ms": 6000,
        "debounce_ms": 2000,
        "channel_wait_ms": 0,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("next_id", [8, 11])
async def test_background_trace_persists_only_terminal_status_at_original_round(
    factory: Factory,
    next_id: int,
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

    # A newer inbox round can have a smaller ID than a timeline notice.
    current = replace(running, conversation=second, round_id=next_id)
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
    assert (old.metadata["round_id"], new.metadata["round_id"]) == (10, next_id)
    assert old.metadata["background_images"] == terminal.snapshot()
    assert new.metadata["background_images"] == cancelled.snapshot()
    assert old.visibility is new.visibility is VisibilityScope.GROUP
    assert "organ_calls" not in old.metadata and "total_first_token_ms" not in old.metadata
    assert heartbeat.live_background_image_snapshot() is None


@pytest.mark.asyncio
async def test_round_metadata_carries_retrieval_subphases(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aureus.heartbeat.conversation_recall import ConversationRecall

    now = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    heuristic = ConversationRecall._heuristic_for_plan
    expression = ConversationRecall._expression_reference

    async def timed_heuristic(self, *args, **kwargs):
        nonlocal now
        now += 0.125
        return await heuristic(self, *args, **kwargs)

    async def timed_expression(self, *args, **kwargs):
        nonlocal now
        now += 0.25
        return await expression(self, *args, **kwargs)

    monkeypatch.setattr(ConversationRecall, "_heuristic_for_plan", timed_heuristic)
    monkeypatch.setattr(ConversationRecall, "_expression_reference", timed_expression)
    harness = factory.make(ScriptedOrgans("合成回复"))
    heartbeat = harness.heartbeat
    heartbeat.attach_channel("web", harness.sent.append)
    heartbeat.wake_up()
    assert heartbeat.submit(said("合成计时消息"))
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    [reference] = harness.records(EVENT_REPLY_REFERENCE)
    assert reference.metadata["stage_timings"]["memory_recall_ms"] == 125
    assert reference.metadata["stage_timings"]["expression_recall_ms"] == 250
    [sent] = harness.sent
    assert sent.confirm_delivery is not None
    sent.confirm_delivery()
    await heartbeat.beat()
    [delivered] = harness.records(EVENT_REPLY_DELIVERED)
    assert delivered.metadata["stage_timings"]["memory_recall_ms"] == 125
    assert delivered.metadata["stage_timings"]["expression_recall_ms"] == 250
    assert delivered.metadata["total_first_token_ms"] == 375


@pytest.mark.asyncio
async def test_background_trace_scopes_submissions_with_colliding_round_ids(
    factory: Factory,
) -> None:
    harness = factory.make()
    heart = harness.heartbeat
    heart.wake_up()
    first = ConversationKey("qq", "fixture", "group", "one")
    other = replace(first, recipient_id="two")
    original = BackgroundImageTrace(
        first, 7, VisibilityScope.GROUP, 1, "running", submission_sequence=11, inference_count=1
    )
    joined = replace(
        original, conversation=other, submission_sequence=12, inference_count=0, joined_count=1
    )
    latest = replace(original, submission_sequence=13, inference_count=0, cache_hit_count=1)
    heart._record_background_images(original)
    heart._record_background_images(latest)
    heart._record_background_images(joined)
    heart._record_background_images(replace(original, duration_ms=24))
    assert heart.live_background_image_snapshot() == latest.snapshot()
    assert heart.live_background_image_snapshot(first) == latest.snapshot()
    assert heart.live_background_image_snapshot(other) == joined.snapshot()
    heart._record_background_images(replace(original, status="cancelled"))
    assert heart.live_background_image_snapshot(first) == latest.snapshot()
    heart._record_background_images(replace(latest, status="completed"))
    assert heart.live_background_image_snapshot(first) is None
    assert heart.live_background_image_snapshot(other) == joined.snapshot()
    heart._record_background_images(replace(joined, status="completed"))
    capacity = replace(
        original,
        status="failed",
        reason_code="capacity",
        image_count=0,
        inference_count=0,
        submission_sequence=14,
    )
    heart._record_background_images(capacity)
    await heart.flush_channel_records()
    assert heart.live_background_image_snapshot() is None
    traces = [
        event.metadata["background_images"] for event in harness.records(EVENT_BACKGROUND_IMAGES)
    ]
    assert [trace["submission_sequence"] for trace in traces] == [11, 13, 12, 14]
    assert [trace["inference_count"] for trace in traces] == [1, 0, 0, 0]
    assert [trace["joined_count"] for trace in traces] == [0, 0, 1, 0]
    assert [trace["cache_hit_count"] for trace in traces] == [0, 1, 0, 0]
    assert traces[-1]["reason_code"] == "capacity"
