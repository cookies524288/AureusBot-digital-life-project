"""疲劳、压力、睡眠：把真实来源算成读数（04 号文档第 5 节，D57）。

和精力一样是纯计算：数据由 Body 从账本、时间线和时钟取好传进来。
关掉的信号返回 enabled=False 的读数，数字归零、不算偏高，调用方不用另外判断开关；
但显示的地方要看 enabled，关掉的信号不能说成「正常」。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import exp

from aureus.common import BodyConfig

# 自检通知里最多列几条失败原因：够定位问题，又不会刷屏。
MAX_FAILURE_REASONS = 3
FATIGUE_POINTS_PER_CHAT = 3


@dataclass(frozen=True)
class GlobalBoredomReading:
    """全局无聊值，随离上次有效刺激的时长上涨。"""

    enabled: bool = False
    level: float = 0.0
    high: bool = False
    idle_minutes: float = 0.0
    last_stimulation_at: datetime | None = None


def compute_global_boredom(
    now: datetime,
    last_stimulation_at: datetime | None,
    started_at: datetime,
    config: BodyConfig,
) -> GlobalBoredomReading:
    """以刺激时刻为锚点计算无聊值，每次读取独立于心跳间隔。"""
    if not config.boredom_enabled:
        return GlobalBoredomReading()
    idle_seconds = max(0.0, (now - (last_stimulation_at or started_at)).total_seconds())
    level = 1.0 - exp(-idle_seconds / (3600 * config.boredom_time_constant_hours))
    return GlobalBoredomReading(
        True, level, level >= config.boredom_high_at, idle_seconds / 60, last_stimulation_at
    )


@dataclass(frozen=True)
class FatigueReading:
    """疲劳：最近一段时间聊天得有多密（D380）。"""

    enabled: bool
    # [0, 1]；有效负荷超过免费额度后，按满额次数换算，超过 1 按 1 算。
    level: float = 0.0
    # 窗口里的成功聊天轮数，保留原字段名。
    calls_in_window: int = 0
    # 按聊天送达时间衰减后的负荷点数。
    effective_calls: float = 0.0
    high: bool = False


@dataclass(frozen=True)
class StressReading:
    """压力：最近调用失败得多不多。"""

    enabled: bool
    # [0, 1]；最近调用结果里的失败率。
    level: float = 0.0
    failure_rate: float = 0.0
    # 统计了最近多少次调用、其中失败了几次。
    sampled_calls: int = 0
    failed_calls: int = 0
    high: bool = False
    # 最近失败的原因，新的在前，去重，最多 MAX_FAILURE_REASONS 条。
    recent_failure_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SleepReading:
    """睡眠：现在是不是夜间时段。停机时长不在这里，由心跳醒来时算（downtime）。"""

    enabled: bool
    night: bool = False


def compute_fatigue(
    delivery_times: Sequence[datetime], now: datetime, config: BodyConfig
) -> FatigueReading:
    """按窗口里每轮聊天的最后送达时间衰减算疲劳（D380）。

    窗口内每轮聊天贡献 `3 * 0.5 ** (距今分钟 / fatigue_decay_half_life_minutes)` 点。
    时钟倒退时未来时间按 0 分钟处理，每轮最多 3 点。

    关了开关时返回 enabled=False 的读数，不读送达时间。
    """
    if not config.fatigue_enabled:
        return FatigueReading(enabled=False)
    effective_calls = 0.0
    calls_in_window = 0
    for delivery_time in delivery_times:
        age_minutes = max((now - delivery_time).total_seconds() / 60.0, 0.0)
        if age_minutes > config.fatigue_window_minutes:
            continue
        calls_in_window += 1
        effective_calls += FATIGUE_POINTS_PER_CHAT * 0.5 ** (
            age_minutes / config.fatigue_decay_half_life_minutes
        )
    level = min(
        max(
            (effective_calls - config.fatigue_free_calls) / config.fatigue_full_calls,
            0.0,
        ),
        1.0,
    )
    return FatigueReading(
        enabled=True,
        level=level,
        calls_in_window=calls_in_window,
        effective_calls=effective_calls,
        high=level >= config.fatigue_high_at,
    )


def compute_stress(
    recent_outcomes: Sequence[tuple[bool, str | None]], config: BodyConfig
) -> StressReading:
    """按最近的调用结果算压力。

    Args:
        recent_outcomes: 最近的调用，从新到旧，每项是（是否成功，失败原因）；
            只看前 stress_window_calls 条。
        config: 身体配置。
    """
    if not config.stress_enabled:
        return StressReading(enabled=False)
    window = recent_outcomes[: config.stress_window_calls]
    failures = [reason for succeeded, reason in window if not succeeded]
    # 分母至少是窗口大小：刚启动时调用很少，一次失败不该直接算成压力 100%。
    failure_rate = len(failures) / max(len(window), config.stress_window_calls)
    return StressReading(
        enabled=True,
        level=failure_rate,
        failure_rate=failure_rate,
        sampled_calls=len(window),
        failed_calls=len(failures),
        high=failure_rate >= config.stress_high_at,
        recent_failure_reasons=_distinct_reasons(failures),
    )


def _distinct_reasons(reasons: Sequence[str | None]) -> tuple[str, ...]:
    distinct: list[str] = []
    for reason in reasons:
        text = (reason or "原因没有记录").strip()
        if text not in distinct:
            distinct.append(text)
        if len(distinct) == MAX_FAILURE_REASONS:
            break
    return tuple(distinct)


def compute_sleep(local_hour: int, config: BodyConfig) -> SleepReading:
    """按当地钟点判断是不是夜间。开始大于结束表示跨过午夜（比如 23 点到 7 点）。

    夜间包含开始的那个钟点，不包含结束的那个钟点。
    """
    if not config.sleep_enabled:
        return SleepReading(enabled=False)
    start, end = config.night_start_hour, config.night_end_hour
    night = start <= local_hour < end if start < end else local_hour >= start or local_hour < end
    return SleepReading(enabled=True, night=night)
