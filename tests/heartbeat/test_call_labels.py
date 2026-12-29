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

    def __init__(self, result: OrganResponse | BaseException) -> None:
        self._result = result

    async def call(self, request: OrganRequest) -> OrganResponse:
        if isinstance(self._result, BaseException):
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
            FakeCaller(OrganResponse("replyer", "好的")),
            request("replyer", "expression_selection"),
        )
    [call] = timing.calls
    assert call.label == "回复器"


@pytest.mark.asyncio
async def test_failed_fast_model_keeps_task_label() -> None:
    timing = RoundTiming(queued_at=0.0)
    error = OrganCallError("fast_model", ["合成失败"])
    with current_trace(timing), pytest.raises(OrganCallError):
        await observed_organ_call(FakeCaller(error), request("fast_model", "expression_selection"))
    [call] = timing.calls
    assert (call.label, call.status, call.reason) == ("表达选择", "failed", "调用失败")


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


def test_reranker_has_its_own_label() -> None:
    from aureus.heartbeat.round_trace import _label_for

    assert _label_for(request("reranker")) == "重排序"


@pytest.mark.asyncio
async def test_cancelled_call_is_not_recorded_as_failed() -> None:
    from aureus.organs import OrganCallCancelled
    from tests.safety.test_gateway import make_attempt

    timing = RoundTiming(queued_at=0.0)
    error = OrganCallCancelled((make_attempt(10, 12, succeeded=True),))
    with current_trace(timing), pytest.raises(asyncio.CancelledError):
        await observed_organ_call(FakeCaller(error), request("planner"))
    [call] = timing.calls
    assert (call.status, call.reason) == ("cancelled", "")
    assert call.duration_ms is not None
    assert timing.calls_snapshot()[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_plain_cancellation_before_any_attempt_is_cancelled_too() -> None:
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing), pytest.raises(asyncio.CancelledError):
        await observed_organ_call(FakeCaller(asyncio.CancelledError()), request("replyer"))
    [call] = timing.calls
    assert (call.status, call.reason) == ("cancelled", "")


@pytest.mark.asyncio
async def test_cancelled_call_through_gateway_adds_no_failure(harness: Harness) -> None:
    from aureus.organs import OrganCallCancelled
    from aureus.organs.llm_adapter import CALL_CANCELLED_REASON
    from aureus.safety.gateway import EVENT_CALL_FAILED
    from tests.safety.test_gateway import make_attempt

    class Interrupted:
        organ_id = "replyer"

        async def process(self, request: OrganRequest) -> OrganResponse:
            raise OrganCallCancelled(
                (make_attempt(10, 12, succeeded=True, failure_reason=CALL_CANCELLED_REASON),)
            )

    harness.bus.register(Interrupted())
    timing = RoundTiming(queued_at=0.0)
    with current_trace(timing), pytest.raises(asyncio.CancelledError):
        await observed_organ_call(harness.build(), request("replyer"))
    [call] = timing.calls
    assert call.status == "cancelled"
    assert harness.events(EVENT_CALL_FAILED) == []
    assert harness.ledger.latest_entries(1)[0].succeeded
