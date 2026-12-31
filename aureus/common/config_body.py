"""身体、激素、压力及情绪调节配置。"""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aureus.common.config_meta import meta_field
from aureus.common.config_types import (
    drop_legacy_keys,
)


class BodyConfig(BaseModel):
    """身体信号的可调参数（aureus.toml 的 [body]，设计见 04 号文档、D53）。

    每个信号都有自己的开关（D5）。
    """

    # 严格类型，理由同 SafetyConfig。allow_inf_nan=False：TOML 能写 nan 和 inf。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    # 精力信号的总开关（D5：每个信号都能单独关）。关掉后不再按每日额度限制调用，
    # 精力记为「不限」；月度 token 上限仍然生效，那是安全检查，不归身体管。
    energy_enabled: Annotated[
        bool,
        meta_field(
            "精力调节",
            "有月额度时按每日份额限制可选调用。关闭不会取消月度上限。",
            "body",
            effect="live",
            order=114,
        ),
    ] = True
    # 每日额度里只留给回应用户的比例（04 号文档第 4 节）：可选的调用用到
    # 额度的 (1 - 这个比例) 就停，剩下的只给用户。
    user_reserve_fraction: Annotated[
        float,
        meta_field(
            "用户预留比例",
            "按每日额度限制可选调用，留出这部分给用户回复。月度不限时没有固定预留量。",
            "body",
            effect="live",
            order=115,
        ),
    ] = Field(default=0.15, ge=0, lt=1)
    # 是否把身体状态摘要放进给大模型的系统上下文（04 号文档第 6 节，D58）。
    # 关掉后它不知道自己的身体状态，被问起时没有事实可说；行为影响不受这个开关管。
    state_in_prompt_enabled: Annotated[
        bool,
        meta_field(
            "身体状态提示", "回复前是否把当下的身体状态告诉模型。", "body", effect="live", order=116
        ),
    ] = True
    # 档位分界，按「精力 = 今日剩余额度 ÷ 今日额度」算；低于第一个数进节省档，
    # 低于第二个进低电量，低于第三个进透支保护（04 号文档第 4 节）。
    saving_below: Annotated[
        float,
        meta_field(
            "节省档门槛", "剩余精力低于这个比例时进入节省档。", "body", effect="live", order=117
        ),
    ] = Field(default=0.5, gt=0, le=1)
    low_below: Annotated[
        float,
        meta_field(
            "低电量门槛", "剩余精力低于这个比例时进入低电量档。", "body", effect="live", order=118
        ),
    ] = Field(default=0.2, gt=0, le=1)
    overdraft_below: Annotated[
        float,
        meta_field(
            "透支保护门槛", "剩余精力低于这个比例时启动透支保护。", "body", effect="live", order=119
        ),
    ] = Field(default=0.05, ge=0, le=1)

    fatigue_enabled: Annotated[
        bool,
        meta_field(
            "疲劳调节",
            "按近期成功送达的聊天回复计算疲劳，每轮计 3 点。",
            "body",
            effect="live",
            order=120,
        ),
    ] = True
    fatigue_window_minutes: Annotated[
        int,
        meta_field(
            "疲劳统计时段（分钟）",
            "计算疲劳时回看最近多少分钟的聊天回复。",
            "body",
            effect="live",
            order=121,
        ),
    ] = Field(default=30, ge=1)
    fatigue_full_calls: Annotated[
        int,
        meta_field(
            "满疲劳点数",
            "扣除免计点数后，剩余负荷达到这么多点时疲劳为 100%。",
            "body",
            effect="live",
            order=122,
        ),
    ] = Field(default=12, ge=1)
    fatigue_free_calls: Annotated[
        int,
        meta_field(
            "疲劳免计点数",
            "从衰减后的负荷中扣除这么多点。范围 0–1000，默认 4。",
            "body",
            effect="live",
            order=123,
        ),
    ] = Field(default=4, ge=0, le=1000)
    fatigue_decay_half_life_minutes: Annotated[
        float,
        meta_field(
            "疲劳恢复半衰期（分钟）",
            "每轮聊天产生的负荷每过这么久减半。范围大于 0 到 1440 分钟，默认 8。",
            "body",
            effect="live",
            order=124,
        ),
    ] = Field(default=8.0, gt=0, le=1440)
    # 疲劳达到这个比例算「偏高」。
    fatigue_high_at: Annotated[
        float, meta_field("高疲劳门槛", "疲劳值达到多少算偏高。", "body", effect="live", order=125)
    ] = Field(default=0.65, gt=0, le=1)
    # 偏高时，收到消息后先等这么多秒再开始回，攒几条一起回。
    fatigue_batch_user_override: Annotated[
        bool,
        meta_field(
            "用户来信跳过疲劳合并", "绑定用户来信可立即开始回复。", "body", effect="live", order=317
        ),
    ] = True
    fatigue_batch_seconds: Annotated[
        float,
        meta_field(
            "疲劳合并等待（秒）",
            "疲劳时等多少秒，把收到的消息合在一起回。",
            "body",
            effect="live",
            order=126,
        ),
    ] = Field(default=20.0, ge=0)

    # 压力（D57、D153）：来自最近的调用失败率。
    stress_enabled: Annotated[
        bool,
        meta_field("压力调节", "是否根据调用失败情况计算压力。", "body", effect="live", order=127),
    ] = True
    # 看最近多少次调用；失败次数不足这么多次时按这个数当分母，免得第一次失败就是 100%。
    stress_window_calls: Annotated[
        int,
        meta_field(
            "压力统计次数", "计算压力时参考最近多少次调用。", "body", effect="live", order=128
        ),
    ] = Field(default=20, ge=1)
    # 压力达到这个比例算「偏高」，会发一次自检通知。
    stress_high_at: Annotated[
        float, meta_field("高压力门槛", "压力值达到多少算偏高。", "body", effect="live", order=129)
    ] = Field(default=0.6, gt=0, le=1)
    # 压力偏高时回复做法比精力档位低一档（D70）；回落到偏高线一半以下才恢复。
    # 关掉后压力只自检、不降档。
    stress_lowers_tier: Annotated[
        bool,
        meta_field("高压力降档", "压力偏高时是否降低回复档位。", "body", effect="live", order=130),
    ] = True

    boredom_enabled: Annotated[
        bool, meta_field("全局无聊值", "独处过久时主动找事或找人聊天。", "body", order=190)
    ] = True
    boredom_time_constant_hours: Annotated[
        float,
        meta_field(
            "无聊上涨时间常数",
            "小时数越小，闲下来时无聊值涨得越快。",
            "body",
            effect="live",
            order=191,
        ),
    ] = Field(default=0.35, ge=0.1, le=24.0)
    boredom_high_at: Annotated[
        float,
        meta_field(
            "无聊行动阈值", "达到此比例时评估可以做的事。", "body", effect="live", order=192
        ),
    ] = Field(default=0.50, ge=0.2, le=0.95)
    boredom_action_cooldown_minutes: Annotated[
        float,
        meta_field(
            "解闷行动冷却", "同类成功行动之间至少等待的分钟数。", "body", effect="live", order=193
        ),
    ] = Field(default=15.0, ge=5.0, le=720.0)
    boredom_retry_cooldown_minutes: Annotated[
        float,
        meta_field(
            "解闷行动复评间隔",
            "行动未完成后重新评估该动作需等待的分钟数。",
            "body",
            effect="live",
            order=194,
        ),
    ] = Field(default=3.0, ge=1.0, le=180.0)
    boredom_allow_at_night: Annotated[
        bool,
        meta_field(
            "夜间允许解闷行动",
            "在夜间低谷也允许无聊驱动发起行动。",
            "body",
            effect="live",
            order=195,
        ),
    ] = False

    flow_enabled: Annotated[
        bool,
        meta_field(
            "会话心流", "从近期连续互动计算该会话的兴致。", "body", effect="live", order=196
        ),
    ] = True
    flow_half_life_minutes: Annotated[
        float,
        meta_field(
            "心流半衰期（分钟）",
            "停止互动后，兴致降到一半所需的时间。",
            "body",
            effect="live",
            order=197,
        ),
    ] = Field(default=12.0, gt=0, le=1440)
    flow_high_at: Annotated[
        float,
        meta_field("高心流门槛", "兴致达到该比例时视为偏高。", "body", effect="live", order=198),
    ] = Field(default=0.6, gt=0, le=1)
    emotion_expression_coupling_enabled: Annotated[
        bool,
        meta_field(
            "情绪影响表达",
            "用心情、激素与会话心流调节回复快慢、表情和分段。",
            "body",
            effect="live",
            order=199,
        ),
    ] = True

    # 睡眠（D57）：夜间时段，当地时间；开始大于结束表示跨过午夜（比如 23 到 7）。
    sleep_enabled: Annotated[
        bool,
        meta_field(
            "睡眠节律",
            "夜间放慢检查节奏，不影响预算换日。跨午夜时将开始时间设在结束时间之后。",
            "body",
            effect="live",
            order=134,
        ),
    ] = True
    night_start_hour: Annotated[
        int, meta_field("夜间开始时间", "每天几点开始夜间作息。", "body", effect="live", order=135)
    ] = Field(default=1, ge=0, le=23)
    night_end_hour: Annotated[
        int, meta_field("夜间结束时间", "每天几点结束夜间作息。", "body", effect="live", order=136)
    ] = Field(default=7, ge=0, le=23)
    # 夜里定时拍的间隔；只会比白天慢，不会更快。有新消息时照样马上醒来。
    night_tick_interval_seconds: Annotated[
        float,
        meta_field(
            "夜间心跳间隔（秒）",
            "夜间采用此值和普通心跳间隔中较长的一个。新消息仍可唤醒。",
            "body",
            effect="live",
            order=137,
        ),
    ] = Field(default=300.0, ge=1)

    # 身体信号样本（D64）：心跳每隔一段时间把当时的读数记一行，观察台画曲线靠它。
    # 观察台是独立进程、只读数据库，看不到心跳内存，所以读数要先进数据库。
    # 总开关关掉后不写样本，观察台显示「没有样本」。
    sample_enabled: Annotated[
        bool, meta_field("身体采样", "是否定期记录身体状态。", "body", effect="live", order=138)
    ] = True
    # 两次记样本之间隔多少秒。
    sample_interval_seconds: Annotated[
        float,
        meta_field(
            "采样间隔（秒）", "两次身体状态采样之间相隔多少秒。", "body", effect="live", order=139
        ),
    ] = Field(default=60.0, ge=1)
    # 样本留多少天，启动时清掉更早的行。样本只是读数、不是经历，
    # 所以不受时间线只追加的规则约束（D64 第 2 条）。
    sample_retention_days: Annotated[
        int, meta_field("样本保留期（天）", "身体状态的历史读数保存多少天。", "body", order=140)
    ] = Field(default=30, ge=1)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_body_fields(cls, value: object) -> object:
        """旧配置中的压力积压与社交电量字段仍可读取（D153、D341）。"""
        return drop_legacy_keys(
            value,
            (
                "social_need_enabled",
                "social_need_time_constant_hours",
                "social_need_high_at",
                "circadian_enabled",
                "circadian_peak_hour",
                "circadian_trough_hour",
                "circadian_floor",
                "stress_backlog_full",
                "social_battery_enabled",
                "social_battery_private_cost",
                "social_battery_group_cost",
                "social_battery_recovery_half_life_hours",
                "social_battery_low_at",
            ),
        )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if not self.overdraft_below < self.low_below < self.saving_below:
            raise ValueError("档位分界要满足 overdraft_below < low_below < saving_below")
        if self.night_start_hour == self.night_end_hour:
            raise ValueError(
                "夜间时段的开始和结束不能是同一个钟点；不想要夜间时段就关掉 sleep_enabled"
            )
        return self


class HormonesConfig(BaseModel):
    """激素的配置（aureus.toml 的 [hormones]，设计见 docs/10-decisions.md 的 D69）。

    下面的数值都是随手挑的初值，没有实测依据，跑起来之后按表现调整。
    """

    # 严格类型，理由同 SafetyConfig：阈值写成字符串、开关写成数字要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 激素的总开关（D5）；关掉后不触发、不进状态摘要、不影响行为。
    enabled: Annotated[
        bool,
        meta_field(
            "激素调节",
            "关闭后停止新的激素反应，已有的心情影响仍会逐渐减弱。",
            "hormones",
            order=141,
        ),
    ] = True
    # 四种激素各自的开关（D5）；关掉的那种不触发、不进摘要、不影响行为。
    anger_enabled: Annotated[
        bool,
        meta_field("怒气反应", "是否允许事件引起怒气变化。", "hormones", effect="live", order=142),
    ] = True
    joy_enabled: Annotated[
        bool,
        meta_field("愉悦反应", "是否允许事件引起愉悦变化。", "hormones", effect="live", order=143),
    ] = True
    hurt_enabled: Annotated[
        bool,
        meta_field("低落反应", "是否允许事件引起低落变化。", "hormones", effect="live", order=144),
    ] = True
    surprise_enabled: Annotated[
        bool,
        meta_field("惊讶反应", "是否允许事件引起惊讶变化。", "hormones", effect="live", order=145),
    ] = True
    # 半衰期（秒）：浓度降到一半要多久（03 号文档）。
    anger_half_life_seconds: Annotated[
        float,
        meta_field(
            "怒气半衰期（秒）",
            "没有新刺激时，怒气降到一半需要多少秒。",
            "hormones",
            order=146,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=600.0, gt=0)
    joy_half_life_seconds: Annotated[
        float,
        meta_field(
            "愉悦半衰期（秒）",
            "没有新刺激时，愉悦降到一半需要多少秒。",
            "hormones",
            order=147,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=900.0, gt=0)
    hurt_half_life_seconds: Annotated[
        float,
        meta_field(
            "低落半衰期（秒）",
            "没有新刺激时，低落降到一半需要多少秒。",
            "hormones",
            order=148,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=1800.0, gt=0)
    surprise_half_life_seconds: Annotated[
        float,
        meta_field(
            "惊讶半衰期（秒）",
            "没有新刺激时，惊讶降到一半需要多少秒。",
            "hormones",
            order=149,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=180.0, gt=0)
    # Planner assessment raises levels by base × intensity × confidence, capped per event (D69).
    base_amount: Annotated[
        float,
        meta_field(
            "基础增量",
            "计算一次激素反应时采用的起始增量。",
            "hormones",
            order=150,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.5, gt=0, le=1)
    max_single_rise: Annotated[
        float,
        meta_field(
            "单次增幅上限",
            "一个事件最多让激素值上涨多少。",
            "hormones",
            order=151,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.4, gt=0, le=1)
    # 把握低于这个值的判断不算，免得拿不准的猜测也让它动气。
    min_confidence: Annotated[
        float,
        meta_field(
            "判断把握下限",
            "判断的把握达到多少才会触发反应。",
            "hormones",
            order=152,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.3, ge=0, le=1)
    # 同一个人在窗口内反复触发，第 n 次乘以这个系数的 n − 1 次方，刷屏刷不出情绪。
    repeat_decay: Annotated[
        float,
        meta_field(
            "重复触发系数",
            "同类刺激重复出现时，后续反应按多大比例减弱。",
            "hormones",
            order=153,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.6, gt=0, le=1)
    repeat_window_seconds: Annotated[
        float,
        meta_field(
            "重复统计时段（秒）",
            "相隔多少秒以内的同类刺激算重复触发。",
            "hormones",
            order=154,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=600.0, gt=0)
    # 对某个人的怒气达到回击线，允许回击；回落到平息线以下，一场冲突结束；
    # 达到冷处理线，规划器可以选择不回（D69 第 3 条）。要满足 平息 < 回击 < 冷处理。
    calm_below: Annotated[
        float,
        meta_field(
            "怒气平息门槛",
            "怒气降到多少以下算冲突平息。",
            "hormones",
            order=155,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.2, ge=0, le=1)
    retaliate_at: Annotated[
        float,
        meta_field(
            "回击门槛",
            "怒气达到多少时允许回击。",
            "hormones",
            order=156,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.5, gt=0, le=1)
    cold_shoulder_at: Annotated[
        float,
        meta_field(
            "冷处理门槛",
            "怒气达到多少时开始冷处理。",
            "hormones",
            order=157,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.8, gt=0, le=1)
    # 同一场冲突里最多回击几次；到了就改成冷静回应。
    max_retaliations: Annotated[
        int,
        meta_field(
            "回击次数上限",
            "同一场冲突中最多允许回击多少次。",
            "hormones",
            order=158,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=3, ge=0)
    # 低落达到这个值，这次回复的长度上限降一档。
    hurt_shorten_at: Annotated[
        float,
        meta_field(
            "低落短回复门槛",
            "低落达到多少时缩短回复。",
            "hormones",
            order=159,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.5, gt=0, le=1)
    # 惊讶达到这个值，这一拍不等疲劳攒消息。
    surprise_at: Annotated[
        float,
        meta_field(
            "惊讶即时回复门槛",
            "惊讶达到多少时触发即时回复。",
            "hormones",
            order=160,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.5, gt=0, le=1)
    # 反馈里结果和预期把握差这么多，才算「差得很多」，触发惊讶。
    surprise_gap: Annotated[
        float,
        meta_field(
            "预期偏差门槛",
            "实际结果和预期相差多少才算意外。",
            "hormones",
            order=161,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.5, gt=0, le=1)

    @model_validator(mode="after")
    def _check_conflict_levels(self) -> Self:
        if not self.calm_below < self.retaliate_at < self.cold_shoulder_at:
            raise ValueError("要满足 calm_below < retaliate_at < cold_shoulder_at")
        return self


class CortisolConfig(BaseModel):
    """皮质醇启发的主动联系调节（D89、D91 与 3.8）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "启用调节",
            "根据本地时相和已结算的承诺失败推迟可选主动联系。",
            "cortisol",
            order=81,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = False
    # 上升段参考应激实验的采样时程，半衰期参考内源性分泌估计。行为校准见任务 3.8。
    rise_seconds: Annotated[
        float,
        meta_field(
            "上升时间（秒）",
            "从失败结算到该次增量达到峰值的时间。",
            "cortisol",
            order=82,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=600.0, ge=1, le=86400)
    half_life_seconds: Annotated[
        float,
        meta_field(
            "峰后半衰期（秒）",
            "达到峰值后增量降到一半所需的时间。",
            "cortisol",
            order=83,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=3960.0, ge=1, le=86400)
    # 无量纲软件参数，行为门槛由 3.7 离线回放校准。
    baseline_span: Annotated[
        float,
        meta_field(
            "昼夜跨度",
            "本地昼夜基线从谷值到峰值的无量纲跨度。",
            "cortisol",
            order=84,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.4, ge=0, le=1)
    failure_peak: Annotated[
        float,
        meta_field(
            "单次失败增量峰值",
            "一次结算失败可带来的最大无量纲增量。",
            "cortisol",
            order=85,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.55, ge=0, le=1)
    defer_at: Annotated[
        float,
        meta_field(
            "延后门槛",
            "读数达到门槛时，后续心跳会重新评估可选主动联系。",
            "cortisol",
            order=86,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=0.75, gt=0, le=1)


class EmpathyConfig(BaseModel):
    """同理心的配置（aureus.toml 的 [empathy]，设计见 docs/10-decisions.md 的 D72）。

    单次上限、刷屏递减、窗口和最低把握复用 [hormones] 的，不另设（D72 第 3 条）。
    下面的数值是随手挑的初值，没有实测依据。
    """

    # 严格类型，理由同 SafetyConfig：开关写成数字要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # Disabling empathy leaves the Planner assessment available for direct stimuli (D72).
    enabled: Annotated[
        bool,
        meta_field(
            "同理心",
            "需要来信判断、激素调节和合格的来信证据。关闭后仍可对直接刺激产生反应。",
            "empathy",
            order=184,
        ),
    ] = True
    # 基础量：共情上涨量 = 基础量 × 强度 × 把握 × 好感系数。比直接被冒犯的基础量小。
    base_amount: Annotated[
        float,
        meta_field(
            "共情基础量", "计算一次共情反应时采用的起始强度。", "empathy", effect="live", order=185
        ),
    ] = Field(default=0.3, gt=0, le=1)
    # 好感系数 = 下限 + (1 − 下限) × 好感 ÷ 100；下限大于 0，对讨厌的人共情变弱但不会反过来。
    affinity_floor: Annotated[
        float,
        meta_field(
            "好感系数下限",
            "好感很低时，计算共情至少使用这个系数。",
            "empathy",
            effect="live",
            order=186,
        ),
    ] = Field(default=0.2, ge=0, le=1)


class MoodConfig(BaseModel):
    """心情的配置（aureus.toml 的 [mood]，设计见 docs/10-decisions.md 的 D73）。

    下面的数值是随手挑的初值，没有实测依据，跑起来之后按表现调整。
    """

    # 严格类型，理由同 SafetyConfig：开关写成数字、数值写成字符串要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 心情的开关（D5）。关掉后不算心情、不进上下文、不谨慎。
    enabled: Annotated[
        bool, meta_field("心情调节", "是否让近期经历影响心情。", "mood", order=162)
    ] = True
    # 每件事对心情的影响按这个半衰期回落（秒），默认 6 小时：心情是几小时到几天的基调。
    half_life_seconds: Annotated[
        float,
        meta_field(
            "心情半衰期（秒）",
            "心情偏离平常水平的幅度减半需要多少秒。",
            "mood",
            order=163,
            readonly_reason="调整此项需编辑本机配置文件。",
        ),
    ] = Field(default=21600.0, gt=0)
    # 激素触发换成心情：贡献 = 权重 × 上涨量；愉悦记正，怒气和低落记负，惊讶不计。
    hormone_weight: Annotated[
        float,
        meta_field("激素影响权重", "激素变化对心情有多大影响。", "mood", effect="live", order=164),
    ] = Field(default=0.5, ge=0)
    # 反馈结果：成功加、失败减；失败分量更重。
    success_amount: Annotated[
        float, meta_field("成功增量", "一次成功让心情提高多少。", "mood", effect="live", order=165)
    ] = Field(default=0.05, ge=0)
    failure_amount: Annotated[
        float, meta_field("失败减量", "一次失败让心情降低多少。", "mood", effect="live", order=166)
    ] = Field(default=0.1, ge=0)
    # 每件事单次贡献的上限（绝对值）。
    max_single_change: Annotated[
        float,
        meta_field(
            "单次变化上限", "一件事最多能让心情改变多少。", "mood", effect="live", order=167
        ),
    ] = Field(default=0.2, gt=0, le=1)
    # 此刻的压力往下拉多少：−权重 × 压力，不累积。
    stress_weight: Annotated[
        float,
        meta_field(
            "压力影响权重", "压力对心情的下拉作用有多强。", "mood", effect="live", order=168
        ),
    ] = Field(default=0.3, ge=0, le=1)
    # 低于 cautious_below 进入谨慎，回到 recover_above 以上才恢复（D73 第 5 条）。
    cautious_below: Annotated[
        float,
        meta_field("谨慎门槛", "心情低于多少时进入谨慎状态。", "mood", effect="live", order=169),
    ] = Field(default=-0.3, ge=-1, le=1)
    recover_above: Annotated[
        float,
        meta_field(
            "恢复门槛",
            "心情必须高于此值才退出谨慎，恰好相等时维持原状态。",
            "mood",
            effect="live",
            order=170,
        ),
    ] = Field(default=-0.15, ge=-1, le=1)

    @model_validator(mode="after")
    def _check_caution_levels(self) -> Self:
        if not self.cautious_below < self.recover_above:
            raise ValueError("要满足 cautious_below < recover_above")
        return self
