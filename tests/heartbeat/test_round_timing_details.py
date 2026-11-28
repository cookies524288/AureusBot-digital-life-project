"""3.76 调用详情数据结构的离线测试。"""

from aureus.heartbeat import round_timing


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
    assert timing.metadata() == {"inbox_wait_ms": 6000, "debounce_ms": 2000}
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
