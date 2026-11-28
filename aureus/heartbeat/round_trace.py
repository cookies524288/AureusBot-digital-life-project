"""对话轮次的器官调用观测；没有轮次上下文时完全旁路。"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Protocol

from aureus.heartbeat.round_timing import RoundCall, RoundTiming
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError, SafetyGateway

CURRENT_TRACE: ContextVar[Any | None] = ContextVar("aureus_current_round_trace", default=None)

_LABELS = {
    "judge": "判断",
    "planner": "规划",
    "replyer": "回复器",
    "text_embedding": "文本向量",
    "image_embedding": "图片向量",
    "vlm": "视觉识别",
}

# fast_model 同时承担表达选择和回复分段两个任务，只能按请求里的任务区分（D181）。
_TASK_LABELS = {
    "expression_selection": "表达选择",
    "reply_segments": "分段",
}


def _label_for(request: OrganRequest) -> str:
    """返回调用详情使用的中文标签，不把请求内容写进标签。"""
    if request.organ_id == "fast_model":
        task = request.context.get("task")
        if isinstance(task, str) and (task_label := _TASK_LABELS.get(task)) is not None:
            return task_label
        return "快速模型"
    return _LABELS.get(request.organ_id, request.organ_id)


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


async def observed_organ_call(caller: OrganCaller, request: OrganRequest) -> OrganResponse:
    """记录当前 ContextVar 轮次的器官调用，不改变调用结果和异常。"""
    timing: RoundTiming | None = getattr(CURRENT_TRACE.get(), "timing", None)
    if timing is None:
        return await caller.call(request)
    label = _label_for(request)
    entry: RoundCall | None = None

    @contextmanager
    def measure() -> Iterator[None]:
        nonlocal entry
        entry = timing.begin_call(request.organ_id, label)
        try:
            yield
        except OrganCallError as error:
            timing.finish_call(entry, model=_error_model(error), status="failed", reason="调用失败")
            raise
        except BaseException:
            timing.finish_call(entry, status="failed", reason="调用出错")
            raise
        else:
            timing.finish_call(entry)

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
            entry.status, entry.reason = "rejected", error.reason
        raise
    if entry is not None:
        entry.model = _model_name(response)
    return response
