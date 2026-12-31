"""人际、主动联系、日程与自主探索配置。"""

from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.config_types import (
    drop_legacy_keys,
)


class InitiativeConfig(BaseModel):
    """主动联系的配置（aureus.toml 的 [initiative]，设计见 D76、D338）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 主动联系默认关闭，只有用户明确打开后才考虑。
    enabled: Annotated[
        bool,
        meta_field(
            "主动联系",
            "开启后可主动联系符合条件的维护员。关闭好友和群聊选项仍可联系维护员；关闭总开关仍可浏览和回复来信。",
            "initiative",
            order=199,
        ),
    ] = False
    # 每个预算日最多主动发出几次；谨慎时减半，至少一次。
    max_per_day: Annotated[
        int,
        meta_field(
            "每日联系上限",
            "按预算日统计，首次确认送达时计一次，谨慎时减半。",
            "initiative",
            effect="live",
            order=200,
        ),
    ] = Field(default=6, ge=1, le=50)
    # 每连续一次没回应，考虑间隔翻倍，最多到上限（小时）。
    min_interval_hours: Annotated[
        float,
        meta_field(
            "最短联系间隔（小时）",
            "两次主动联系至少相隔多少小时。",
            "initiative",
            effect="live",
            order=201,
        ),
    ] = Field(default=1.0, ge=0.1, le=24.0)
    max_interval_hours: Annotated[
        float,
        meta_field(
            "最长联系间隔（小时）",
            "私聊连续未获回应时，等待间隔逐次翻倍，最多延长到这里。",
            "initiative",
            effect="live",
            order=202,
        ),
    ] = Field(default=48.0, gt=0)
    # 发出后等用户回应多久（小时）。
    answer_window_hours: Annotated[
        float,
        meta_field(
            "私聊回应时限（小时）",
            "主动私聊首次确认送达后，时限内收到的首条有效来信算作回应。"
            "恰好到期算超时，新设置只用于新发出的联系。",
            "initiative",
            effect="live",
            order=203,
        ),
    ] = Field(default=6.0, gt=0)
    group_answer_window_hours: Annotated[
        float,
        meta_field(
            "群聊回应时限（小时）",
            "主动群聊首次确认送达后，时限内收到的首条有效群消息算作回应。"
            "恰好到期算超时。新设置只用于新发言，不改变群聊联系间隔。",
            "initiative",
            effect="live",
            order=213,
        ),
    ] = Field(default=6.0, gt=0)
    # 连续几次没回应后停止，等用户先开口。
    give_up_after: Annotated[
        int,
        meta_field(
            "未回应次数上限",
            "连续多少次联系没有收到回应后停止尝试。",
            "initiative",
            effect="live",
            order=204,
        ),
    ] = Field(default=3, ge=1)
    allow_friends: Annotated[
        bool,
        meta_field(
            "主动私聊好友",
            "允许联系高好感且已开启自动回复的好友。",
            "initiative",
            effect="live",
            order=205,
        ),
    ] = True
    friend_min_affinity: Annotated[
        float,
        meta_field(
            "好友最低好感", "主动私聊好友需要达到的好感度。", "initiative", effect="live", order=206
        ),
    ] = Field(default=55.0, ge=0.0, le=100.0)
    allow_groups: Annotated[
        bool,
        meta_field(
            "主动群聊发言",
            "允许大厅在已开启自动回复且满足静默和间隔要求的群聊主动发言。",
            "initiative",
            effect="live",
            order=207,
        ),
    ] = True
    group_silent_minutes: Annotated[
        float,
        meta_field(
            "群聊静默时长（分钟）",
            "群聊静默达到此时长才考虑主动冒泡。",
            "initiative",
            effect="live",
            order=208,
        ),
    ] = Field(default=90.0, ge=5.0, le=1440.0)
    group_cooldown_hours: Annotated[
        float,
        meta_field(
            "群聊联系间隔（小时）",
            "两次主动在同一个群发言的最短间隔。",
            "initiative",
            effect="live",
            order=209,
        ),
    ] = Field(default=6.0, ge=0.5, le=72.0)
    share_findings_independently: Annotated[
        bool,
        meta_field(
            "主动分享探索收获",
            "允许尚未分享的探索收获独立触发主动联系。",
            "initiative",
            effect="live",
            order=210,
        ),
    ] = True
    share_reflection_independently: Annotated[
        bool,
        meta_field(
            "主动分享反思",
            "允许近期尚未分享的反思独立触发主动联系，仍遵守主动联系限制。",
            "initiative",
            effect="live",
            order=211,
        ),
    ] = True
    skip_cooldown_minutes: Annotated[
        float,
        meta_field(
            "复评间隔（分钟）",
            "规划器暂不开口后，到再次考虑同一目标的间隔。",
            "initiative",
            effect="live",
            order=212,
        ),
    ] = Field(default=30.0, ge=5.0, le=360.0)

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.min_interval_hours > self.max_interval_hours:
            raise ValueError("min_interval_hours 不能大于 max_interval_hours")
        return self


class FeedbackConfig(BaseModel):
    """反馈的配置（aureus.toml 的 [feedback]，设计见 docs/10-decisions.md 的 D67）。"""

    # 严格类型，理由同 SafetyConfig：窗口写成字符串或小数要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # The same outcomes inform confidence and mood (D67, D73).
    enabled: Annotated[
        bool,
        meta_field(
            "记录影响信心和心情的行动结果",
            "关闭后不再记录结果或用它们计算信心和心情。不会直接设置回复概率。",
            "feedback",
            order=191,
        ),
    ] = True
    # 自信取每个类别最近多少次有结果的行动（结果未知的不计入）。
    window_size: Annotated[
        int,
        meta_field(
            "反馈统计窗口", "统计时最多参考最近多少次结果。", "feedback", effect="live", order=192
        ),
    ] = Field(default=50, ge=1)
    # 有结果的次数少于这么多时，自信与先验 0.5 按样本数加权混合，并标「样本不足」。
    min_samples: Annotated[
        int,
        meta_field(
            "样本下限",
            "不足时按样本量向 0.5 靠拢，只有结果明确的行动计入。",
            "feedback",
            effect="live",
            order=193,
        ),
    ] = Field(default=10, ge=1)

    dialogue_feedback_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    dialogue_feedback_window_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=600, ge=60, le=3600
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.min_samples > self.window_size:
            raise ValueError("min_samples 不能大于 window_size，否则样本永远不够")
        return self


class JudgeConfig(BaseModel):
    """Planner's optional incoming-message assessment (D400)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "来信情绪判断",
            "精力允许时，规划器在决定是否回复的同时判断来信情绪，无需单独调用模型。",
            "judge",
            effect="live",
            order=187,
        ),
    ] = True
    state_context_enabled: Annotated[
        bool,
        meta_field(
            "判断时参考自身状态",
            "允许判断时参考规划器已有的自身状态。关闭后仍可调节回复方式。",
            "judge",
            effect="live",
            order=190,
        ),
    ] = True
    context_messages: Annotated[
        int,
        meta_field(
            "判断参考消息数",
            "提示规划器最多参考本会话已显示的最近几条历史消息。设为 0 时只判断本批来信。",
            "judge",
            effect="live",
            order=189,
        ),
    ] = Field(default=5, ge=0)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_settings(cls, value: object) -> object:
        """The Planner now owns model selection and timeout."""
        return drop_legacy_keys(value, ("organ", "timeout_seconds"))


class PeopleConfig(BaseModel):
    """人际的配置（aureus.toml 的 [people]，好感的设计见 docs/10-decisions.md 的 D71）。

    各项基础量和上限都是随手挑的初值，没有实测依据，跑起来之后按表现调整。
    """

    # 严格类型，理由同 SafetyConfig：好感写成字符串、开关写成数字要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 3.3 的迁移人物资料只影响正常回复，关掉后仍可查询来源。
    history_in_reply_enabled: Annotated[
        bool,
        meta_field(
            "回复参考人物资料",
            "是否在正常回复时带上与当前对话有关的迁入人物资料；关闭后仍可查看来源。",
            "people",
            order=172,
        ),
    ] = True
    # 回复上下文里最多带几条这个人的迁移资料；与记忆检索条数分开配置（D118）。
    history_in_reply_limit: Annotated[
        int,
        meta_field(
            "回复里的人物历史条数",
            "回复上下文里最多带几条这个人的迁移资料，范围 1–20。",
            "people",
            effect="live",
            order=173,
        ),
    ] = Field(default=5, ge=1, le=20)
    profile_alias_maintenance_in_reply_enabled: Annotated[
        bool,
        meta_field(
            "回复使用本地人物别名",
            "回复检索人物资料时，是否也用本地维护的别名匹配人物。",
            "people",
            effect="live",
            order=174,
        ),
    ] = True
    profile_content_maintenance_in_reply_enabled: Annotated[
        bool,
        meta_field(
            "回复使用本地画像修订",
            "关闭只影响回复使用本地画像正文或证据覆盖；网页仍保留维护记录。",
            "people",
            order=175,
        ),
    ] = True
    # 好感的总开关（D5）；关掉后不记变化、不进上下文。
    affinity_enabled: Annotated[
        bool, meta_field("好感调节", "是否根据互动经历调整好感。", "people", order=171)
    ] = True
    # 好感满分 100。初值只在第一次用到时采用，之后改配置不会回头改已有的好感（D71 第 3 条）。
    # 取不到 0 和 100：公式保证两端永远到不了，初值放在端点上就再也动不了了。
    user_initial_affinity: Annotated[
        float,
        meta_field(
            "用户初始好感", "首次建立用户资料时采用的好感值。", "people", effect="live", order=176
        ),
    ] = Field(default=80.0, gt=0, lt=100)
    stranger_affinity: Annotated[
        float, meta_field("陌生人初始好感", "初次遇到陌生人时采用的好感值。", "people", order=177)
    ] = Field(default=30.0, gt=0, lt=100)
    # Weight each Planner assessment by intensity, confidence and current affinity (D66).
    praise_amount: Annotated[
        float,
        meta_field("夸奖增量", "受到夸奖后好感增加多少。", "people", effect="live", order=178),
    ] = Field(default=3.0, ge=0)
    offense_amount: Annotated[
        float,
        meta_field("冒犯减量", "受到冒犯后好感减少多少。", "people", effect="live", order=179),
    ] = Field(default=4.0, ge=0)
    rejection_amount: Annotated[
        float, meta_field("拒绝减量", "被拒绝后好感减少多少。", "people", effect="live", order=180)
    ] = Field(default=2.0, ge=0)
    # 每个「一天」第一次有判断过的对话时，按互动量涨这么多（同样按好感打折）。
    interaction_amount: Annotated[
        float,
        meta_field(
            "日常互动增量", "当天有过交流时好感增加多少。", "people", effect="live", order=181
        ),
    ] = Field(default=0.5, ge=0)
    # 每个人每天涨、跌各自的上限，刷屏刷不动（D71 第 2 条）。
    daily_rise_cap: Annotated[
        float,
        meta_field(
            "每日增幅上限", "一天内好感最多可以增加多少。", "people", effect="live", order=182
        ),
    ] = Field(default=5.0, ge=0)
    daily_fall_cap: Annotated[
        float,
        meta_field(
            "每日降幅上限", "一天内好感最多可以减少多少。", "people", effect="live", order=183
        ),
    ] = Field(default=8.0, ge=0)
    # D295：关系块有独立预算，关闭后不执行观察或主动门禁。
    social_ledger_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    social_ledger_budget_chars: Annotated[int, FILE_ONLY_FIELD] = Field(default=350, ge=0, le=1200)
    thread_default_ttl_days: Annotated[int, FILE_ONLY_FIELD] = Field(default=10, ge=1, le=30)
    thread_max_ttl_days: Annotated[int, FILE_ONLY_FIELD] = Field(default=30, ge=1, le=30)
    thread_max_open_per_person: Annotated[int, FILE_ONLY_FIELD] = Field(default=5, ge=1, le=15)
    group_reflection_batch_size: Annotated[int, FILE_ONLY_FIELD] = Field(default=20, ge=5, le=100)
    group_reflection_cooldown_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=1800, ge=60, le=86400
    )
    neglect_daily_decay: Annotated[float, FILE_ONLY_FIELD] = Field(default=0.1, ge=0, le=0.5)
    neglect_initiative_block_at: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=0.6, ge=0.1, le=1
    )
    reconciliation_affinity_below: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=35.0, ge=1, le=80
    )
    reconciliation_positive_streak: Annotated[int, FILE_ONLY_FIELD] = Field(default=3, ge=2, le=10)


class AgendaConfig(BaseModel):
    """日程的配置（aureus.toml 的 [agenda]，设计见 docs/10-decisions.md 的 D74）。

    这里管记下承诺、到期提醒和兑现记账；自己去推进日程、主动联系对方是 2.8 的 [initiative]。
    """

    # 严格类型，理由同 SafetyConfig：开关写成数字、条数写成字符串要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 日程的开关（D5）。关掉后不记承诺、不提醒、不记兑现。
    enabled: Annotated[
        bool, meta_field("日程管理", "是否记录并跟进承诺和待办。", "agenda", order=194)
    ] = True
    # 每个人名下未完成的条目最多几条，超过的新承诺不记（防止被刷满）。
    max_open_per_person: Annotated[
        int,
        meta_field(
            "每人待办上限",
            "同一个人的未完成事项达到上限时，新的承诺不会记入日程。",
            "agenda",
            effect="live",
            order=195,
        ),
    ] = Field(default=20, ge=1)
    # 到期时间最远能定在几天后；更远的只丢掉时间，条目照记。
    max_due_days: Annotated[
        int,
        meta_field(
            "最远到期日（天）",
            "更远的承诺仍会记录，但不保存截止时间。",
            "agenda",
            effect="live",
            order=196,
        ),
    ] = Field(default=90, ge=1)
    # 到期后再过几天还没交代，就算过期（承诺失败）。
    expire_grace_days: Annotated[
        float,
        meta_field(
            "逾期宽限期（天）", "到期后再等多少天才标为过期。", "agenda", effect="live", order=197
        ),
    ] = Field(default=3.0, ge=0)
    # 回复时上下文里最多列几条这个人名下未完成的条目。
    context_items: Annotated[
        int,
        meta_field(
            "回复待办条数", "回复时最多带上多少条相关待办。", "agenda", effect="live", order=198
        ),
    ] = Field(default=5, ge=1)


class InterestsConfig(BaseModel):
    """兴趣的开关、容量和自行改动限额（D79）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "兴趣管理",
            "可以只记录和调整兴趣。开启自主探索前须先开启此项，关闭前请先停止探索。",
            "interests",
            order=205,
        ),
    ] = False
    max_active: Annotated[
        int,
        meta_field(
            "活跃兴趣上限", "同时可以保留多少个活跃兴趣。", "interests", effect="live", order=206
        ),
    ] = Field(default=10, ge=1, le=50)
    max_changes_per_day: Annotated[
        int,
        meta_field(
            "每日兴趣变更上限",
            "一天最多自行调整兴趣多少次。",
            "interests",
            effect="live",
            order=207,
        ),
    ] = Field(default=3, ge=0)


class ExplorationConfig(BaseModel):
    """只读小探索的频率、网页限制和总结器官（D79）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "自主探索",
            "空闲时可向搜索服务发送兴趣关键词、读取外部网页，并调用总结模型，可能产生费用。",
            "exploration",
            order=208,
        ),
    ] = False
    # 固定使用 summarizer 器官（D107）。
    organ: ClassVar[str] = "summarizer"
    search_provider: Annotated[
        Literal["none", "searxng"],
        meta_field(
            "搜索服务",
            "探索时使用哪个搜索服务。",
            "exploration",
            choice_labels={"none": "不使用搜索服务", "searxng": "SearXNG 搜索"},
            order=209,
        ),
    ] = "none"
    search_endpoint: Annotated[
        str,
        meta_field(
            "搜索服务地址",
            "填写 SearXNG 的完整搜索地址，例如 https://search.example.com/search。",
            "exploration",
            order=210,
        ),
    ] = ""
    max_per_day: Annotated[
        int,
        meta_field(
            "每日探索上限", "一天最多发起多少次探索。", "exploration", effect="live", order=211
        ),
    ] = Field(default=3, ge=1)
    min_interval_hours: Annotated[
        float,
        meta_field(
            "探索间隔下限（小时）",
            "两次探索至少相隔多少小时。",
            "exploration",
            effect="live",
            order=212,
        ),
    ] = Field(default=4.0, gt=0)
    max_results: Annotated[
        int,
        meta_field(
            "搜索结果上限",
            "一次探索最多查看多少条搜索结果。",
            "exploration",
            effect="live",
            order=213,
        ),
    ] = Field(default=5, ge=1, le=10)
    fetch_timeout_seconds: Annotated[
        float,
        meta_field("网页读取超时（秒）", "读取一个网页最多等待多少秒。", "exploration", order=214),
    ] = Field(default=10.0, gt=0, le=60)
    max_page_bytes: Annotated[
        int,
        meta_field(
            "网页体积上限（字节）",
            "读取一个网页时最多接收多少字节。",
            "exploration",
            effect="live",
            order=215,
        ),
    ] = Field(default=1048576, ge=1024, le=10485760)
    max_page_chars: Annotated[
        int,
        meta_field(
            "网页字数上限",
            "每个网页最多提取多少字符作为资料。",
            "exploration",
            effect="live",
            order=216,
        ),
    ] = Field(default=6000, ge=200, le=20000)
    share_within_days: Annotated[
        float,
        meta_field(
            "发现分享期限（天）",
            "多少天以内的探索发现可以在对话中分享。",
            "exploration",
            effect="live",
            order=217,
        ),
    ] = Field(default=3.0, gt=0)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_organ(cls, value: object) -> object:
        """旧配置里的 organ 照常读取、忽略（D107）。"""
        return drop_legacy_keys(value, ("organ",))

    @model_validator(mode="after")
    def _check_search_endpoint(self) -> Self:
        if not self.search_endpoint and self.search_provider == "none":
            return self
        try:
            endpoint = urlsplit(self.search_endpoint)
            valid = (
                endpoint.scheme in ("http", "https")
                and bool(endpoint.hostname)
                and endpoint.username is None
                and not endpoint.query
                and not endpoint.fragment
                and not any(character.isspace() for character in self.search_endpoint)
                and endpoint.port != 0
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(
                "search_endpoint 必须是完整的 HTTP(S) 搜索地址，且不能含凭据、查询参数或片段"
            )
        return self
