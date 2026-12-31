"""预算安全、运行时间和维护配置。"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aureus.common.budget_calendar import DEFAULT_DAY_START_HOUR, BudgetCalendar, load_timezone
from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field


class SafetyConfig(BaseModel):
    """安全网关的配置（aureus.toml 的 [safety]，设计见 docs/06-safety.md 第 12 节，D39）。

    默认值在这里集中定义，网关和测试都从这里取，代码里不再出现裸的数字。
    """

    # strict=True：只接受 TOML 里写的真实类型。不开的话，pydantic 会悄悄把 true 当成 1、
    # 把 "20" 当成 20，限额之类的安全设置写错了却照样生效，反而更危险。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 每月最多用多少 token（输入加输出）。None 表示不限；写 0 没有明确含义，直接报错。
    monthly_token_limit: Annotated[
        int | None,
        meta_field(
            "全站每月 Token 额度",
            "按输入和输出的 Token 总量累计。达到额度后拒绝新调用，已放行的请求仍可能使总量超额。"
            "费用按模型价格估算，实际账单金额由供应商结算，不受此额度直接限制。",
            "safety",
            order=73,
        ),
    ] = Field(default=None, gt=0)
    # 失控拦截的总开关（D5：每个内部机制都能单独关闭）。
    runaway_guard_enabled: Annotated[
        bool,
        meta_field(
            "失控保护",
            "关闭后不限制调用频率和连续失败。月度额度和并发限制仍有效。",
            "safety",
            effect="live",
            order=74,
        ),
    ] = True
    # 每分钟最多放行多少次调用；不写表示不限（默认，D135）。
    max_calls_per_minute: Annotated[
        int | None,
        meta_field(
            "每个器官每分钟调用上限",
            "每个器官单独统计最近一分钟的调用次数。一个器官达到上限，其他器官仍可使用。留空不限。",
            "safety",
            effect="live",
            order=75,
        ),
    ] = Field(default=None, ge=1)
    # 模型测速的独立每分钟上限，不占用上面的名额；不写表示不限（默认，D135）。
    model_test_calls_per_minute: Annotated[
        int | None,
        meta_field(
            "模型测试每分钟上限",
            "模型测试共用独立的频率限制，不占用各器官的次数。留空不限，仍计入全站用量。",
            "safety",
            effect="live",
            order=76,
        ),
    ] = Field(default=None, ge=1)
    max_consecutive_failures: Annotated[
        int,
        meta_field(
            "连续失败上限",
            "同一器官连续失败多少次后暂停该器官，成功一次清零。模型测试不因连续失败暂停。",
            "safety",
            effect="live",
            order=77,
        ),
    ] = Field(default=5, ge=1)
    failure_pause_seconds: Annotated[
        int,
        meta_field(
            "失败暂停时长（秒）",
            "连续失败触发暂停后，该器官等待多少秒才允许再试。",
            "safety",
            effect="live",
            order=78,
        ),
    ] = Field(default=300, ge=1)
    # 网关同时放行的器官调用数（D117，修订 D48 的串行做法）。
    max_concurrent_organ_calls: Annotated[
        int,
        meta_field(
            "器官并发上限",
            "所有器官共用 1–8 个并发名额。模型测试使用独立名额。",
            "safety",
            order=79,
        ),
    ] = Field(default=5, ge=1, le=8)


class TimeConfig(BaseModel):
    """「一天」和「一个月」怎么划分（aureus.toml 的 [time]，D53 第 4 条）。"""

    # 严格类型，理由同 SafetyConfig。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # Fixed UTC offset, legacy IANA name or the host zone when omitted.
    timezone: Annotated[
        str | None,
        meta_field(
            "时区",
            "夜间作息与预算按所选时间计算。固定偏移不随夏令时变化。"
            "跟随电脑时以运行 Aureus 的电脑为准。",
            "time",
            order=249,
        ),
    ] = Field(default=None, min_length=1)
    # 一天从当地几点开始；每月 1 日的这个时刻算新的一个月。
    day_start_hour: Annotated[
        int,
        meta_field(
            "换日时间",
            "按所选时区的当地整点重置每日额度，每月 1 日同一时间重置月额度。睡眠开关不改变换日。",
            "time",
            order=250,
        ),
    ] = Field(default=DEFAULT_DAY_START_HOUR, ge=0, le=23)

    @field_validator("timezone")
    @classmethod
    def _check_timezone_name(cls, value: str | None) -> str | None:
        # 启动时就查：时区名写错了，要在读配置时报错，不要等到算预算时才发现。
        if value is not None:
            load_timezone(value)
        return value

    def build_calendar(self) -> BudgetCalendar:
        """按这份配置建日历。"""
        zone = None if self.timezone is None else load_timezone(self.timezone)
        return BudgetCalendar(zone, self.day_start_hour)


class SnapshotsConfig(BaseModel):
    """快照的保留规则（D46）。"""

    # strict=True：上限写成字符串 "1024" 要报错，不要悄悄转成数字（理由同 SafetyConfig）。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 默认值没有实测依据，是按经验估的：一份导出包通常远小于这个数，留出十几份的余地。
    max_total_megabytes: Annotated[
        int,
        meta_field(
            "快照容量上限（MB）", "所有快照加起来最多能占用多少兆字节。", "snapshots", order=251
        ),
    ] = Field(default=1024, ge=1)


class BackgroundConfig(BaseModel):
    """后台读模型刷新的配置（aureus.toml 的 [background]，D283）。"""

    # 严格类型，理由同 SafetyConfig：开关写成字符串、分钟写成小数都要报错。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 关闭后核心不启动后台调度器；现有 /api/overview 和统计接口仍按原方式实时计算。
    enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    # 周期刷新读模型的间隔，单位分钟；至少 1 分钟，避免后台任务空转。
    interval_minutes: Annotated[int, FILE_ONLY_FIELD] = Field(default=15, ge=1)
