"""插件后端 model 能力：只能经安全网关，不能直连服务商。"""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Callable
from typing import Any

from aureus.organs import CallPurpose, OrganCallError, OrganRequest, OrganResponse
from aureus.plugins.errors import PluginBackendTimeout, PluginCapabilityError
from aureus.safety.errors import CallRejectedError

MAX_PROMPT_CHARS = 64 * 1024
MAX_SYSTEM_CONTEXT_CHARS = 64 * 1024
DEFAULT_TIMEOUT_SECONDS = 60.0

ModelCaller = Callable[[OrganRequest], OrganResponse]


class PluginModelBridge:
    """把插件请求包装成 OrganRequest，再交给核心安全网关。"""

    def __init__(
        self,
        gateway: Any | None = None,
        *,
        model_caller: ModelCaller | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if gateway is None and model_caller is None:
            raise ValueError("插件模型能力需要安全网关或测试用调用器。")
        if timeout_seconds <= 0:
            raise ValueError("插件模型超时必须大于 0。")
        self._gateway = gateway
        self._model_caller = model_caller
        self._timeout_seconds = timeout_seconds
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_lock = threading.Lock()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """登记 worker 的核心循环；模型调用必须回到这个循环。"""
        with self._loop_lock:
            if self._loop is not None and self._loop is not loop:
                raise RuntimeError("插件模型桥已经绑定到另一个核心循环")
            self._loop = loop

    def call(
        self,
        organ_id: str,
        prompt: str,
        *,
        system_context: str = "",
    ) -> dict[str, Any]:
        """调用一个已注册器官；预算、急停和失败审计仍由安全网关负责。"""
        if not isinstance(organ_id, str) or not organ_id or len(organ_id) > 128:
            raise PluginCapabilityError("模型器官名无效。")
        if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT_CHARS:
            raise PluginCapabilityError("模型提示词无效或过长。")
        if not isinstance(system_context, str) or len(system_context) > MAX_SYSTEM_CONTEXT_CHARS:
            raise PluginCapabilityError("模型系统上下文无效或过长。")
        request = OrganRequest(
            organ_id=organ_id,
            prompt=prompt,
            system_context=system_context,
            purpose=CallPurpose.OPTIONAL,
        )
        try:
            response = self._invoke(request)
        except (CallRejectedError, OrganCallError, ValueError) as error:
            raise PluginCapabilityError(str(error)) from error
        return {
            "suggestion": response.suggestion,
            "confidence": response.confidence,
        }

    def _invoke(self, request: OrganRequest) -> OrganResponse:
        if self._model_caller is not None:
            return self._model_caller(request)
        assert self._gateway is not None
        with self._loop_lock:
            loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            raise PluginCapabilityError("核心循环尚未运行，插件模型调用没有执行。")
        future = asyncio.run_coroutine_threadsafe(self._gateway.call(request), loop)
        try:
            return future.result(self._timeout_seconds)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise PluginBackendTimeout("插件模型调用超时，结果未确认。") from None
