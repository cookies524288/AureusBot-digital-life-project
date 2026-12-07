"""给大模型看的身体状态摘要（04 号文档第 6 节，D58）。

给的是事实，不是表演指令：数字和原因都来自身体读数，行为影响由代码执行，
大模型只在被问起时如实说。这里只拼文字，不读写任何状态。
关掉的信号不写进去：不能把「没在测」说成「一切正常」。
"""

from aureus.body import BodyReading, EnergyReading
from aureus.common import BodyConfig

_HEADER = "【身体状态】"
_HONESTY_NOTE = (
    "以上是你真实的身体状态，来自账本、时间线和时钟的实际记录。"
    "被问起、或者聊到相关的事时，可以用自然的口吻说出来，但只能说上面有的数字和原因："
    "不要夸大，也不要编造这里没有的感受。没人问起就不必主动提。"
    "你的行为（回复快慢、用什么模型）已经由程序按这些状态调整好了，不需要你再演出来。"
)


# 扮演模式（D65）放进系统上下文的固定提示词：不含任何数字，不是真实读数，只让模型自己演。
ROLEPLAY_NOTE = "你有精力和心情，会累、会忙，也会有情绪。被问起状态时，按你自己的感觉自然地说。"


def describe_body_state(reading: BodyReading, config: BodyConfig, reply_approach: str = "") -> str:
    """把一份身体读数写成放进系统上下文的一段话，末尾带上如实说的要求。

    Args:
        reading: 此刻的身体读数。
        config: 身体配置（说明里要用窗口长度、夜间时段）。
        reply_approach: 这次回复的做法（ReplyStrategy.describe 的结果）；空字符串表示不写。
            它是精力档位的直接结果，和身体读数放在一起，被问起时才能说得对得上。

    Returns:
        「【身体状态】」开头的几行字；所有信号都关着时仍有一行说明，免得它以为没有这回事。
    """
    lines = [_HEADER]
    lines.append(_describe_energy(reading.energy))
    fatigue, stress, sleep = reading.fatigue, reading.stress, reading.sleep
    if fatigue.enabled:
        level = "偏高" if fatigue.high else "不高"
        lines.append(
            f"疲劳 {fatigue.level:.0%}（{level}）：最近 {config.fatigue_window_minutes} 分钟"
            f"调用 {fatigue.calls_in_window} 次，折算负荷 {fatigue.effective_calls:.1f} 次；"
            f"前 {config.fatigue_free_calls} 次不计入疲劳"
        )
    if stress.enabled:
        level = "偏高" if stress.high else "不高"
        lines.append(
            f"压力 {stress.level:.0%}（{level}）：最近 {stress.sampled_calls} 次调用失败了 "
            f"{stress.failed_calls} 次"
        )
        if stress.recent_failure_reasons:
            lines.append("最近的失败原因：" + "；".join(stress.recent_failure_reasons))
    if sleep.enabled:
        lines.append(
            f"现在{'是' if sleep.night else '不是'}夜间时段"
            f"（当地 {config.night_start_hour} 点到 {config.night_end_hour} 点）"
        )
    social = reading.social_need
    if social.enabled:
        level = "偏高" if social.high else "不高"
        elapsed = (
            "还没和用户好好聊过"
            if social.hours_since is None
            else f"距上次和用户好好聊过 {social.hours_since:.1f} 小时"
        )
        lines.append(f"社交需求 {social.level:.0%}（{level}）：{elapsed}")
    if reading.social_battery.enabled:
        battery = reading.social_battery
        suffix = "（偏低，独处一会儿就能恢复）" if battery.low else ""
        lines.append(f"社交电量 {battery.level:.0%}{suffix}")
    if reading.circadian.enabled:
        rhythm = reading.circadian
        lines.append(f"昼夜活力 {rhythm.vitality:.0%}（{rhythm.label}）")
    if reading.boredom.enabled:
        boredom = reading.boredom
        lines.append(
            f"全局无聊值 {boredom.level:.0%}（距上次有效活动 {boredom.idle_minutes:.0f} 分钟）"
        )
    if reply_approach:
        lines.append(f"这次回复的做法：{reply_approach}")
    lines.append(_HONESTY_NOTE)
    return "\n".join(lines)


def _describe_energy(energy: EnergyReading) -> str:
    if not energy.limited:
        return "精力 不限：没有按每日额度计算（没设月度 token 上限，或精力信号已关闭）"
    assert energy.fraction is not None  # limited 为真时一定有数字
    return (
        f"精力 {energy.fraction:.0%}（{energy.tier.value}档）："
        f"今日额度 {energy.daily_quota:,} token，已用 {energy.used_today:,}，"
        f"还剩 {energy.remaining_today:,}；"
        f"本月还剩 {energy.month_remaining:,} token、{energy.days_left_in_month} 天"
    )


def describe_judge_body(
    reading: BodyReading, config: BodyConfig, *, owner_private: bool
) -> list[str]:
    """只给判断器已开启的读数，不附账单细节、失败原因或最近联系时间。"""
    if not config.state_in_prompt_enabled:
        return []
    lines: list[str] = []
    if owner_private and config.energy_enabled:
        energy = reading.energy
        lines.append(f"精力 {energy.fraction:.0%}" if energy.fraction is not None else "精力不限")
    if reading.fatigue.enabled:
        lines.append(f"疲劳 {reading.fatigue.level:.0%}")
    if reading.stress.enabled:
        lines.append(f"压力 {reading.stress.level:.0%}")
    if reading.sleep.enabled:
        lines.append("夜间时段：是" if reading.sleep.night else "夜间时段：否")
    if owner_private and reading.social_need.enabled:
        lines.append(f"社交需求 {reading.social_need.level:.0%}")
    return lines
