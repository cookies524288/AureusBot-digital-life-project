"""Resolve shared request sizes from the bundled offline model catalog (D488)."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from importlib.util import find_spec
from pathlib import Path

from aureus.common import ConfigError
from aureus.organs.http_transport import LITELLM_PREFIX_BY_PROTOCOL
from aureus.organs.model_config import ModelRoute, ModelsConfig, ProviderProtocol

_MAX_DEFAULT_OUTPUT = 4096
_OUTPUT_FRACTION = 8


@dataclass(frozen=True)
class ContextAllowance:
    """An unknown route has a conservative target but no fabricated hard limit."""

    target: int = 12000
    limit: int | None = None


@cache
def _catalog() -> dict[str, int]:
    """Read once in model preparation or a config worker, never in the heartbeat."""
    spec = find_spec("litellm")
    if spec is None or spec.origin is None:
        raise ModuleNotFoundError("无法定位 LiteLLM 随包模型目录。")
    path = Path(spec.origin).with_name("model_prices_and_context_window_backup.json")
    entries = json.loads(path.read_text(encoding="utf-8"))
    # max_output_tokens and legacy max_tokens describe generation, not a total window.
    return {
        name: size
        for name, row in entries.items()
        if row.get("mode") in ("chat", "responses")
        and type(size := row.get("max_input_tokens")) is int
        and size > 0
    }


def _detected(identifier: str, protocol: ProviderProtocol) -> int | None:
    catalog = _catalog()
    prefix = LITELLM_PREFIX_BY_PROTOCOL[protocol]
    bare = identifier.removeprefix(prefix)
    if protocol == "openai_responses":
        bare = bare.removeprefix("openai/")
    return catalog.get(identifier) or catalog.get(prefix + bare) or catalog.get(bare)


def detected_context_windows(config: ModelsConfig) -> dict[str, int]:
    """Expose estimates separately so editing a model cannot persist a detected value."""
    protocols: dict[str, ProviderProtocol] = {
        provider.name: provider.protocol for provider in config.providers
    }
    return {
        model.name: size
        for model in config.models
        if model.kind == "llm" and (size := _detected(model.identifier, protocols[model.provider]))
    }


def context_allowance(routes: Sequence[ModelRoute]) -> ContextAllowance:
    """Every enabled route must accept the same request, including fallback routes."""
    limits: list[int] = []
    for route in routes:
        model = route.model
        window = model.context_window_tokens or _detected(model.identifier, route.provider.protocol)
        if window is None:
            continue
        reserved = route.max_tokens or model.extra_params.get("max_tokens")
        if reserved is None:
            reserved = min(_MAX_DEFAULT_OUTPUT, max(1, window // _OUTPUT_FRACTION))
        if type(reserved) is not int or reserved <= 0:
            raise ConfigError(f"模型 {model.name} 的 max_tokens 必须是正整数。")
        if reserved >= window:
            raise ConfigError(f"模型 {model.name} 的生效输出上限必须小于上下文窗口。")
        limits.append(window - reserved)
    if not limits:
        return ContextAllowance()
    limit = min(limits)
    target = limit if len(limits) == len(routes) else min(limit, ContextAllowance.target)
    return ContextAllowance(target, limit)
