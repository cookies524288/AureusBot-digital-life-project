"""器官层：把 litellm 返回的用量换算成费用。

费用一律按 models.toml 里写的价格自己算，不用 litellm 自带的价格表：
价格表可能过时、也可能没收录用户的模型。价格是可选的（D37）：账本和预算按 token 计，
费用只用来显示；没写价格时费用是“未知”（None），不会被当成 0。
"""

from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Any

from aureus.common.clock import ensure_aware
from aureus.organs.interface import CallAttempt
from aureus.organs.model_config import ModelConfig, ModelRoute, PricePeriod

# 价格的单位是“元 / 百万 token”。
TOKENS_PER_PRICE_UNIT = 1_000_000


@dataclass(frozen=True)
class TokenUsage:
    """一次调用用掉的 token。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    # 输入里命中缓存的部分，已经包含在 prompt_tokens 里。
    cached_tokens: int = 0
    # 服务商没返回可信的用量时为 False：extract_usage 这时给出的三个数都是 0，但不代表真的
    # 没花钱。适配器会换成按 06 号文档 12.3 节往多里估的数，known 仍为 False，费用算不出来。
    known: bool = True
    cache_reported: bool = False


def _as_count(value: object) -> int | None:
    """把服务商给的字段读成非负整数；读不出可信的整数时返回 None。

    为什么浮点（12.0）也算读不出：宁可当成「未知」走保守估算，也不静默改写服务商的数；
    bool 是 int 的子类，True 不能当成 1 个 token（审查 S2、M3）。
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def extract_usage(response: Any) -> TokenUsage:
    """从 litellm 的返回对象里取出 token 用量。

    任何拿不到可信用量的情况都算「未知」，交给适配器按保守估算记账，绝不记成 0：
    整个 usage 缺失、输入或输出的字段缺失或不是非负整数、两个数都是 0
    （真实请求至少有输入）。命中缓存的字段只影响费用，读不出时当 0（多算费用，不少算）。

    Args:
        response: litellm 的返回对象（ModelResponse）。

    Returns:
        用量；拿不到可信数字时，known 为 False。
    """
    usage = getattr(response, "usage", None)
    if usage is None:
        return TokenUsage(known=False)
    prompt = _as_count(getattr(usage, "prompt_tokens", None))
    completion = _as_count(getattr(usage, "completion_tokens", None))
    if prompt is None or completion is None or prompt + completion == 0:
        return TokenUsage(known=False)
    details = getattr(usage, "prompt_tokens_details", None)
    cached = _as_count(getattr(details, "cached_tokens", None))
    if cached is None:
        # Anthropic reports cached prompt tokens via cache_read_input_tokens (D434).
        cached = _as_count(getattr(usage, "cache_read_input_tokens", None))
    # 命中缓存的部分不可能比整个输入还多，多了就是数据有问题，按输入的总数封顶。
    return TokenUsage(
        prompt,
        completion,
        min(cached or 0, prompt),
        cache_reported=cached is not None and cached <= prompt,
    )


def _local_minutes(moment: datetime, timezone: tzinfo | None) -> int:
    """把时刻换成当地墙上时间的“第几分钟”，用来匹配分时价格（D134）。"""
    local = ensure_aware(moment).astimezone(timezone)
    return local.hour * 60 + local.minute


def _price_period_at(
    model: ModelConfig, moment: datetime, timezone: tzinfo | None
) -> PricePeriod | None:
    """找出这个时刻所在的时段；没有分时价格或没命中时返回 None（D134）。"""
    if not model.price_periods:
        return None
    minute = _local_minutes(moment, timezone)
    for period in model.price_periods:
        if period.start_minutes <= minute < period.end_minutes:
            return period
    return None


def compute_cost(
    model: ModelConfig,
    usage: TokenUsage,
    moment: datetime,
    *,
    timezone: tzinfo | None = None,
) -> float | None:
    """按模型的价格算一次调用的费用（元）。

    命中缓存的输入按 price_cache_in 算；没写这个价格就按 price_in 算，宁可高估也不低估。
    价格没写全、或者服务商没返回用量时，费用算不出来，返回 None 而不是 0：
    0 会被当成“免费”（D37）。分时价格按请求时刻所在的当地时段取，未命中用默认价格（D134）。

    Args:
        model: 模型配置，带默认价格和可选的分时价格。
        usage: 这次调用的 token 用量。
        moment: 请求发生的时刻，必须带时区；按它匹配分时价格。
        timezone: 按哪个时区算“当地时段”；不给就用这台电脑设置的时区。

    Returns:
        费用，单位元；算不出来时为 None。
    """
    if not usage.known:
        return None
    period = _price_period_at(model, moment, timezone)
    if period is not None:
        price_in, price_out, price_cache_in = (
            period.price_in,
            period.price_out,
            period.price_cache_in,
        )
    else:
        price_in, price_out, price_cache_in = (
            model.price_in,
            model.price_out,
            model.price_cache_in,
        )
    if price_in is None or price_out is None:
        return None
    cache_price = price_cache_in if price_cache_in is not None else price_in
    fresh_tokens = max(0, usage.prompt_tokens - usage.cached_tokens)
    total = (
        fresh_tokens * price_in
        + usage.cached_tokens * cache_price
        + usage.completion_tokens * price_out
    )
    return total / TOKENS_PER_PRICE_UNIT


CALL_CANCELLED_REASON = "本轮生成已取消"


def model_attempt(
    route: ModelRoute,
    usage: TokenUsage,
    requested_at: datetime,
    failure: str | None = None,
    *,
    free: bool = False,
) -> CallAttempt:
    """Account for a sent request at its original rate, without treating cancellation as failure."""
    nothing_used = usage.known and not (usage.prompt_tokens or usage.completion_tokens)
    return CallAttempt(
        route.model.name,
        route.provider.name,
        usage.prompt_tokens,
        usage.completion_tokens,
        cached_tokens=usage.cached_tokens,
        estimated=not usage.known,
        succeeded=failure is None or failure == CALL_CANCELLED_REASON,
        failure_reason=failure,
        cost=0.0 if free or nothing_used else compute_cost(route.model, usage, requested_at),
    )
