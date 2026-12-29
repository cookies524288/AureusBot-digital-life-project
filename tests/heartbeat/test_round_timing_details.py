"""3.76 调用详情数据结构的离线测试。"""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from aureus.heartbeat import round_timing
from aureus.heartbeat.heartbeat_inbox import _received_wait_seconds
from aureus.heartbeat.round_trace import (
    begin_media_wait,
    observed_organ_call,
    record_caption_origins,
    record_media_wait,
)
from aureus.organs import KeyResolver, LLMOrgan, MediaUpdate, OrganRequest, VisionImage
from tests.heartbeat.test_call_labels import current_trace
from tests.organs.test_vision_messages import _forbid_remote, _result, route
from tests.safety.test_gateway import Harness
from tests.safety.test_gateway import harness as harness


def test_total_first_token_excludes_queue_wait_without_double_counting_debounce(
    monkeypatch,
) -> None:
    values = iter([9.2, 12.3])
    monkeypatch.setattr(round_timing, "monotonic", lambda: next(values))
    timing = round_timing.RoundTiming(queued_at=8.0, debounce_until=8.8)
    assert timing.total_first_token_ms() is None
    timing.observe_delivery(1, 1)
    assert timing.total_first_token_ms() == 3100


def test_first_token_example_counts_only_queue_wait(monkeypatch) -> None:
    values = iter([11.0, 15.0])
    monkeypatch.setattr(round_timing, "monotonic", lambda: next(values))
    timing = round_timing.RoundTiming(queued_at=5.0, debounce_until=7.0)
    assert timing.metadata() == {
        "inbox_wait_ms": 6000,
        "debounce_ms": 2000,
        "channel_wait_ms": 0,
    }
    timing.observe_delivery(1, 1)
    assert timing.total_first_token_ms() == 4000


def test_first_token_is_zero_when_queue_wait_exceeds_elapsed_time(monkeypatch) -> None:
    values = iter([11.0, 10.0])
    monkeypatch.setattr(round_timing, "monotonic", lambda: next(values))
    timing = round_timing.RoundTiming(queued_at=5.0, debounce_until=7.0)
    timing.observe_delivery(1, 1)
    assert timing.total_first_token_ms() == 0


def test_total_is_zero_when_stage_missing(monkeypatch) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 10.0)
    timing = round_timing.RoundTiming(queued_at=10.0)
    assert timing.total_first_token_ms() is None


def test_channel_wait_and_end_to_end(monkeypatch) -> None:
    values = iter([5.0, 7.5])
    monkeypatch.setattr(round_timing, "monotonic", lambda: next(values))
    timing = round_timing.RoundTiming(queued_at=5.0, channel_wait_ms=2500)
    assert timing.metadata()["channel_wait_ms"] == 2500
    assert timing.total_end_to_end_ms() is None
    timing.observe_delivery(1, 1)
    metadata = timing.metadata()
    assert timing.total_end_to_end_ms() == 2500 + metadata["first_delivery_ms"]


def test_total_end_to_end_none_before_delivery(monkeypatch) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 10.0)
    timing = round_timing.RoundTiming(queued_at=10.0, channel_wait_ms=500)
    assert timing.total_end_to_end_ms() is None


def test_call_records_keep_failures_and_missing_durations(monkeypatch) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 1.0)
    timing = round_timing.RoundTiming(queued_at=1.0)
    failed = timing.begin_call("planner", "规划", started=2.0)
    round_timing.RoundTiming.finish_call(
        failed, model="planner-test", status="failed", reason="合成失败", ended=2.25
    )
    skipped = round_timing.RoundCall("replyer", "回复器", status="rejected")
    timing.calls.append(skipped)
    tool = timing.begin_tool("query_memory", started=3.0)
    round_timing.RoundTiming.finish_tool(tool, status="rejected", reason="无权限", ended=3.4)
    assert timing.calls_snapshot() == [
        {
            "organ": "planner",
            "label": "规划",
            "model": "planner-test",
            "status": "failed",
            "duration_ms": 250,
            "reason": "合成失败",
        },
        {
            "organ": "replyer",
            "label": "回复器",
            "model": "",
            "status": "rejected",
            "duration_ms": None,
            "reason": "",
        },
    ]
    assert timing.tools_snapshot() == [
        {"action": "query_memory", "status": "rejected", "duration_ms": 400, "reason": "无权限"}
    ]


def test_running_call_snapshot_has_elapsed_without_fabricating_completion(monkeypatch) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 1.0)
    timing = round_timing.RoundTiming(queued_at=1.0)
    call = timing.begin_call("replyer", "回复器", started=2.0)
    assert call.snapshot(now=2.125)["status"] == "running"
    assert call.snapshot(now=2.125)["duration_ms"] == 125
    assert call.duration_ms is None


def test_heard_received_wait_clamps_to_wake_time() -> None:
    woke = datetime(2026, 12, 8, tzinfo=UTC)
    received = woke - timedelta(days=1)
    queued = woke + timedelta(seconds=2)
    assert _received_wait_seconds(received, queued, woke) == 2
    assert _received_wait_seconds(woke, queued, None) == 2
    assert _received_wait_seconds(queued, woke, None) == 0
    assert _received_wait_seconds(None, queued, woke) == 0


def test_round_timing_includes_retrieval_subphases(monkeypatch) -> None:
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)
    assert "expression_recall_ms" not in timing.metadata()
    assert "memory_recall_ms" not in timing.metadata()
    with timing.phase("context_ms"), timing.phase("memory_recall_ms"):
        now += 0.125
    with timing.phase("replyer_ms"):
        with timing.phase("expression_recall_ms"):
            now += 0.25
        now += 0.5
    timing.observe_delivery(1, 1)
    assert timing.metadata()["memory_recall_ms"] == 125
    assert timing.metadata()["expression_recall_ms"] == 250
    assert timing.metadata()["context_ms"] == 125
    assert timing.metadata()["replyer_ms"] == 750
    assert timing.total_first_token_ms() == 875
    assert timing.total_end_to_end_ms() == 875


def test_cancelled_call_and_tool_keep_their_status_and_duration(monkeypatch) -> None:
    monkeypatch.setattr(round_timing, "monotonic", lambda: 1.0)
    timing = round_timing.RoundTiming(queued_at=1.0)
    call = timing.begin_call("replyer", "回复器", started=2.0)
    round_timing.RoundTiming.finish_call(call, status="cancelled", ended=2.3)
    tool = timing.begin_tool("query_memory", started=3.0)
    round_timing.RoundTiming.finish_tool(tool, status="cancelled", ended=3.2)
    assert timing.calls_snapshot()[0]["status"] == "cancelled"
    assert timing.calls_snapshot()[0]["duration_ms"] == 300
    assert timing.tools_snapshot() == [
        {"action": "query_memory", "status": "cancelled", "duration_ms": 200, "reason": ""}
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "replyer"])
async def test_route_attempts_keep_provider_time_separate_from_wait_and_debounce(
    role: str,
    monkeypatch: pytest.MonkeyPatch,
    harness: Harness,
) -> None:
    now = 10.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=8.0, debounce_until=9.0)

    async def prepare(*, visual: bool) -> MediaUpdate:
        nonlocal now
        if visual:
            record_media_wait("skipped", 0, "visual")
            record_caption_origins(["catalog", "direct", "catalog", "private"])
        else:
            begin_media_wait()
            now += 0.4
            assert timing.metadata()["media_wait_ms"] == 400
            now += 0.9
            record_media_wait("ready", 1300)
            record_caption_origins(["exact", "legacy"])
        now += 0.01
        return MediaUpdate("private")

    observed: list[int] = []

    def provider(request: httpx.Request) -> httpx.Response:
        nonlocal now
        body = json.loads(request.content)
        if body["model"] == "first":
            assert isinstance(body["messages"][-1]["content"], str)
            # A late result must not revise the observed input or wait.
            record_caption_origins(["direct"])
            record_media_wait("invalidated", 1700)
            now += 0.25
            return httpx.Response(400, json={"error": {"message": "fixture"}})
        assert body["model"] == "second"
        assert sum(part["type"] == "image_url" for part in body["messages"][-1]["content"]) == 2
        now += 0.5
        return _result()

    harness.bus.register(
        LLMOrgan(
            role,
            [route("first", False), route("second", True)],
            KeyResolver(harness.db_path.parent / "absent", {}),
            _forbid_remote,
            transport=httpx.MockTransport(provider),
            token_counter=lambda _: 7,
        )
    )
    request = OrganRequest(
        role,
        "private",
        prepare_media=prepare,
        observe_dispatch=lambda _messages, _tools, images: observed.append(len(images)),
        vision_images=(
            VisionImage(b"1", "image/png", 1, "合成", tier="thumbnail"),
            VisionImage(b"2", "image/png", 2, "合成", tier="high"),
        ),
    )
    phase = "planner_ms" if role == "planner" else "replyer_ms"
    with current_trace(timing), timing.phase(phase):
        await observed_organ_call(harness.build(), request)
    assert observed == [0, 2]
    assert request.observe_media_attempt is None
    assert timing.metadata()["media_wait_ms"] == 1300
    assert timing.metadata()["debounce_ms"] == 1000
    assert timing.metadata()[phase] == 2070
    timing.observe_delivery(1, 1)
    assert timing.total_first_token_ms() == 2070
    [call] = timing.calls_snapshot()
    assert call["duration_ms"] == 2070 and call["model"] == "second"
    assert call["media_attempts"] == [
        {
            "model": "first",
            "visual": False,
            "dispatched": True,
            "status": "failed",
            "images_sent": 0,
            "high_detail_sent": 0,
            "provider_ms": 250,
            "caption_origins": ["exact", "legacy"],
            "media_wait_ms": 1300,
            "wait_outcome": "ready",
        },
        {
            "model": "second",
            "visual": True,
            "dispatched": True,
            "status": "completed",
            "images_sent": 2,
            "high_detail_sent": 1,
            "provider_ms": 500,
            "caption_origins": ["catalog", "direct"],
            "media_wait_ms": 0,
            "wait_outcome": "skipped",
            "skip_reason": "visual",
        },
    ]
    assert "private" not in str(call)


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [True, False])
async def test_media_interruption_before_dispatch_never_claims_input_or_provider_time(
    monkeypatch: pytest.MonkeyPatch, cancel: bool, harness: Harness
) -> None:
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(queued_at=now)

    async def prepare(*, visual: bool) -> MediaUpdate:
        nonlocal now
        begin_media_wait()
        now += 0.4
        record_caption_origins(["direct"])
        if cancel:
            raise asyncio.CancelledError()
        record_media_wait("invalidated", 400)
        raise ValueError("private")

    def unexpected(_request: httpx.Request) -> httpx.Response:
        raise AssertionError

    harness.bus.register(
        LLMOrgan(
            "replyer",
            [route("first", False)],
            KeyResolver(harness.db_path.parent / "absent", {}),
            _forbid_remote,
            transport=httpx.MockTransport(unexpected),
            token_counter=lambda _: 7,
        )
    )
    request = OrganRequest("replyer", "private", prepare_media=prepare)
    with current_trace(timing), pytest.raises(asyncio.CancelledError if cancel else ValueError):
        await observed_organ_call(harness.build(), request)
    assert not harness.ledger.latest_entries(5)
    assert timing.metadata()["media_wait_ms"] == 400
    assert timing.calls[0].status == "cancelled"
    assert timing.calls[0].reason == ("" if cancel else "输入已作废")
    assert timing.calls_snapshot()[0]["media_attempts"] == [
        {
            "model": "first",
            "visual": False,
            "dispatched": False,
            "status": "cancelled",
            "media_wait_ms": 400,
            "wait_outcome": "cancelled" if cancel else "invalidated",
        }
    ]
