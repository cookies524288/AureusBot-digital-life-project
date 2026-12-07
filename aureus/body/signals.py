"""疲劳、压力、睡眠：把真实来源算成读数（04 号文档第 5 节，D57）。

和精力一样是纯计算：数字由 Body 从账本和时钟取好传进来，这里不读任何状态。
关掉的信号返回 enabled=False 的读数，数字归零、不算偏高，调用方不用另外判断开关；
但显示的地方要看 enabled，关掉的信号不能说成「正常」。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import cos, exp, pi
from typing import Literal

from aureus.common import BodyConfig

# 自检通知里最多列几条失败原因：够定位问题，又不会刷屏。
MAX_FAILURE_REASONS = 3
SOCIAL_BATTERY_WINDOW_HOURS = 12
_HOURS_PER_DAY = 24.0
_AFTERNOON_DIP_HOUR = 14.0
_AFTERNOON_DIP_WIDTH_HOURS = 3.0
_AFTERNOON_DIP_DEPTH = 0.12
_BOREDOM_MINIMUM_VITALITY = 0.35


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
    circadian_vitality: float,
    config: BodyConfig,
) -> GlobalBoredomReading:
    """以刺激时刻为锚点计算无聊值，每次读取独立于心跳间隔。"""
    if not config.boredom_enabled:
        return GlobalBoredomReading()
    idle_seconds = max(0.0, (now - (last_stimulation_at or started_at)).total_seconds())
    effective_tau = config.boredom_time_constant_hours / max(
        _BOREDOM_MINIMUM_VITALITY, circadian_vitality
    )
    level = 1.0 - exp(-idle_seconds / (3600 * effective_tau))
    return GlobalBoredomReading(
        True, level, level >= config.boredom_high_at, idle_seconds / 60, last_stimulation_at
    )


@dataclass(frozen=True)
class FatigueReading:
    """疲劳：最近一段时间调用得有多密（D57，D190）。"""

    enabled: bool
    # [0, 1]；有效负荷超过免费额度后，按满额次数换算，超过 1 按 1 算。
    level: float = 0.0
    # 窗口里的原始调用次数（成功失败都算）。
    calls_in_window: int = 0
    # 按调用时间衰减后的有效负荷；前 fatigue_free_calls 次不增加疲劳。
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


@dataclass(frozen=True)
class SocialNeedReading:
    """社交需求：离上一次和用户有效对话过去了多久（D76）。"""

    enabled: bool
    level: float = 0.0
    hours_since: float | None = None
    high: bool = False


@dataclass(frozen=True)
class SocialBatteryReading:
    """近期真正在聊天上花掉的电量（D338）。"""

    enabled: bool = False
    level: float = 1.0
    low: bool = False
    recent_cost: float = 0.0


CircadianPhase = Literal["dawn", "morning", "afternoon_dip", "evening_peak", "late_night"]


@dataclass(frozen=True)
class CircadianReading:
    """本地作息时段及此刻的连续活力读数（D338）。"""

    enabled: bool = False
    vitality: float = 1.0
    phase: CircadianPhase = "evening_peak"
    label: str = "晚间活跃期"


def compute_social_battery(
    deliveries: Sequence[tuple[datetime, bool]],
    now: datetime,
    config: BodyConfig,
    *,
    night: bool = False,
) -> SocialBatteryReading:
    """按成功送达的群聊或私聊回复及其衰减计算电量。"""
    if not config.social_battery_enabled:
        return SocialBatteryReading()
    half_life = config.social_battery_recovery_half_life_hours / (2 if night else 1)
    cost = 0.0
    for delivered_at, is_group in deliveries:
        age = max(0.0, (now - delivered_at).total_seconds()) / 3600.0
        if age <= SOCIAL_BATTERY_WINDOW_HOURS:
            base = (
                config.social_battery_group_cost if is_group else config.social_battery_private_cost
            )
            cost += base * 2 ** (-age / half_life)
    level = max(0.0, 1.0 - cost)
    return SocialBatteryReading(True, level, level < config.social_battery_low_at, cost)


def _circadian_phase(hour: float) -> tuple[CircadianPhase, str]:
    if 5.0 <= hour < 8.0:
        return "dawn", "清晨渐醒"
    if 8.0 <= hour < 12.0:
        return "morning", "上午清醒期"
    if 12.0 <= hour < 17.0:
        return "afternoon_dip", "午后轻度犯懒"
    if 17.0 <= hour < 23.0:
        return "evening_peak", "晚间活跃期"
    return "late_night", "深夜低谷期"


def compute_circadian_vitality(local_now: datetime, config: BodyConfig) -> CircadianReading:
    """用昼夜两段余弦和午后轻倦项计算连续活力。"""
    if not config.circadian_enabled:
        return CircadianReading()
    hour = (
        local_now.hour
        + (local_now.minute + (local_now.second + local_now.microsecond / 1e6) / 60) / 60
    )
    peak, trough = config.circadian_peak_hour, config.circadian_trough_hour
    # 两个时刻重合使曲线没有主周期长度，取同一时刻的半天对侧作为谷底。
    falling_span = (trough - peak) % _HOURS_PER_DAY or _HOURS_PER_DAY / 2
    since_peak = (hour - peak) % _HOURS_PER_DAY
    if since_peak <= falling_span:
        base = (1 + cos(pi * since_peak / falling_span)) / 2
    else:
        base = (1 - cos(pi * (since_peak - falling_span) / (_HOURS_PER_DAY - falling_span))) / 2
    distance = abs(hour - _AFTERNOON_DIP_HOUR)
    dip = (
        _AFTERNOON_DIP_DEPTH * (1 + cos(pi * distance / _AFTERNOON_DIP_WIDTH_HOURS)) / 2
        if distance < _AFTERNOON_DIP_WIDTH_HOURS
        else 0.0
    )
    floor = config.circadian_floor
    vitality = floor + (1 - floor) * base - dip * 4 * base * (1 - base)
    return CircadianReading(True, max(floor, vitality), *_circadian_phase(hour))


def compute_social_need(
    last_conversation_at: datetime | None, now: datetime, config: BodyConfig
) -> SocialNeedReading:
    """按有效对话的间隔计算社交需求，时钟倒退按刚聊过处理（D76）。"""
    if not config.social_need_enabled:
        return SocialNeedReading(enabled=False)
    if last_conversation_at is None:
        # 没有聊过就是最想聊的时候；主动联系默认关，打开后还得知道用户在哪个通道。
        return SocialNeedReading(enabled=True, level=1.0, high=True)
    hours_since = max(0.0, (now - last_conversation_at).total_seconds()) / 3600
    level = 1 - exp(-hours_since / config.social_need_time_constant_hours)
    return SocialNeedReading(
        enabled=True, level=level, hours_since=hours_since, high=level >= config.social_need_high_at
    )


def compute_fatigue(
    call_times: Sequence[datetime], now: datetime, config: BodyConfig
) -> FatigueReading:
    """按窗口里每次调用的时间衰减算疲劳（D190）。

    最近 fatigue_window_minutes 分钟内每次调用的权重是
    `0.5 ** (距今分钟 / fatigue_decay_half_life_minutes)`；窗口外的调用不进入计算。
    时钟倒退时未来时间按 0 分钟处理，权重最多是 1，不会出现负年龄或 NaN。

    关了开关时返回 enabled=False 的读数，不读调用时间。
    """
    if not config.fatigue_enabled:
        return FatigueReading(enabled=False)
    effective_calls = 0.0
    calls_in_window = 0
    for call_time in call_times:
        age_minutes = max((now - call_time).total_seconds() / 60.0, 0.0)
        if age_minutes > config.fatigue_window_minutes:
            continue
        calls_in_window += 1
        effective_calls += 0.5 ** (age_minutes / config.fatigue_decay_half_life_minutes)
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
