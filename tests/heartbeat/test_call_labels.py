"""3.97：调用详情按实际任务区分 fast_model 的标签（D181）。"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from aureus.common import SafetyConfig
from aureus.heartbeat.round_timing import RoundTiming
from aureus.heartbeat.round_trace import CURRENT_TRACE, observed_organ_call
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError, PermissionDeniedError
from tests.safety.test_gateway import Harness, ok
from tests.safety.test_gateway import harness as harness


class FakeCaller:
    """返回预设响应或抛出预设异常，不访问真实器官。"""

    def __init__(self, result: OrganResponse | Exception) -> None:
        self._result = result

    async def call(self, request: OrganRequest) -> OrganResponse:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def request(organ_id: str, task: str | None = None) -> OrganRequest:
    context = {} if task is None else {"task": task}
    return OrganRequest(organ_id=organ_id, prompt="合成提示词", context=context)


@contextmanager
def current_trace(timing: RoundTiming) -> Iterator[None]:
    token = CURRENT_TRACE.set(SimpleNamespace(timing=timing))
    try:
        yield
    finally:
        CURRENT_TRACE.reset(token)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("task", "expected"),
    [
        ("reply_segments", "分段"),
        ("expression_selection", "表达选择"),
        (None, "快速模型"),
        ("unknown", "快速模型"),
    ],
)
async def test_fast_model_label_follows_task(task: str | None, expected: str) -> None:
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing):
        await observed_organ_call(
            FakeCaller(OrganResponse("fast_model", "好的")), request("fast_model", task)
        )
    [call] = timing.calls
    assert call.label == expected
    assert call.status == "completed"
    assert timing.calls_snapshot()[0]["label"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("organ_id", "expected"),
    [("judge", "判断"), ("planner", "规划"), ("replyer", "回复器")],
)
async def test_other_organ_labels_unchanged(organ_id: str, expected: str) -> None:
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing):
        await observed_organ_call(FakeCaller(OrganResponse(organ_id, "好的")), request(organ_id))
    [call] = timing.calls
    assert call.label == expected


@pytest.mark.asyncio
async def test_task_does_not_change_non_fast_model_label() -> None:
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing):
        await observed_organ_call(
            FakeCaller(OrganResponse("replyer", "好的")), request("replyer", "reply_segments")
        )
    [call] = timing.calls
    assert call.label == "回复器"


@pytest.mark.asyncio
async def test_failed_fast_model_keeps_task_label() -> None:
    timing = RoundTiming(queued_at=0.0)
    error = OrganCallError("fast_model", ["合成失败"])
    with current_trace(timing), pytest.raises(OrganCallError):
        await observed_organ_call(FakeCaller(error), request("fast_model", "reply_segments"))
    [call] = timing.calls
    assert (call.label, call.status, call.reason) == ("分段", "failed", "调用失败")


@pytest.mark.asyncio
async def test_rejected_fast_model_keeps_task_label() -> None:
    timing = RoundTiming(queued_at=0.0)
    error = CallRejectedError("fast_model", "合成拒绝")
    with current_trace(timing), pytest.raises(CallRejectedError):
        await observed_organ_call(FakeCaller(error), request("fast_model", "expression_selection"))
    [call] = timing.calls
    assert (call.label, call.status, call.reason) == ("表达选择", "rejected", "合成拒绝")


@pytest.mark.asyncio
async def test_rejected_before_call_fast_model_keeps_task_label(harness: Harness) -> None:
    harness.add_organ([ok(organ_id="fast_model")], organ_id="fast_model")
    gateway = harness.build(SafetyConfig(max_concurrent_organ_calls=1))
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing):
        async with gateway._call_permits:
            pending = asyncio.create_task(
                observed_organ_call(gateway, request("fast_model", "expression_selection"))
            )
            await asyncio.sleep(0)
            harness.emergency_stop.engage("合成急停")
        with pytest.raises(PermissionDeniedError):
            await pending
    [call] = timing.calls
    assert call.label == "表达选择"
    assert call.status == "rejected"


@pytest.mark.asyncio
async def test_one_round_keeps_expression_selection_and_segments_distinct() -> None:
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing):
        caller = FakeCaller(OrganResponse("fast_model", "好的"))
        await observed_organ_call(caller, request("fast_model", "expression_selection"))
        await observed_organ_call(caller, request("fast_model", "reply_segments"))
    assert [call["label"] for call in timing.calls_snapshot()] == ["表达选择", "分段"]
