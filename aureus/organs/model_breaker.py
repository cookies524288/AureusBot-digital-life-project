"""D346：同一份生效模型配置下，业务器官按模型共用短期熔断状态。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

from loguru import logger

from aureus.common.clock import Clock
from aureus.organs.model_config import CircuitBreakerConfig, ModelRoute


class ModelCircuitOpenError(Exception):
    """本次没有发送请求：模型正在冷却或已经有探测在途。"""


@dataclass
class _ModelState:
    """一个模型当前的连续失败数与探测状态。"""

    failures: int = 0
    retry_at: datetime | None = None
    probing: bool = False


@dataclass
class ModelAttempt:
    """由请求调用者设置真实成败；取消、尚未发送不改变失败数。"""

    succeeded: bool | None = None
    probing: bool = False


class ModelCircuitBreaker:
    """读真实请求成败，影响之后的同一模型；配置可关闭，状态不持久化。"""

    def __init__(self, config: CircuitBreakerConfig, clock: Clock) -> None:
        self._config = config
        self._clock = clock
        self._states: dict[str, _ModelState] = {}

    @contextmanager
    def attempt(self, organ_id: str, route: ModelRoute) -> Iterator[ModelAttempt]:
        """在发送前取得许可；半开时，同一模型只让一次请求在途。"""
        attempt = ModelAttempt()
        if not self._config.enabled:
            yield attempt
            return
        # D346：配置校验保证模型名唯一，熔断键只用模型名，同一服务商下互不影响。
        model = route.model.name
        state = self._states.setdefault(model, _ModelState())
        if state.retry_at is not None:
            reason = None
            if self._clock.now() < state.retry_at:
                reason = "模型熔断冷却中"
            elif state.probing:
                reason = "模型熔断探测在途"
            if reason is not None:
                logger.bind(
                    event="model_circuit_skip",
                    organ_id=organ_id,
                    provider=route.provider.name,
                    model=model,
                    reason=reason,
                ).warning("器官 {} 跳过模型 {}：{}", organ_id, model, reason)
                raise ModelCircuitOpenError(reason)
            state.probing = True
            attempt.probing = True
        try:
            yield attempt
        finally:
            self._finish(model, state, attempt.succeeded)

    def _finish(self, model: str, state: _ModelState, succeeded: bool | None) -> None:
        if self._states[model] is not state:
            # 旧请求虽然照常记账，但不能替代本次冷却后的探测。
            return
        state.probing = False
        if succeeded is None:
            return
        if succeeded:
            state.failures = 0
            state.retry_at = None
            return
        state.failures += 1
        if state.failures >= self._config.failure_threshold:
            retry_at = self._clock.now() + timedelta(seconds=self._config.cooldown_seconds)
            self._states[model] = _ModelState(state.failures, retry_at)
