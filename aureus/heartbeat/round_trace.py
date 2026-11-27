"""对话轮次的器官调用观测；没有轮次上下文时完全旁路。"""

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Protocol

from aureus.heartbeat.round_timing import RoundCall, RoundTiming, timing_now
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError, SafetyGateway

CURRENT_TRACE: ContextVar[Any | None] = ContextVar("aureus_current_round_trace", default=None)

_LABELS = {
    "judge": "判断",
    "planner": "规划",
    "replyer": "回复器",
    "fast_model": "分段",
    "text_embedding": "文本向量",
    "image_embedding": "图片向量",
    "vlm": "视觉识别",
}


def _model_name(response: object) -> str:
    metadata = getattr(response, "metadata", {})
    if isinstance(metadata, dict) and isinstance(model := metadata.get("model"), str):
        return model
    attempts = getattr(response, "attempts", ())
    if attempts:
        model = getattr(attempts[-1], "model", "")
        return model if isinstance(model, str) else ""
    return ""


def _error_model(error: BaseException) -> str:
    attempts = getattr(error, "attempts", ())
    if attempts:
        model = getattr(attempts[-1], "model", "")
        return model if isinstance(model, str) else ""
    return ""


class OrganCaller(Protocol):
    """向实际接入的器官调用器发出请求；正式运行时是安全网关。"""

    async def call(self, request: OrganRequest) -> OrganResponse:
        """经过安全检查后调用器官。"""
        ...


def instrument_organ_calls(
    caller: OrganCaller,
) -> Callable[[OrganRequest], Awaitable[OrganResponse]]:
    """记录当前 ContextVar 轮次的器官调用，不改变调用结果和异常。"""

    async def observed(request: OrganRequest) -> OrganResponse:
        trace = CURRENT_TRACE.get()
        timing: RoundTiming | None = getattr(trace, "timing", None)
        if timing is None:
            return await caller.call(request)
        label = _LABELS.get(request.organ_id, request.organ_id)
        entry: RoundCall | None = None
        ended: float | None = None

        @contextmanager
        def measure() -> Iterator[None]:
            nonlocal entry, ended
            entry = timing.begin_call(request.organ_id, label)
            try:
                yield
            except BaseException:
                ended = timing_now()
                timing.finish_call(entry, status="failed", reason="调用出错", ended=ended)
                raise
            else:
                ended = timing_now()
                timing.finish_call(entry, ended=ended)

        try:
            if isinstance(caller, SafetyGateway):
                response = await caller.call(request, measurement=measure())
            else:
                with measure():
                    response = await caller.call(request)
        except CallRejectedError as error:
            if entry is None:
                timing.reject_before_call(request.organ_id, label, error.reason)
            else:
                timing.finish_call(entry, model=_error_model(error), status="rejected",
                                   reason=error.reason, ended=ended)
            raise
        except OrganCallError as error:
            if entry is not None:
                timing.finish_call(entry, model=_error_model(error), status="failed",
                                   reason="调用失败", ended=ended)
            raise
        except BaseException:
            if entry is not None:
                timing.finish_call(entry, status="failed", reason="调用出错", ended=ended)
            raise
        if entry is not None:
            timing.finish_call(entry, model=_model_name(response), ended=ended)
        return response

    return observed
