"""对话轮次的器官调用观测；没有轮次上下文时完全旁路。"""

from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from aureus.heartbeat.round_timing import RoundTiming
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError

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


def instrument_organ_calls(
    call: Callable[[OrganRequest], Awaitable[OrganResponse]],
) -> Callable[[OrganRequest], Awaitable[OrganResponse]]:
    """记录当前 ContextVar 轮次的器官调用，不改变调用结果和异常。"""

    async def observed(request: OrganRequest) -> OrganResponse:
        trace = CURRENT_TRACE.get()
        timing: RoundTiming | None = getattr(trace, "timing", None)
        if timing is None:
            return await call(request)
        entry = timing.begin_call(request.organ_id, _LABELS.get(request.organ_id, request.organ_id))
        try:
            response = await call(request)
        except CallRejectedError as error:
            timing.finish_call(
                entry,
                model=_error_model(error),
                status="rejected",
                reason=error.reason,
            )
            raise
        except OrganCallError as error:
            timing.finish_call(
                entry,
                model=_error_model(error),
                status="failed",
                reason="调用失败",
            )
            raise
        except BaseException:
            timing.finish_call(entry, status="failed", reason="调用出错")
            raise
        timing.finish_call(entry, model=_model_name(response))
        return response

    return observed
