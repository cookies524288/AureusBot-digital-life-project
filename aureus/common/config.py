"""公共地基 common：配置读取。

运行配置在数据根目录下的 config/aureus.toml，不含密钥；文件不存在就全部用默认值。
密钥不归这里管：它们在加密的密钥库里，由 organs/api_keys.py 读取（D36，D52 第 3 条）。

配置缺字段、多字段或格式不对时，报错是中文，指出是哪个文件的哪个字段，
但不回显填进去的值：万一填错的是密钥，也不会被打印出来。
软件升级时新增的字段必须有默认值，旧配置文件照样能读（见 docs/14-user-data.md 第 3 节）。
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from aureus.common.budget_calendar import DEFAULT_DAY_START_HOUR, BudgetCalendar, load_timezone
from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.paths import AureusPaths

# 当前软件认识的配置格式版本。以后改了配置格式就加一，并写迁移说明。
CONFIG_FORMAT_VERSION = 1

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
DEFAULT_WEB_PORT = 28976
DEFAULT_WEB_INBOUND_QUEUE_LIMIT = 500
DEFAULT_EMOJI_REGISTRATION_LIMIT = 500
DEFAULT_THOUGHT_DEADLINE_SECONDS = 180.0
DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT = 2000
DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS = 60.0
QQEmojiID = Annotated[str, Field(pattern=r"^(?:0|[1-9][0-9]{0,9})$")]


class ConfigError(Exception):
    """配置文件或密钥有问题。消息是中文，说明是哪个文件的哪个字段。"""


def drop_legacy_keys(value: object, legacy_keys: tuple[str, ...]) -> object:
    """旧配置里已删除或已固定的键照常读取、静默丢弃，不报错（D107）。"""
    if isinstance(value, Mapping):
        return {key: item for key, item in value.items() if key not in legacy_keys}
    return value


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
            "月度Token额度", "每月能用多少模型额度。用完后暂停新的模型调用。", "safety", order=73
        ),
    ] = Field(default=None, gt=0)
    # 失控拦截的总开关（D5：每个内部机制都能单独关闭）。
    runaway_guard_enabled: Annotated[
        bool, meta_field("失控保护", "调用过密或连续失败时，暂停新的调用。", "safety", order=74)
    ] = True
    # 每分钟最多放行多少次调用；不写表示不限（默认，D135）。
    max_calls_per_minute: Annotated[
        int | None,
        meta_field(
            "每分钟调用上限",
            "一分钟内最多允许发起多少次模型调用。不写表示不限。",
            "safety",
            order=75,
        ),
    ] = Field(default=None, ge=1)
    # 模型测速的独立每分钟上限，不占用上面的名额；不写表示不限（默认，D135）。
    model_test_calls_per_minute: Annotated[
        int | None,
        meta_field(
            "测速每分钟上限",
            "一分钟内最多允许发起多少次模型测速。不写表示不限。",
            "safety",
            order=76,
        ),
    ] = Field(default=None, ge=1)
    max_consecutive_failures: Annotated[
        int, meta_field("连续失败上限", "连续失败达到多少次后暂停调用。", "safety", order=77)
    ] = Field(default=5, ge=1)
    failure_pause_seconds: Annotated[
        int,
        meta_field(
            "失败暂停时长（秒）", "触发失败保护后，等多少秒才允许再试。", "safety", order=78
        ),
    ] = Field(default=300, ge=1)
    # 网关同时放行的器官调用数（D117，修订 D48 的串行做法）。
    max_concurrent_organ_calls: Annotated[
        int,
        meta_field(
            "器官并发上限",
            "同时最多放行多少个器官调用，范围 1–8。保存后重启生效。",
            "safety",
            order=79,
        ),
    ] = Field(default=5, ge=1, le=8)


class StyleRule(BaseModel):
    """一条零 Token 出站替换规则。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1, max_length=80)
    pattern: str = Field(min_length=1, max_length=500)
    replacement: str = Field(max_length=500)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_replacement(self) -> Self:
        """在保存时校验正则以及替换引用。"""
        try:
            re.compile(self.pattern).sub(self.replacement, "")
        except re.error as error:
            raise ValueError(f"语气规则正则或替换值无效：{error.msg}") from error
        return self


class StyleGuardConfig(BaseModel):
    """回复出站前的本地语气守卫配置。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: Annotated[
        bool, meta_field("启用语气守卫", "使用本地规则整理回复。", "style_guard", order=38)
    ] = True
    strip_markdown_in_casual_chat: Annotated[
        bool,
        meta_field("简化闲聊格式", "移除闲聊中的标题、粗体和列表符号。", "style_guard", order=39),
    ] = True
    clean_ai_tropes: Annotated[
        bool, meta_field("移除客服尾句", "清理日常闲聊中多余的客服话术。", "style_guard", order=40)
    ] = True
    block_upstream_policy_errors: Annotated[
        bool,
        meta_field("拦截模型风控报错", "将命中的上游报错计为调用失败。", "style_guard", order=41),
    ] = True
    max_replace_per_rule: Annotated[
        int,
        meta_field(
            "单条规则的替换次数", "限制一条回复内每条规则可以替换多少处。", "style_guard", order=42
        ),
    ] = Field(default=3, ge=1, le=20)
    rules: Annotated[
        tuple[StyleRule, ...],
        meta_field(
            "语气替换规则",
            "填写 JSON 数组，每条规则包含 name、pattern、replacement 和 enabled。",
            "style_guard",
            order=43,
        ),
    ] = ()
    policy_error_patterns: Annotated[
        tuple[str, ...],
        meta_field(
            "风控报错识别规则", "填写由正则字符串组成的 JSON 数组。", "style_guard", order=44
        ),
    ] = (
        r"(?i)\b(?:i cannot|i can't|i am unable to)\b.*\b(?:policy|safety|request)\b",
        r"(?i)\bthis request (?:violates|is against) (?:our )?(?:policy|guidelines)\b",
    )

    @field_validator("policy_error_patterns")
    @classmethod
    def validate_policy_patterns(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        """拒绝无效的上游错误识别正则。"""
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"上游错误识别正则无效：{error.msg}") from error
        return patterns


class SpeechRule(BaseModel):
    """一句由维护者配置的发言规则。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str = Field(min_length=1, max_length=400)
    enabled: bool = True


class SpeechRuleGroup(BaseModel):
    """可供全局或特定会话选择的一组规则。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1, max_length=80)
    rules: tuple[SpeechRule, ...] = Field(default=(), max_length=20)
    casual: bool = True


class SpeechRulesConfig(BaseModel):
    """按稳定会话键选择当前发言规则。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    groups: Annotated[
        tuple[SpeechRuleGroup, ...],
        meta_field(
            "发言规则组",
            "填写 JSON 数组，每组包含 name、rules 和 casual，规则条目为 text 与 enabled。",
            "speech_rules",
            order=15,
        ),
    ] = ()
    active: Annotated[
        str, meta_field("全局规则组", "填写默认组名，空白表示未选择。", "speech_rules", order=16)
    ] = ""
    bindings: Annotated[
        dict[str, str],
        meta_field(
            "会话绑定", "填写以会话键为属性、规则组名为值的 JSON 对象。", "speech_rules", order=17
        ),
    ] = Field(default_factory=dict)

    @model_validator(mode="after")
    def known_groups(self) -> Self:
        """拒绝重复名称或指向不存在规则组的绑定。"""
        names = {group.name for group in self.groups}
        if len(names) != len(self.groups):
            raise ValueError("发言规则组名称重复")
        if (self.active and self.active not in names) or not set(self.bindings.values()) <= names:
            raise ValueError("发言规则组的绑定指向不存在的组")
        return self


class TypoConfig(BaseModel):
    """离线中文错别字实验配置，默认关闭。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: Annotated[
        bool,
        meta_field(
            "启用中文错别字",
            "让 QQ 普通文字回复偶尔出现可纠正的中文错字。",
            "chinese_typo",
            order=22,
        ),
    ] = False
    error_rate: Annotated[
        float,
        meta_field("单字替换概率", "单个字符被替换为易混字的概率。", "chinese_typo", order=23),
    ] = Field(default=0.01, ge=0.0, le=0.5)
    min_freq: Annotated[
        int, meta_field("最低字词频", "筛选替换候选时使用的最低字词频。", "chinese_typo", order=24)
    ] = Field(default=9, ge=0, le=10000)
    tone_error_rate: Annotated[
        float, meta_field("错声调概率", "替换时选取错声调候选的概率。", "chinese_typo", order=25)
    ] = Field(default=0.1, ge=0.0, le=1.0)
    word_replace_rate: Annotated[
        float, meta_field("整词替换概率", "将整词替换为易混词的概率。", "chinese_typo", order=26)
    ] = Field(default=0.006, ge=0.0, le=0.5)
    correction_max_cjk: Annotated[
        int,
        meta_field("纠错汉字上限", "最多对含多少个汉字的文本尝试纠错。", "chinese_typo", order=27),
    ] = Field(default=20, ge=1, le=200)
    blacklist: Annotated[
        tuple[str, ...],
        meta_field("错字黑名单", "填写由受保护字词组成的 JSON 数组。", "chinese_typo", order=28),
    ] = ()
    weight_direct: Annotated[
        float,
        meta_field(
            "直接纠错权重", "决定是否采用直接补发纠错的相对概率。", "chinese_typo", order=29
        ),
    ] = Field(default=0.35, ge=0.0)
    weight_quote: Annotated[
        float,
        meta_field(
            "引用纠错权重", "决定是否采用引用原消息纠错的相对概率。", "chinese_typo", order=30
        ),
    ] = Field(default=0.25, ge=0.0)
    weight_recall: Annotated[
        float,
        meta_field("撤回重发权重", "决定是否采用撤回并重发的相对概率。", "chinese_typo", order=31),
    ] = Field(default=0.20, ge=0.0)
    weight_none: Annotated[
        float, meta_field("保留错字权重", "决定是否保留错字的相对概率。", "chinese_typo", order=32)
    ] = Field(default=0.20, ge=0.0)
    last_correction_enabled: Annotated[
        bool,
        meta_field(
            "允许推迟至末段纠错", "分段发送时允许把纠错延后到最后一段。", "chinese_typo", order=33
        ),
    ] = True
    last_correction_probability: Annotated[
        float,
        meta_field(
            "推迟纠错概率",
            "允许延迟纠错时，决定将纠错延至最后一段的概率。",
            "chinese_typo",
            order=34,
        ),
    ] = Field(default=0.5, ge=0.0, le=1.0)
    recall_delay_seconds: Annotated[
        float | None,
        meta_field(
            "撤回延迟秒数", "错字消息送达后，至少等待多少秒再撤回。", "chinese_typo", order=35
        ),
    ] = Field(default=None, ge=0.0, le=30.0)
    disable_recall_in_private: Annotated[
        bool,
        meta_field(
            "私聊禁用撤回纠错", "普通私聊保留其他纠错方式，关闭撤回重发。", "chinese_typo", order=36
        ),
    ] = True


class HeartbeatConfig(BaseModel):
    """心跳的配置（aureus.toml 的 [heartbeat]，设计见 docs/10-decisions.md 的 D41）。"""

    # 和 SafetyConfig 一样用严格类型：写成字符串或 true/false 的数字直接报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    session_notes_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    session_notes_max_items: Annotated[int, FILE_ONLY_FIELD] = Field(default=5, ge=1, le=15)
    session_notes_max_item_chars: Annotated[int, FILE_ONLY_FIELD] = Field(default=80, ge=20, le=200)
    session_notes_max_total_chars: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=300, ge=50, le=1000
    )
    session_notes_cooldown_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=600, ge=0, le=86400
    )
    session_notes_judge_guard_enabled: Annotated[bool, FILE_ONLY_FIELD] = True

    # 没有新消息时，隔多少真实秒跳一拍（02 号文档第 3 节“例如每分钟一次”）。
    # 不许小于 1 秒：写成 0.001 之类的数字，心跳就会空转、占满一个 CPU 核。
    tick_interval_seconds: Annotated[
        float,
        meta_field("心跳间隔（秒）", "程序每隔多少秒检查一次待处理的事。", "heartbeat", order=80),
    ] = Field(default=60.0, ge=1)
    # 已废弃（D69 第 7 条）：旧的四种神经递质模型已删，这个开关不再起作用。
    # 写了它的旧配置照常启动，启动时警告一次；下个阶段删掉这个字段。None 表示没写。
    advance_biomodel: Annotated[bool | None, FILE_ONLY_FIELD] = None
    # 每拍算出的认知状态是否在自述变化时写进时间线（D34、D41 第 4 条；D5 每个机制都能单独关）。
    broadcast_cognitive_state: Annotated[
        bool, meta_field("状态变化记录", "是否把认知状态的变化记进时间线。", "heartbeat", order=87)
    ] = True
    # 关闭时最多等进行中的器官调用多少秒，等不到就取消（D41 第 6 条）。
    shutdown_grace_seconds: Annotated[
        float,
        meta_field(
            "关机等待上限（秒）", "关机时最多给正在执行的任务多少秒收尾。", "heartbeat", order=88
        ),
    ] = Field(default=60.0, ge=0)
    thought_deadline_seconds: Annotated[
        float,
        meta_field(
            "单轮思考时限（秒）",
            "从开始思考计时，超时只结束生成，不发送假回复。填 0 关闭；保存后重启生效。",
            "heartbeat",
            order=108,
        ),
    ] = DEFAULT_THOUGHT_DEADLINE_SECONDS
    # 回复时带上最近多少条对话（包括刚收到的新消息）。
    recent_message_limit: Annotated[
        int, meta_field("常规对话条数", "平时回复时可以参考最近多少条对话。", "heartbeat", order=89)
    ] = Field(default=20, ge=1)
    # 正文就绪后最多再等表情多久，超时就只发文字（D117）。
    emoji_selection_grace_seconds: Annotated[
        float,
        meta_field(
            "表情等待宽限（秒）",
            "正文就绪后最多等多久让表情一起发。超过时先发文字；启用补发后，仍可在本轮稍后发表情。",
            "heartbeat",
            order=90,
        ),
    ] = Field(default=0.8, ge=0, le=5)
    reply_organ: ClassVar[str] = "replyer"
    # 兼容原配置。各档位的回复流程都先请求规划器。
    planning_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    # D94：只关闭自主翻阅及规划器的特别关心调整，保留重要来信唤醒。
    inbox_attention_enabled: Annotated[
        bool,
        meta_field(
            "自主翻阅和特别关心调整",
            "允许自主翻阅收件箱，并由规划器调整特别关心；关闭后仍会因重要来信唤醒。",
            "heartbeat",
            order=94,
        ),
    ] = True
    # 每轮每会话最多读这么多条最新未读，其余自动标已读（D145）。
    inbox_read_limit: Annotated[
        int,
        meta_field(
            "自主翻阅条数上限",
            "每轮每会话最多读这么多条最新未读，回复针对这批；更早没读到的自动标已读，不堆积。"
            "优先来信单独处理。保存后重启生效。",
            "heartbeat",
            order=95,
        ),
    ] = Field(default=15, ge=1, le=200)
    inbox_residence_seconds: Annotated[
        float,
        meta_field(
            "会话驻留时长（秒）",
            "回复后留在当前会话继续接收消息的时间；设为零关闭，其他值为三十到三千六百秒。",
            "heartbeat",
            order=56,
        ),
    ] = Field(default=300.0, ge=0, le=3600)
    mention_pull_enabled: Annotated[
        bool,
        meta_field(
            "优先读取点名消息",
            "优先读取提及自己或特别关心联系人的消息；不会授予抢占当前思考的权限。",
            "heartbeat",
            order=57,
        ),
    ] = True
    idle_priority_handoff_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    conversation_boredom_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    conversation_boredom_window_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=600, ge=60, le=3600
    )
    conversation_boredom_reply_window: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=5, ge=2, le=20
    )
    conversation_boredom_min_samples: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=2, ge=2, le=20
    )
    conversation_boredom_high_at: Annotated[float, FILE_ONLY_FIELD] = Field(default=0.6, ge=0, le=1)
    # 消息防抖档位（D142）：off 不等待；fast/natural/steady 的等待规则见 heartbeat/debounce.py。
    # 群聊和私聊共用一个档位。
    message_debounce_mode: Annotated[
        Literal["off", "fast", "natural", "steady"],
        meta_field(
            "消息防抖档位",
            "合并同一会话短时间内连续来信的等待档位：关闭不等待；快速安静 1 秒、活跃 3 秒、同人 1 "
            "秒、换人 0.5 秒；自然 2/5/2/0.5 秒；沉稳 "
            "4/7/4/2 秒。三档共用规则：裸图开批至少 4 秒，批次内纯表情包不延长，整批最多 8 秒，"
            "@或提及最多 1 秒。群聊和私聊共用一个档位。保存后重启生效。",
            "heartbeat",
            choice_labels={"off": "关闭", "fast": "快速", "natural": "自然", "steady": "沉稳"},
            order=96,
        ),
    ] = "steady"
    # 快速反应模式（D142）：规划器使用流式请求，新消息可打断并带上新消息重来。
    planner_message_steering: Annotated[
        bool,
        meta_field(
            "快速反应模式",
            "开启时规划器使用流式请求，思考期间的新消息可以打断并带上新消息重来；"
            "关闭后规划器不被打断，只按防抖等待。保存后重启生效。",
            "heartbeat",
            order=97,
        ),
    ] = True
    # 一轮规划最多因新消息打断重来几次；0 表示从不打断（D142）。
    planner_steering_max_interrupts: Annotated[
        int,
        meta_field(
            "打断重来上限",
            "一轮规划最多因新消息打断重来几次，范围 0–20；0 表示从不打断。用尽后本轮不再打断，"
            "保证最终回复。保存后重启生效。",
            "heartbeat",
            order=98,
        ),
    ] = Field(default=0, ge=0, le=20)
    # Planner 工具循环上限（D158）；第 1 小步仍保持每轮单工具行为。
    inner_monologue_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    inner_monologue_max_age_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=7200, ge=300, le=86400
    )
    planner_deferred_tools_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    tool_result_preview_chars: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=1000, ge=300, le=4000
    )
    tool_micro_compact_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    tool_micro_compact_min_steps: Annotated[int, FILE_ONLY_FIELD] = Field(default=5, ge=3, le=16)
    tool_micro_compact_keep_recent: Annotated[int, FILE_ONLY_FIELD] = Field(default=3, ge=1, le=8)
    planner_context_max_tokens: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=12000, ge=2000, le=128000
    )
    planner_max_rounds: Annotated[
        int,
        meta_field(
            "规划工具轮数上限",
            "一轮思考中最多执行多少轮工具查询，达到上限后停止继续查询。",
            "heartbeat",
            order=60,
        ),
    ] = Field(default=8, ge=1, le=32)
    planner_max_calls_per_round: Annotated[
        int,
        meta_field(
            "每轮规划工具上限", "一次规划响应最多允许执行多少个工具调用。", "heartbeat", order=61
        ),
    ] = Field(default=4, ge=1, le=8)
    planner_max_total_calls: Annotated[
        int,
        meta_field(
            "本次规划工具总上限",
            "一次思考的所有规划轮次合计最多执行多少个工具调用。",
            "heartbeat",
            order=62,
        ),
    ] = Field(default=12, ge=1, le=64)
    planner_duplicate_call_limit: Annotated[
        int,
        meta_field(
            "重复规划工具上限",
            "同一工具与同一参数最多允许重复调用多少次，避免无限查询。",
            "heartbeat",
            order=63,
        ),
    ] = Field(default=2, ge=1, le=5)
    plan_organ: ClassVar[str] = "planner"
    qq_emoji_collection_enabled: Annotated[
        bool,
        meta_field(
            "QQ 表情收集",
            "允许从收到的 QQ 消息收集表情，并识别表情内容。",
            "qq",
            group="emoji",
            order=276,
        ),
    ] = False
    qq_emoji_selection_enabled: Annotated[
        bool,
        meta_field(
            "QQ 回复表情选择",
            "回复计划需要表情时，允许从可发送的候选中选取。",
            "qq",
            group="emoji",
            order=277,
        ),
    ] = True
    qq_emoji_followup_enabled: Annotated[
        bool,
        meta_field(
            "正文后补发表情",
            "正文全部送达后，可补发计划中尚未选好的表情；本轮未安排表情时，按正文语气匹配，"
            "没选到合适的就不发。",
            "qq",
            group="emoji",
            order=278,
        ),
    ] = True
    qq_emoji_followup_seconds: Annotated[
        float,
        meta_field(
            "表情补发时限（秒）",
            "补发表情最多等多久。超过时限就不再补发。",
            "qq",
            group="emoji",
            order=279,
        ),
    ] = Field(default=15.0, gt=0, le=120)
    qq_emoji_followup_threshold: Annotated[
        float,
        meta_field(
            "补图匹配阈值",
            "正文送达后的补图标签匹配下限，范围 0–1；不影响规划器点名的表情。",
            "qq",
            group="emoji",
            order=261,
        ),
    ] = Field(default=0.25, ge=0, le=1)
    qq_emoji_followup_quiet_seconds: Annotated[
        float,
        meta_field(
            "补图前静默（秒）",
            "正文全部送达之后，至少安静这么久才尝试选图；同会话新来信会取消。",
            "qq",
            group="emoji",
            order=281,
        ),
    ] = Field(default=4.0, ge=0, le=120)
    qq_emoji_followup_round_window_seconds: Annotated[
        float,
        meta_field(
            "随机补图轮次时限（秒）",
            "从本轮开始投递计时，与表情补发时限相比取更早的期限。",
            "qq",
            group="emoji",
            order=282,
        ),
    ] = Field(default=90.0, gt=0, le=120)
    qq_emoji_followup_cooldown_seconds: Annotated[
        float,
        meta_field(
            "正文补图冷却（秒）",
            "从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 60，0 "
            "不限制补图间隔。",
            "qq",
            group="emoji",
            order=283,
        ),
    ] = Field(default=60.0, ge=0, le=86400)
    qq_emoji_duel_cooldown_seconds: Annotated[
        float,
        meta_field(
            "自动斗图冷却（秒）",
            "从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 180，0 "
            "不限制斗图间隔。",
            "qq",
            group="emoji",
            order=290,
        ),
    ] = Field(default=180.0, ge=0, le=86400)
    qq_emoji_had_emoji_window_seconds: Annotated[
        float,
        meta_field(
            "近期已发表情窗口（秒）",
            "本轮开始前这么久内发过图片表情或贴过表情，就不再随机补图。",
            "qq",
            group="emoji",
            order=284,
        ),
    ] = Field(default=15.0, ge=0, le=120)
    qq_emoji_play_enabled: Annotated[
        bool,
        meta_field(
            "计划斗图与复读",
            "允许回复计划在不同群友接连发同类内容时跟一次表情、图片或短句。",
            "qq",
            group="emoji",
            order=285,
        ),
    ] = True
    qq_emoji_duel_enabled: Annotated[
        bool,
        meta_field(
            "随机斗图",
            "不同群友连续发图时，偶尔接一张相近的已登记表情。",
            "qq",
            group="emoji",
            order=286,
        ),
    ] = True
    qq_emoji_duel_threshold: Annotated[
        int,
        meta_field(
            "随机斗图人数",
            "连续发图至少来自这么多不同群友，才会尝试斗图。",
            "qq",
            group="emoji",
            order=287,
        ),
    ] = Field(default=2, ge=2, le=20)
    qq_emoji_duel_probability: Annotated[
        float,
        meta_field(
            "随机斗图概率",
            "0–1；0 关闭随机斗图，不影响明确安排的群聊动作。",
            "qq",
            group="emoji",
            order=288,
        ),
    ] = Field(default=0.4, ge=0, le=1)
    qq_emoji_duel_window_seconds: Annotated[
        float,
        meta_field(
            "群友连续发图窗口（秒）", "只看这段时间内的连续图片。", "qq", group="emoji", order=289
        ),
    ] = Field(default=120.0, gt=0, le=3600)
    qq_reaction_enabled: Annotated[
        bool,
        meta_field(
            "随机贴原生表情",
            "只对获准群聊里的其他群友原消息贴表情，不发文字。",
            "qq",
            group="actions",
            order=291,
        ),
    ] = True
    qq_reaction_probability: Annotated[
        float,
        meta_field(
            "普通消息贴表情概率",
            "0–1；用于不含明显情绪关键词的群聊消息。",
            "qq",
            group="actions",
            order=292,
        ),
    ] = Field(default=0.04, ge=0, le=1)
    qq_reaction_keyword_probability: Annotated[
        float,
        meta_field(
            "关键词贴表情概率",
            "0–1；用于包含明显情绪关键词的群聊消息。",
            "qq",
            group="actions",
            order=293,
        ),
    ] = Field(default=0.1, ge=0, le=1)
    qq_reaction_cooldown_seconds: Annotated[
        float,
        meta_field(
            "贴表情冷却（秒）",
            "独立于随机补图和斗图，只在同一会话的随机贴表情成功后开始。",
            "qq",
            group="actions",
            order=294,
        ),
    ] = Field(default=180.0, ge=0, le=86400)
    qq_reaction_min_text_length: Annotated[
        int,
        meta_field(
            "贴表情的最短文本", "不对比此长度更短的文本贴表情。", "qq", group="actions", order=295
        ),
    ] = Field(default=2, ge=1, le=500)
    qq_reaction_allowed_ids: Annotated[
        list[QQEmojiID],
        meta_field(
            "随机贴表情白名单",
            "填写 QQ 原生表情数字 ID，用逗号或空格分隔；留空不随机贴。",
            "qq",
            group="actions",
            order=296,
        ),
    ] = Field(
        default=[
            "76",
            "307",
            "285",
            "66",
            "147",
            "424",
            "49",
            "38",
            "277",
            "265",
            "63",
            "212",
            "5",
            "9",
            "350",
            "175",
            "344",
            "187",
            "144",
            "311",
            "59",
            "46",
            "37",
            "13",
            "124",
            "20",
            "293",
            "182",
            "264",
            "271",
            "356",
            "357",
            "319",
            "355",
            "99",
            "360",
            "12",
            "28",
            "30",
            "118",
            "320",
            "333",
            "60",
            "74",
            "75",
            "22",
            "25",
            "462",
            "106",
        ],
        max_length=100,
    )
    qq_emoji_maintenance_enabled: Annotated[
        bool,
        meta_field(
            "QQ 表情定期复查",
            "定期检查表情库候选的可用状态，更新可发送的候选。",
            "qq",
            group="emoji",
            order=297,
        ),
    ] = True
    qq_emoji_registration_limit: Annotated[
        int,
        meta_field(
            "表情登记上限", "限制新增活跃登记；不自动撤销旧登记。", "qq", group="emoji", order=298
        ),
    ] = Field(default=DEFAULT_EMOJI_REGISTRATION_LIMIT, ge=1)
    qq_emoji_review_auto_register: Annotated[
        bool,
        meta_field(
            "审核后自动登记",
            "审核通过且有原件、描述和容量时自动登记；容量满会明确显示待登记。",
            "qq",
            group="emoji",
            order=299,
        ),
    ] = Field(default=True, strict=True)
    qq_emoji_candidate_limit: Annotated[
        int,
        meta_field(
            "表情候选上限",
            "向量排序整个候选集之后再取此上限，范围 1–200。",
            "qq",
            group="emoji",
            order=300,
        ),
    ] = Field(default=50, ge=1, le=200)
    qq_emoji_image_similarity_enabled: Annotated[
        bool,
        meta_field(
            "表情图片相似选择",
            "仅用图片向量进行斗图或相似图选择，不用文字匹配图片向量。",
            "qq",
            group="emoji",
            order=301,
        ),
    ] = Field(default=True, strict=True)
    qq_emoji_inbound_match_enabled: Annotated[
        bool,
        meta_field(
            "入站表情库匹配",
            "QQ 标为表情的图片先在唯一主图片向量空间中查找已登记表情；命中后复用已有说明，"
            "不调用看图器官。关闭后按原流程识别。",
            "qq",
            group="emoji",
            order=302,
        ),
    ] = Field(default=True, strict=True)
    qq_emoji_inbound_match_threshold: Annotated[
        float,
        meta_field(
            "入站表情匹配阈值",
            "最高余弦相似度至少达到此值才命中，范围 0.50–0.99；越高越保守。",
            "qq",
            group="emoji",
            order=303,
        ),
    ] = Field(default=0.90, ge=0.50, le=0.99, allow_inf_nan=False)
    qq_emoji_inbound_match_margin: Annotated[
        float,
        meta_field(
            "入站表情匹配领先差距",
            "第一名要比第二名至少高出此差值才命中，范围 0–0.20，避免相似候选难以区分。",
            "qq",
            group="emoji",
            order=304,
        ),
    ] = Field(default=0.03, ge=0.0, le=0.20, allow_inf_nan=False)
    qq_emoji_cooldown_seconds: Annotated[
        float,
        meta_field(
            "表情冷却（秒）",
            "自动或补发表情之间的最短间隔；0 关闭冷却，范围 0–86400 秒。",
            "qq",
            group="emoji",
            order=305,
        ),
    ] = Field(default=180.0, ge=0, le=86400, allow_inf_nan=False)
    qq_emoji_replacement_suggestion_enabled: Annotated[
        bool,
        meta_field(
            "表情替换建议",
            "默认关闭。只在手动请求时通过表情器官建议一个旧登记，可能收费，不自动改动目录。",
            "qq",
            group="emoji",
            order=306,
        ),
    ] = False
    qq_emoji_visual_enabled: Annotated[
        bool,
        meta_field(
            "QQ 表情视觉选择",
            "让视觉模型直接看候选表情图片来选择，开启后不走语义或文字选择。",
            "qq",
            group="emoji",
            order=307,
        ),
    ] = True
    qq_emoji_semantic_refresh_seconds: Annotated[
        float,
        meta_field(
            "表情语义缓存刷新间隔（秒）",
            "表情描述的向量候选使用多久后需要重新检查。",
            "qq",
            group="emoji",
            order=308,
        ),
    ] = Field(default=300.0, gt=0, allow_inf_nan=False)
    qq_emoji_semantic_threshold: Annotated[
        float,
        meta_field(
            "表情语义相似度下限",
            "表情与当前语境的相似度至少达到多少才允许按语义选中。",
            "qq",
            group="emoji",
            order=309,
        ),
    ] = Field(default=0.3, ge=0, le=1, allow_inf_nan=False)
    # 节省档、低电量（含透支保护）时带上最近多少条对话；都不会超过 recent_message_limit。
    saving_message_limit: Annotated[
        int,
        meta_field("节省档对话条数", "节省精力时可以参考最近多少条对话。", "heartbeat", order=99),
    ] = Field(default=10, ge=1)
    low_message_limit: Annotated[
        int,
        meta_field("低电量对话条数", "低电量时可以参考最近多少条对话。", "heartbeat", order=100),
    ] = Field(default=5, ge=1)
    # 说话方式（路线图 1.7，D60）：把一段回复拆成几条短消息发出。关掉后整段一条发出。
    split_reply_enabled: Annotated[
        bool, meta_field("分条回复", "允许把一次回复拆成多条消息发出。", "heartbeat", order=101)
    ] = True
    reply_split_mode: Annotated[
        Literal["natural", "explicit"],
        meta_field(
            "回复分段方式",
            "自然分段选合适的停顿；仅按显式标记分段时，没有标记就整条发。"
            "关闭分条回复时两种方式都不拆。",
            "heartbeat",
            choice_labels={"natural": "自然分段", "explicit": "仅按显式标记分段"},
            order=102,
        ),
    ] = "natural"
    short_reply_skip_split_max_chars: Annotated[
        int,
        meta_field(
            "不分段的最长短回复",
            "清理格式标记后不超过此字数时整条发送。填 0 关闭；保存后重启生效。",
            "heartbeat",
            order=103,
        ),
    ] = Field(default=0, ge=0, le=500)
    chat_reminders_enabled: Annotated[
        bool,
        meta_field(
            "聊天提醒",
            "允许建立、查看和取消自己的提醒。到期后重新判断是否开口，不保证一定发消息。",
            "qq",
            group="tools",
            order=310,
        ),
    ] = True
    chat_nudges_enabled: Annotated[
        bool,
        meta_field(
            "主人的限时叮嘱",
            "验证过的主人可在私聊里给获准会话留叮嘱。该会话实际发言成功后，这条叮嘱就用掉。",
            "qq",
            group="tools",
            order=311,
        ),
    ] = True
    chat_rechecks_enabled: Annotated[
        bool,
        meta_field(
            "稍后回看与续话",
            "允许等一会儿再看本会话，也可以在正文送达后再看一次。新来信会取消原来的等待。",
            "qq",
            group="tools",
            order=312,
        ),
    ] = True
    chat_group_lookup_enabled: Annotated[
        bool,
        meta_field(
            "查询 QQ 群",
            "主人私聊可问账号所在的群；群友只能按完整群名或群号确认当前群，不能列群。",
            "qq",
            group="tools",
            order=313,
        ),
    ] = True
    chat_meme_lookup_enabled: Annotated[
        bool,
        meta_field(
            "查询通用梗",
            "只查内置和本机补充的公开释义；未收录时不猜，也不联网。",
            "qq",
            group="tools",
            order=314,
        ),
    ] = True
    chat_meme_glossary: Annotated[
        dict[
            Annotated[str, Field(min_length=1, max_length=60)],
            Annotated[str, Field(min_length=1, max_length=300)],
        ],
        meta_field(
            "自定义梗词典",
            "这里只显示本机补充的条数。要添加或更改释义，请编辑数据目录的 config/aureus.toml。",
            "qq",
            group="tools",
            order=315,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default_factory=dict, max_length=500)
    chat_assets_enabled: Annotated[
        bool,
        meta_field(
            "受托发送素材",
            "只发送维护者给当前 QQ 会话放行的普通图片或文件。开启不代表能访问任意本机文件。",
            "qq",
            group="tools",
            order=316,
        ),
    ] = True
    # 一段回复最多拆成几条。
    max_reply_messages: Annotated[
        int, meta_field("回复条数上限", "一次回复最多拆成多少条。", "heartbeat", order=104)
    ] = Field(default=4, ge=1)
    # 一条至少多少个字；更短的句子并进相邻的一句。
    min_message_chars: Annotated[
        int, meta_field("分条字数下限", "拆分时每条至少保留多少个字。", "heartbeat", order=105)
    ] = Field(default=4, ge=1)
    incomplete_reply_grace_minutes: Annotated[
        int,
        meta_field(
            "旧草稿核对宽限（分钟）",
            "启动后核对超过宽限的未结清草稿，只检查已记录内容与回执，不自动补发。",
            "heartbeat",
            order=58,
        ),
    ] = Field(default=10, ge=1, le=1440)
    stop_segments_on_failure: Annotated[
        bool,
        meta_field(
            "分段失败停止后续",
            "文字段投递失败时停止本轮尚未发送的后续段，不自动重试。",
            "heartbeat",
            order=59,
        ),
    ] = True
    typing_delay_enabled: Annotated[
        bool,
        meta_field(
            "分段打字延迟", "模拟输入后续分段所需的用时。保存后重启生效。", "heartbeat", order=106
        ),
    ] = True
    quote_once_per_message: Annotated[
        bool,
        meta_field(
            "同一原件只引用一次", "以 QQ 投递回执记录已成功引用的原件。", "heartbeat", order=45
        ),
    ] = True
    reply_review_escalate_at: Annotated[
        int, meta_field("再审升级次数", "达到此次数后增加收敛提示。", "heartbeat", order=18)
    ] = Field(default=2, ge=1, le=5)
    reply_review_max_vetoes: Annotated[
        int, meta_field("再审上限", "达到上限后关闭本轮的再审标记。", "heartbeat", order=19)
    ] = Field(default=3, ge=1, le=8)
    reply_review_window_seconds: Annotated[
        int, meta_field("再审窗口", "单位秒。", "heartbeat", order=20)
    ] = Field(default=300, ge=30, le=1800)
    fact_boundary_guard_enabled: Annotated[
        bool,
        meta_field("私聊事实边界", "在私聊中提醒区分已确认事实与猜测。", "heartbeat", order=21),
    ] = True
    nightly_reflection_enabled: Annotated[
        bool,
        meta_field(
            "夜间沉淀", "在日记收尾后生成沉淀笔记，次日进入工作记忆。", "heartbeat", order=37
        ),
    ] = True
    quote_auto_enabled: Annotated[
        bool,
        meta_field(
            "自动引用较远的回复目标",
            "只影响 auto；规划器显式 always/never 优先。不支持引用的通道和非文字动作不会引用。",
            "qq",
            group="actions",
            order=273,
        ),
    ] = True
    quote_distance_threshold: Annotated[
        int,
        meta_field(
            "自动引用消息距离",
            "目标之后同会话普通消息达到此数量时引用，范围 1–100；默认 8。",
            "qq",
            group="actions",
            order=274,
        ),
    ] = Field(default=8, ge=1, le=100)
    quote_max_age_seconds: Annotated[
        float,
        meta_field(
            "自动引用时间阈值（秒）",
            "目标达到此年龄时引用，范围 0–86400；默认 120，0 仅关闭时间条件。",
            "qq",
            group="actions",
            order=275,
        ),
    ] = Field(default=120.0, ge=0, le=86400)
    typing_speed_multiplier: Annotated[
        float,
        meta_field(
            "分段打字速度倍率",
            "仅在分段打字延迟启用时生效。1 保持原速，2 表示用时减半。保存后重启生效。",
            "heartbeat",
            order=107,
        ),
    ] = Field(default=1.0, ge=0.1, le=10, allow_inf_nan=False)
    typing_han_seconds: Annotated[
        float,
        meta_field(
            "每个汉字用时（秒）",
            "计算后续分段的打字时间时，每个汉字累加的秒数。保存后重启生效。",
            "heartbeat",
            order=109,
        ),
    ] = Field(default=0.9, ge=0, allow_inf_nan=False)
    typing_other_seconds: Annotated[
        float,
        meta_field(
            "每个其他字符用时（秒）",
            "计算后续分段的打字时间时，每个非汉字字符累加的秒数。保存后重启生效。",
            "heartbeat",
            order=110,
        ),
    ] = Field(default=0.38, ge=0, allow_inf_nan=False)
    typing_jitter_min_seconds: Annotated[
        float,
        meta_field(
            "随机延迟下限（秒）",
            "每个后续分段额外等待的最少秒数。保存后重启生效。",
            "heartbeat",
            order=111,
        ),
    ] = Field(default=0.3, ge=0, allow_inf_nan=False)
    typing_jitter_max_seconds: Annotated[
        float,
        meta_field(
            "随机延迟上限（秒）",
            "每个后续分段额外等待的最多秒数。保存后重启生效。",
            "heartbeat",
            order=112,
        ),
    ] = Field(default=1.7, ge=0, allow_inf_nan=False)
    # 用户在 identity.toml 里改了设定后，这次运行的系统上下文里告诉它哪几层被改了（D62）。
    # 只说哪几层，不给旧内容；时间线照样记，关掉只影响它知不知道。
    identity_changes_in_prompt: Annotated[
        bool,
        meta_field("设定变更提示", "回复时提醒模型你修改过哪些人设层。", "heartbeat", order=113),
    ] = True
    # 扮演模式（路线图 1.12，D65）：实验对照组，默认关闭。开启时 open_core 不创建身体和样本存储，
    # 所有身体信号机制都不起作用，系统上下文里只写一段固定的「你有精力和心情」让模型自己演。
    # 月度上限、失控拦截、急停、权限检查这些安全检查照常生效。
    roleplay_mode: Annotated[bool, FILE_ONLY_FIELD] = False
    working_memory_enabled: Annotated[
        bool,
        meta_field(
            "工作记忆",
            "把已感知的近期经历和滚动摘要作为对话资料。保存后重启生效。",
            "heartbeat",
            order=91,
        ),
    ] = True
    # 每轮上下文只保留最新的这么多条，更早的丢弃出上下文，不删除时间线和收件箱原件（D146）。
    working_memory_capacity: Annotated[
        int,
        meta_field(
            "工作记忆容量",
            "每轮上下文最多保留最新这么多条，更早的丢弃出上下文（不删除原件）；"
            "累计达到此条数时整理最早的经历。默认 50。保存后重启生效。",
            "heartbeat",
            order=92,
        ),
    ] = Field(default=50, ge=2, le=300)
    # 每次整理后保留的近期原文条数；默认值随 D146 从 25 改为 20。
    working_memory_retain: Annotated[
        int,
        meta_field(
            "保留近期经历条数",
            "每次整理后保留在工作记忆中的原始经历条数。默认 20。保存后重启生效。",
            "heartbeat",
            order=93,
        ),
    ] = Field(default=20, ge=1)

    @property
    def effective_qq_emoji_duel_cooldown_seconds(self) -> float:
        """旧配置显式设置共享冷却时，斗图继续沿用该值（D232）。"""
        if "qq_emoji_duel_cooldown_seconds" in self.model_fields_set:
            return self.qq_emoji_duel_cooldown_seconds
        if "qq_emoji_followup_cooldown_seconds" in self.model_fields_set:
            return self.qq_emoji_followup_cooldown_seconds
        return self.qq_emoji_duel_cooldown_seconds

    @field_validator("thought_deadline_seconds")
    @classmethod
    def validate_thought_deadline(cls, value: float) -> float:
        """D148：0 关闭；启用时允许 30～900 秒的单轮生成时限。"""
        if value != 0 and not 30 <= value <= 900:
            raise ValueError("单轮思考时限必须为 0 或 30～900 秒。")
        return value

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_organ_names(cls, value: object) -> object:
        """旧配置可照常读取，但规划和回复固定走内置器官的模型绑定。

        表情语义开关已删，向量模型配好后自动启用，旧键同样丢弃（D107）。
        """
        return drop_legacy_keys(
            value,
            (
                "plan_organ",
                "reply_organ",
                "qq_emoji_semantic_enabled",
                "qq_emoji_followup_probability",
            ),
        )

    @model_validator(mode="before")
    @classmethod
    def map_legacy_debounce_fields(cls, value: object) -> object:
        """旧防抖字段照常读取并映射到新字段，显式新值优先（D142）。

        `inbox_debounce_enabled=false` 映射为关闭防抖且不打断；`inbox_debounce_max_restarts`
        映射为打断上限；`inbox_debounce_seconds` 和 `inbox_debounce_max_wait_seconds` 被档位
        与整批 8 秒上限取代，直接丢弃。旧键不报错，旧配置能启动。
        """
        if not isinstance(value, Mapping):
            return value
        data = dict(value)
        enabled = data.pop("inbox_debounce_enabled", None)
        restarts = data.pop("inbox_debounce_max_restarts", None)
        data.pop("inbox_debounce_seconds", None)
        data.pop("inbox_debounce_max_wait_seconds", None)
        if enabled is False:
            data.setdefault("message_debounce_mode", "off")
            data.setdefault("planner_message_steering", False)
        if isinstance(restarts, int) and not isinstance(restarts, bool):
            data.setdefault("planner_steering_max_interrupts", restarts)
        return data

    @field_validator("inbox_residence_seconds")
    @classmethod
    def validate_residence_seconds(cls, value: float) -> float:
        """驻留窗口为 0（关闭）或至少 30 秒（D148）。"""
        if 0 < value < 30:
            raise ValueError("inbox_residence_seconds 必须为 0 或 30–3600 秒")
        return value

    @model_validator(mode="after")
    def validate_typing_jitter(self) -> Self:
        """打字随机延迟的下限不能超过上限。"""
        if self.typing_jitter_min_seconds > self.typing_jitter_max_seconds:
            raise ValueError("typing_jitter_min_seconds 不能超过 typing_jitter_max_seconds")
        return self

    @model_validator(mode="after")
    def validate_working_memory_window(self) -> Self:
        """保留的近期焦点必须比工作记忆容量小。"""
        if self.working_memory_retain >= self.working_memory_capacity:
            raise ValueError("working_memory_retain 必须小于 working_memory_capacity")
        return self

    @model_validator(mode="after")
    def validate_conversation_boredom_samples(self) -> Self:
        """无聊值最少样本数不能超过纳入计算的回复窗口。"""
        if self.conversation_boredom_min_samples > self.conversation_boredom_reply_window:
            raise ValueError(
                "conversation_boredom_min_samples 不能超过 conversation_boredom_reply_window"
            )
        return self


AttentionDriftLevel = Literal["subtle", "active", "scattered", "wild"]
AttentionAnchorPolicy = Literal["strict", "balanced", "loose"]
AttentionReactionStyle = Literal["reserved", "natural", "lively"]


class AttentionDriftConfig(BaseModel):
    """回复器的注意力漂移风格（D177）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "启用注意力漂移",
            "仅在最近消息有触发点时，提示回复器可以短暂联想。",
            "attention_drift",
            order=46,
        ),
    ] = True
    drift_level: Annotated[
        AttentionDriftLevel,
        meta_field(
            "漂移档位",
            "控制回复中联想和拐弯的强度。",
            "attention_drift",
            choice_labels={
                "subtle": "轻微漂移",
                "active": "活跃联想",
                "scattered": "明显发散",
                "wild": "强烈跳跃",
            },
            order=47,
        ),
    ] = "scattered"
    anchor_policy: Annotated[
        AttentionAnchorPolicy,
        meta_field(
            "回钩策略",
            "控制联想后回到当前话题或回复对象的程度。",
            "attention_drift",
            choice_labels={"strict": "严格回钩", "balanced": "自然回钩", "loose": "宽松关联"},
            order=48,
        ),
    ] = "balanced"
    reaction_style: Annotated[
        AttentionReactionStyle,
        meta_field(
            "短反应风格",
            "控制是否用短句、吐槽或语气词开头。",
            "attention_drift",
            choice_labels={
                "reserved": "少量短反应",
                "natural": "自然短反应",
                "lively": "活泼短反应",
            },
            order=49,
        ),
    ] = "lively"


class VisionConfig(BaseModel):
    """普通会话图片的直连预算与后台描述开关（D185）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "视觉模型直接看图",
            "只给支持看图的规划或回复模型附图，不影响后台生成说明。",
            "vision",
            order=50,
        ),
    ] = True
    max_images_per_request: Annotated[
        int,
        meta_field(
            "单次附图上限", "每次请求最多附带几张普通图片；填零不附图。", "vision", order=51
        ),
    ] = Field(default=3, ge=0, le=10)
    history_scan_limit: Annotated[
        int,
        meta_field(
            "选图回看条数",
            "筛选普通图片时回看多少条历史记录，不改变规划器的文字上下文。",
            "vision",
            order=52,
        ),
    ] = Field(default=20, ge=1, le=50)
    image_max_side: Annotated[
        int,
        meta_field(
            "附图最长边（像素）",
            "等比缩小超过此尺寸的图片，不放大小图或改变原件。",
            "vision",
            order=53,
        ),
    ] = Field(default=512, ge=256, le=2048)
    background_descriptions: Annotated[
        bool,
        meta_field(
            "后台图片说明", "在当前会话后台生成缺少的普通图片说明，不阻塞规划。", "vision", order=54
        ),
    ] = True
    background_description_limit: Annotated[
        int,
        meta_field(
            "每轮后台描述上限", "每轮最多处理多少张缺少说明的普通图片。", "vision", order=55
        ),
    ] = Field(default=8, ge=1, le=20)


class IndexingConfig(BaseModel):
    """配置好嵌入模型后自动持续建索引（aureus.toml 的 [indexing]，设计见 D125）。"""

    # 严格类型，理由同 SafetyConfig：开关写成数字、条数写成字符串要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 总开关（D5）。关掉后回到回复后按需补建、人工维护和收到图片时索引。
    auto_build_enabled: Annotated[
        bool,
        meta_field(
            "自动构建索引",
            "配置嵌入模型后在后台补建索引；关闭后保留按需索引和人工维护。",
            "indexing",
            order=64,
        ),
    ] = True
    # 后台构建器每批最多处理多少条表达、表情描述或图片；范围 1–200。
    batch_size: Annotated[
        int,
        meta_field(
            "每批索引条数",
            "后台每批最多处理多少条表达、表情描述或图片，范围一到二百。",
            "indexing",
            order=65,
        ),
    ] = Field(default=32, ge=1, le=200)
    # 两批之间等待多少秒；0 表示不额外等待，让出一拍就继续。
    interval_seconds: Annotated[
        float,
        meta_field(
            "索引批次间隔（秒）",
            "两批后台索引之间等待的秒数；零表示让出执行机会后继续。",
            "indexing",
            order=66,
        ),
    ] = Field(default=5.0, ge=0, le=3600, allow_inf_nan=False)


class BodyConfig(BaseModel):
    """身体信号的可调参数（aureus.toml 的 [body]，设计见 04 号文档、D53）。

    每个信号都有自己的开关（D5）；社交需求在 Phase 2 和主动社交一起做（D53）。
    """

    # 严格类型，理由同 SafetyConfig。allow_inf_nan=False：TOML 能写 nan 和 inf。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    # 精力信号的总开关（D5：每个信号都能单独关）。关掉后不再按每日额度限制调用，
    # 精力记为「不限」；月度 token 上限仍然生效，那是安全检查，不归身体管。
    energy_enabled: Annotated[
        bool, meta_field("精力调节", "是否根据剩余额度调节活动。", "body", order=114)
    ] = True
    # 每日额度里只留给回应用户的比例（04 号文档第 4 节）：可选的调用用到
    # 额度的 (1 - 这个比例) 就停，剩下的只给用户。
    user_reserve_fraction: Annotated[
        float, meta_field("用户预留比例", "留出多大比例的额度供用户对话使用。", "body", order=115)
    ] = Field(default=0.15, ge=0, lt=1)
    # 是否把身体状态摘要放进给大模型的系统上下文（04 号文档第 6 节，D58）。
    # 关掉后它不知道自己的身体状态，被问起时没有事实可说；行为影响不受这个开关管。
    state_in_prompt_enabled: Annotated[
        bool, meta_field("身体状态提示", "回复前是否把当下的身体状态告诉模型。", "body", order=116)
    ] = True
    # 档位分界，按「精力 = 今日剩余额度 ÷ 今日额度」算；低于第一个数进节省档，
    # 低于第二个进低电量，低于第三个进透支保护（04 号文档第 4 节）。
    saving_below: Annotated[
        float, meta_field("节省档门槛", "剩余精力低于这个比例时进入节省档。", "body", order=117)
    ] = Field(default=0.5, gt=0, le=1)
    low_below: Annotated[
        float, meta_field("低电量门槛", "剩余精力低于这个比例时进入低电量档。", "body", order=118)
    ] = Field(default=0.2, gt=0, le=1)
    overdraft_below: Annotated[
        float, meta_field("透支保护门槛", "剩余精力低于这个比例时启动透支保护。", "body", order=119)
    ] = Field(default=0.05, ge=0, le=1)

    # 疲劳（04 号文档第 5 节，D57、D190）：来自最近一段时间的器官调用时间，
    # 按半衰期折算成有效负荷；前 fatigue_free_calls 次有效调用不增加疲劳。
    fatigue_enabled: Annotated[
        bool, meta_field("疲劳调节", "是否根据近期调用情况计算疲劳。", "body", order=120)
    ] = True
    # 看最近多少分钟的调用。
    fatigue_window_minutes: Annotated[
        int, meta_field("疲劳统计时段（分钟）", "计算疲劳时回看最近多少分钟。", "body", order=121)
    ] = Field(default=30, ge=1)
    # 有效负荷超过免费额度后，再满这么多次，疲劳就是 100%。
    fatigue_full_calls: Annotated[
        int,
        meta_field(
            "满疲劳调用数", "有效负荷超过免费额度后，再满这么多次算达到满疲劳。", "body", order=122
        ),
    ] = Field(default=60, ge=1)
    # 免费额度按有效调用计：前这么多次有效调用不增加疲劳（D190）。
    fatigue_free_calls: Annotated[
        int,
        meta_field(
            "疲劳免费调用次数",
            "前这么多次有效调用不增加疲劳；范围 0–1000，默认 30。",
            "body",
            order=123,
        ),
    ] = Field(default=30, ge=0, le=1000)
    # 每次调用的权重按 0.5 ** (距今分钟 / 这个半衰期) 衰减；越短恢复越快（D190）。
    fatigue_decay_half_life_minutes: Annotated[
        float,
        meta_field(
            "疲劳恢复半衰期（分钟）",
            "停止模型调用后，每过这么久负荷减半；范围大于 0 到 1440 分钟，默认 5。",
            "body",
            order=124,
        ),
    ] = Field(default=5.0, gt=0, le=1440)
    # 疲劳达到这个比例算「偏高」。
    fatigue_high_at: Annotated[
        float, meta_field("高疲劳门槛", "疲劳值达到多少算偏高。", "body", order=125)
    ] = Field(default=0.7, gt=0, le=1)
    # 偏高时，收到消息后先等这么多秒再开始回，攒几条一起回。
    fatigue_batch_seconds: Annotated[
        float,
        meta_field(
            "疲劳合并等待（秒）", "疲劳时等多少秒，把收到的消息合在一起回。", "body", order=126
        ),
    ] = Field(default=20.0, ge=0)

    # 压力（D57、D153）：来自最近的调用失败率。
    stress_enabled: Annotated[
        bool, meta_field("压力调节", "是否根据调用失败情况计算压力。", "body", order=127)
    ] = True
    # 看最近多少次调用；失败次数不足这么多次时按这个数当分母，免得第一次失败就是 100%。
    stress_window_calls: Annotated[
        int, meta_field("压力统计次数", "计算压力时参考最近多少次调用。", "body", order=128)
    ] = Field(default=20, ge=1)
    # 压力达到这个比例算「偏高」，会发一次自检通知。
    stress_high_at: Annotated[
        float, meta_field("高压力门槛", "压力值达到多少算偏高。", "body", order=129)
    ] = Field(default=0.6, gt=0, le=1)
    # 压力偏高时回复做法比精力档位低一档（D70）；回落到偏高线一半以下才恢复。
    # 关掉后压力只自检、不降档。
    stress_lowers_tier: Annotated[
        bool, meta_field("高压力降档", "压力偏高时是否降低回复档位。", "body", order=130)
    ] = True

    # 社交需求（D76）：距上次和用户有效对话越久，越想主动聊聊。
    social_need_enabled: Annotated[
        bool, meta_field("社交需求", "是否随独处时间累计社交需求。", "body", order=131)
    ] = True
    # 上涨曲线的时间常数（小时），一个时间常数后约为 63%。
    social_need_time_constant_hours: Annotated[
        float,
        meta_field(
            "社交积累时间（小时）", "时间越长，独处时社交需求上升得越慢。", "body", order=132
        ),
    ] = Field(default=12.0, gt=0)
    # 达到这个比例，才可能成为主动联系的原因。
    social_need_high_at: Annotated[
        float, meta_field("高社交需求门槛", "社交需求达到多少算偏高。", "body", order=133)
    ] = Field(default=0.7, gt=0, le=1)

    # 睡眠（D57）：夜间时段，当地时间；开始大于结束表示跨过午夜（比如 23 到 7）。
    sleep_enabled: Annotated[
        bool, meta_field("睡眠节律", "是否采用夜间作息。", "body", order=134)
    ] = True
    night_start_hour: Annotated[
        int, meta_field("夜间开始时间", "每天几点开始夜间作息。", "body", order=135)
    ] = Field(default=1, ge=0, le=23)
    night_end_hour: Annotated[
        int, meta_field("夜间结束时间", "每天几点结束夜间作息。", "body", order=136)
    ] = Field(default=7, ge=0, le=23)
    # 夜里定时拍的间隔；只会比白天慢，不会更快。有新消息时照样马上醒来。
    night_tick_interval_seconds: Annotated[
        float, meta_field("夜间心跳间隔（秒）", "夜里每隔多少秒检查一次待办。", "body", order=137)
    ] = Field(default=300.0, ge=1)

    # 身体信号样本（D64）：心跳每隔一段时间把当时的读数记一行，观察台画曲线靠它。
    # 观察台是独立进程、只读数据库，看不到心跳内存，所以读数要先进数据库。
    # 总开关关掉后不写样本，观察台显示「没有样本」。
    sample_enabled: Annotated[
        bool, meta_field("身体采样", "是否定期记录身体状态。", "body", order=138)
    ] = True
    # 两次记样本之间隔多少秒。
    sample_interval_seconds: Annotated[
        float, meta_field("采样间隔（秒）", "两次身体状态采样之间相隔多少秒。", "body", order=139)
    ] = Field(default=60.0, ge=1)
    # 样本留多少天，启动时清掉更早的行。样本只是读数、不是经历，
    # 所以不受时间线只追加的规则约束（D64 第 2 条）。
    sample_retention_days: Annotated[
        int, meta_field("样本保留期（天）", "身体状态的历史读数保存多少天。", "body", order=140)
    ] = Field(default=30, ge=1)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_stress_backlog_full(cls, value: object) -> object:
        """旧配置里的 stress_backlog_full 照常读取、忽略（D153）。"""
        return drop_legacy_keys(value, ("stress_backlog_full",))

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if not self.overdraft_below < self.low_below < self.saving_below:
            raise ValueError("档位分界要满足 overdraft_below < low_below < saving_below")
        if self.night_start_hour == self.night_end_hour:
            raise ValueError(
                "夜间时段的开始和结束不能是同一个钟点；不想要夜间时段就关掉 sleep_enabled"
            )
        return self


class InitiativeConfig(BaseModel):
    """主动联系用户的配置（aureus.toml 的 [initiative]，设计见 D76）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 主动联系默认关闭，只有用户明确打开后才考虑。
    enabled: Annotated[
        bool, meta_field("主动联系", "是否允许主动发起联系。", "initiative", order=199)
    ] = False
    # 每个预算日最多主动发出几次；谨慎时减半，至少一次。
    max_per_day: Annotated[
        int, meta_field("每日联系上限", "一天最多主动联系多少次。", "initiative", order=200)
    ] = Field(default=2, ge=1)
    # 每连续一次没回应，考虑间隔翻倍，最多到上限（小时）。
    min_interval_hours: Annotated[
        float,
        meta_field(
            "最短联系间隔（小时）", "两次主动联系至少相隔多少小时。", "initiative", order=201
        ),
    ] = Field(default=3.0, gt=0)
    max_interval_hours: Annotated[
        float,
        meta_field(
            "最长联系间隔（小时）",
            "调整联系频率时，间隔最多延长到多少小时。",
            "initiative",
            order=202,
        ),
    ] = Field(default=48.0, gt=0)
    # 发出后等用户回应多久（小时）。
    answer_window_hours: Annotated[
        float,
        meta_field(
            "回应等待时间（小时）",
            "主动联系后，多久以内的回复算作这次联系的回应。",
            "initiative",
            order=203,
        ),
    ] = Field(default=6.0, gt=0)
    # 连续几次没回应后停止，等用户先开口。
    give_up_after: Annotated[
        int,
        meta_field(
            "未回应次数上限", "连续多少次联系没有收到回应后停止尝试。", "initiative", order=204
        ),
    ] = Field(default=3, ge=1)

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.min_interval_hours > self.max_interval_hours:
            raise ValueError("min_interval_hours 不能大于 max_interval_hours")
        return self


class TimeConfig(BaseModel):
    """「一天」和「一个月」怎么划分（aureus.toml 的 [time]，D53 第 4 条）。"""

    # 严格类型，理由同 SafetyConfig。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # IANA 时区名，比如 "Asia/Shanghai"。不写就用这台电脑设置的时区。
    timezone: Annotated[
        str | None, meta_field("时区", "程序按哪个地区的当地时间运行。", "time", order=249)
    ] = Field(default=None, min_length=1)
    # 一天从当地几点开始；每月 1 日的这个时刻算新的一个月。
    day_start_hour: Annotated[
        int, meta_field("换日时间", "每天从几点开始算新的一天。", "time", order=250)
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


class WebConfig(BaseModel):
    """网页通道的配置（aureus.toml 的 [web]，设计见 docs/10-decisions.md 的 D63、D53 第 5 条）。"""

    # 严格类型，理由同 SafetyConfig：端口写成字符串要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 网页通道的总开关（D5）；关掉后 aureus chat 不启动网页服务。
    enabled: Annotated[
        bool,
        meta_field(
            "网页服务",
            "是否启动网页管理界面。",
            "web",
            order=252,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = True
    # 默认只监听本机 127.0.0.1；打开后监听局域网，手机才能用。
    # 局域网里是不加密的 HTTP，同一 Wi-Fi 下有人抓包能看到内容（D53 第 5 条）。
    allow_remote: Annotated[
        bool,
        meta_field(
            "局域网访问",
            "是否允许同一局域网内的其他设备访问网页。",
            "web",
            order=253,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = False
    # 监听端口。默认值是随手挑的、不常被占用的端口，占用了可以改；
    # 不许小于 1024：那一段在不少系统上需要管理员权限。
    port: Annotated[
        int,
        meta_field(
            "网页端口",
            "浏览器使用哪个端口连接网页服务。",
            "web",
            order=254,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=DEFAULT_WEB_PORT, ge=1024, le=65535)
    # 登录状态的有效天数，从最后一次活动算起，每次请求续期（D63 第 7 条）。
    session_days: Annotated[
        int, meta_field("登录有效期（天）", "登录后最多多少天需要重新验证。", "web", order=255)
    ] = Field(default=7, ge=1)
    # 登录失败限流（按 IP）：窗口内失败这么多次，就在锁定期内拒绝这个 IP 的登录（D63 第 7 条）。
    login_max_failures: Annotated[
        int, meta_field("登录失败上限", "统计时段内失败多少次后暂时锁定登录。", "web", order=256)
    ] = Field(default=7, ge=1)
    login_window_seconds: Annotated[
        int,
        meta_field("失败统计时段（秒）", "统计登录失败次数时回看最近多少秒。", "web", order=257),
    ] = Field(default=300, ge=1)
    login_lockout_seconds: Annotated[
        int,
        meta_field("登录锁定时长（秒）", "触发锁定后等待多少秒才能重新登录。", "web", order=258),
    ] = Field(default=30, ge=1)
    qq_avatars_enabled: Annotated[
        bool,
        meta_field(
            "平台会话 QQ 头像",
            "只通过服务端读取获准会话的 QQ 头像；关闭后显示像素头像。",
            "qq",
            group="scope",
            order=268,
        ),
    ] = True
    incremental_updates_enabled: Annotated[
        bool,
        meta_field(
            "网页增量更新",
            "通过事件与增量读取更新聊天和时间线，避免反复重新加载完整列表。",
            "web",
            order=70,
        ),
    ] = True
    # D310：所有设备共享同一激活材质包，网页可即时切换。
    theme_pack: Annotated[str, FILE_ONLY_FIELD] = Field(
        default="builtin-warm-paper", pattern=r"^[a-z0-9][a-z0-9-]{0,63}$"
    )
    # 跨请求总览运行快照；默认关闭，维护者验收后显式启用（D261）。
    overview_snapshot_cache_enabled: Annotated[bool, FILE_ONLY_FIELD] = False
    inbound_queue_limit: Annotated[
        int,
        meta_field(
            "网页私聊等候上限",
            "所有网页共享；满载明确拒收，QQ 和终端不受影响。范围 10～5000，0 关闭。重启后生效。",
            "web",
            order=259,
        ),
    ] = Field(default=DEFAULT_WEB_INBOUND_QUEUE_LIMIT, ge=0, le=5000)
    # 事件循环超过这么多秒没有响应时记录调用栈；0 关闭看门狗（D203 第 6 条）。
    # 两个循环共用这个值：网页线程和心跳所在的循环。
    loop_stall_log_seconds: Annotated[
        float,
        meta_field(
            "事件循环卡顿日志",
            "事件循环超过该秒数没有响应时，记录卡顿时长和调用栈；0 关闭。范围 0.1～10，"
            "重启后生效。",
            "web",
            order=260,
        ),
    ] = Field(default=0.5, ge=0, le=10)

    @field_validator("loop_stall_log_seconds")
    @classmethod
    def check_loop_stall_log_seconds(cls, seconds: float) -> float:
        """只允许关闭或设置至少 0.1 秒；太小的值会把正常调度也记成卡顿。"""
        if 0 < seconds < 0.1:
            raise ValueError("loop_stall_log_seconds 须为 0 或 0.1 到 10")
        return seconds

    @field_validator("inbound_queue_limit")
    @classmethod
    def check_inbound_queue_limit(cls, limit: int) -> int:
        """只允许关闭或设置至少十条待处理消息。"""
        if 0 < limit < 10:
            raise ValueError("网页入站上限须为 0 或 10 到 5000")
        return limit


class QzoneConfig(BaseModel):
    """独立的 QQ 空间开关与行动配额。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: Annotated[
        bool,
        meta_field("启用 QQ 空间", "开启后按下方权限和预算处理 QQ 空间动态。", "qzone", order=1),
    ] = False
    browse_enabled: Annotated[
        bool, meta_field("允许浏览", "允许查看空间动态。", "qzone", order=2)
    ] = True
    like_enabled: Annotated[
        bool, meta_field("允许动态点赞", "允许给空间动态点赞，受每日额度限制。", "qzone", order=3)
    ] = True
    comment_enabled: Annotated[
        bool,
        meta_field(
            "允许评论（需权限）", "允许给空间动态留言，仍需开通评论权限。", "qzone", order=4
        ),
    ] = False
    post_enabled: Annotated[
        bool,
        meta_field("允许发说说（需权限）", "允许发布动态，仍需开通发帖权限。", "qzone", order=5),
    ] = False
    bot_work_directory: Annotated[
        str,
        meta_field(
            "Bot 个人工作目录",
            "填写运行 Aureus 的本机绝对目录。保存并重启后，在 Gallery "
            "子目录手动放入可公开发布的图片。留空关闭图库。",
            "qzone",
            order=6,
        ),
    ] = ""
    browse_cooldown_seconds: Annotated[
        int, meta_field("浏览冷却（秒）", "距离上一次浏览至少要等待多少秒。", "qzone", order=7)
    ] = Field(default=3600, ge=300, le=86400)
    post_cooldown_seconds: Annotated[
        int, meta_field("发帖冷却（秒）", "两次发帖之间至少要等待多少秒。", "qzone", order=8)
    ] = Field(default=21600, ge=600, le=604800)
    comment_cooldown_seconds: Annotated[
        int, meta_field("评论冷却（秒）", "两次评论之间至少要等待多少秒。", "qzone", order=9)
    ] = Field(default=1800, ge=60, le=86400)
    max_browses_per_day: Annotated[
        int, meta_field("每日浏览上限", "每天最多可浏览空间多少次。", "qzone", order=10)
    ] = Field(default=6, ge=0, le=48)
    max_posts_per_day: Annotated[
        int, meta_field("每日发帖上限", "每天最多可发布多少条动态。", "qzone", order=11)
    ] = Field(default=1, ge=0, le=10)
    max_comments_per_day: Annotated[
        int, meta_field("每日评论上限", "每天最多可发布多少条评论。", "qzone", order=12)
    ] = Field(default=5, ge=0, le=50)
    max_likes_per_day: Annotated[
        int, meta_field("每日动态点赞上限", "每天最多可给多少条动态点赞。", "qzone", order=13)
    ] = Field(default=15, ge=0, le=100)
    allowed_friend_account_ids: Annotated[
        tuple[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")], ...],
        meta_field("空间好友账号白名单", "填写 QQ 账号字符串的 JSON 数组。", "qzone", order=14),
    ] = ()

    @field_validator("bot_work_directory")
    @classmethod
    def check_bot_work_directory(cls, value: str) -> str:
        """空值停用图库，填写时只接受运行主机上的本地绝对路径。"""
        directory = value.strip()
        path = Path(directory)
        if directory and (
            "\0" in directory or not path.is_absolute() or path.drive.startswith("\\\\")
        ):
            raise ValueError("Bot 个人工作目录须填写本机绝对路径，或留空关闭公开图库")
        return directory


class QQConfig(BaseModel):
    """QQ 正向 WebSocket 的部署参数（路线图 3.6）"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    enabled: Annotated[
        bool,
        meta_field(
            "启用 QQ 通道",
            "决定启动时是否连接 QQ 网关收发消息。",
            "qq",
            group="connection",
            order=262,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = False
    endpoint: Annotated[
        str,
        meta_field(
            "QQ 网关地址",
            "程序主动连接的 QQ 网关 WebSocket 服务地址。",
            "qq",
            group="connection",
            order=263,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = ""
    account_id: Annotated[
        str,
        meta_field(
            "QQ 机器人账号",
            "用于确认网关登录账号与当前配置一致的 QQ 号。",
            "qq",
            group="connection",
            order=264,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default="", pattern=r"^(?:[1-9][0-9]{0,19})?$")
    # 不写 = 所有群和私聊；填写后只允许该群和本人普通私聊（D136）。
    allowed_group_id: Annotated[
        str | None,
        meta_field(
            "允许的 QQ 群（可选）",
            "不写表示允许所有群和私聊；填写后只允许该群和本人普通私聊。",
            "qq",
            group="scope",
            order=265,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")
    token_key: Annotated[str, FILE_ONLY_FIELD] = Field(
        default="", pattern=r"^(?:AUREUS_KEY_[A-Z0-9_]+)?$"
    )
    profile_like_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    profile_like_max_per_target_per_day: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=10, ge=1, le=20
    )
    profile_like_max_total_per_day: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=50, ge=1, le=500
    )
    action_timeout_seconds: Annotated[
        float,
        meta_field(
            "QQ 操作超时（秒）",
            "向 QQ 网关发起一次操作后，最多等待多少秒取得响应。",
            "qq",
            group="connection",
            order=266,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=10.0, gt=0, le=120)
    reconnect_seconds: Annotated[
        float,
        meta_field(
            "QQ 重连等待（秒）",
            "与 QQ 网关断开或连接失败后，等待多久再连接。",
            "qq",
            group="connection",
            order=267,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=5.0, gt=0, le=120)
    inbound_event_queue_limit: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT, ge=1
    )
    inbound_event_backpressure_timeout_seconds: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS, gt=0
    )
    chat_actions_enabled: Annotated[
        bool,
        meta_field(
            "QQ 原生聊天动作",
            "允许在获准会话发原生表情、贴表情、戳一戳或撤回自己的消息；平台未确认不算成功。",
            "qq",
            group="actions",
            order=269,
        ),
    ] = True
    poke_response_enabled: Annotated[
        bool,
        meta_field(
            "回应戳一戳",
            "收到平台通知有人戳了自己时，允许判断是否回应。",
            "qq",
            group="actions",
            order=270,
        ),
    ] = True
    poke_cooldown_seconds: Annotated[
        float,
        meta_field(
            "戳一戳冷却（秒）",
            "同一会话面对同一个人时，限制发戳与回应被戳的频率，避免反复打扰。",
            "qq",
            group="actions",
            order=271,
        ),
    ] = Field(default=60.0, gt=0, le=3600)
    follow_recall_enabled: Annotated[
        bool,
        meta_field(
            "原消息撤回时跟撤",
            "默认关闭。只有平台通知原消息已撤回，才尝试撤掉自己直接关联且已送达的回复。",
            "qq",
            group="actions",
            order=272,
        ),
    ] = False

    @model_validator(mode="after")
    def check_endpoint(self) -> "QQConfig":
        """启用时要求明确的账号与端点。凭据只由密钥接口读取"""
        if not self.enabled:
            return self
        try:
            url = urlsplit(self.endpoint)
            port = url.port
        except ValueError:
            raise ValueError("QQ 通道的 WebSocket 端点无效") from None
        if (
            not self.account_id
            or not url.hostname
            or url.scheme not in ("ws", "wss")
            or url.username is not None
            or port == 0
            or "?" in self.endpoint
            or "#" in self.endpoint
            or any(character.isspace() for character in self.endpoint)
        ):
            raise ValueError("QQ 通道需要账号和不含凭据、查询参数或片段的 WebSocket 端点")
        if url.scheme == "ws" and url.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("QQ 的 ws 端点仅限回环地址，远程端点使用 wss")
        return self


class FeedbackConfig(BaseModel):
    """反馈的配置（aureus.toml 的 [feedback]，设计见 docs/10-decisions.md 的 D67）。"""

    # 严格类型，理由同 SafetyConfig：窗口写成字符串或小数要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 反馈的总开关（D5）；关掉后不记预期和结果，行为不受影响。
    enabled: Annotated[
        bool, meta_field("反馈统计", "是否根据过去的结果统计反馈。", "feedback", order=191)
    ] = True
    # 自信取每个类别最近多少次有结果的行动（结果未知的不计入）。
    window_size: Annotated[
        int, meta_field("反馈统计窗口", "统计时最多参考最近多少次结果。", "feedback", order=192)
    ] = Field(default=50, ge=1)
    # 有结果的次数少于这么多时，自信与先验 0.5 按样本数加权混合，并标「样本不足」。
    min_samples: Annotated[
        int,
        meta_field("样本下限", "至少积累多少次结果，系统才认为样本足够。", "feedback", order=193),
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
    """判断器官的配置（aureus.toml 的 [judge]，设计见 docs/10-decisions.md 的 D68）。"""

    # 严格类型，理由同 SafetyConfig：开关写成数字、条数写成字符串要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 判断的总开关（D5）。默认开：2.3 激素已经读判断结果（D68 第 7 条）；
    # 没配 judge 器官时会跳过判断并只记一次日志，不报错。
    enabled: Annotated[
        bool, meta_field("事件判断", "是否让判断器官解读事件。", "judge", order=187)
    ] = True
    state_context_enabled: Annotated[
        bool,
        meta_field(
            "判断前读取自身状态",
            "判断时参考当前可用的身体、情绪和心情读数；关闭不影响判断器调用或回复调节。",
            "judge",
            order=190,
        ),
    ] = True
    # 固定使用 models.toml 里的 judge 器官（D107）；没配时跳过判断，不报错（D68 第 7 条）。
    organ: ClassVar[str] = "judge"
    # 判断最多等多久。判断只是回复前的参考，等太久不如直接回复；默认 120 秒，
    # 和服务商超时一致（D135，取代 D68 的 10 秒）。
    timeout_seconds: Annotated[
        float, meta_field("判断超时（秒）", "一次判断最多等多少秒。", "judge", order=188)
    ] = Field(default=120.0, gt=0)
    # 除了这次要回复的消息，再带之前几条对话；0 表示只看这一条。
    context_messages: Annotated[
        int, meta_field("判断参考消息数", "判断时额外参考最近多少条对话。", "judge", order=189)
    ] = Field(default=5, ge=0)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_organ(cls, value: object) -> object:
        """旧配置里的 organ 照常读取、忽略（D107）。"""
        return drop_legacy_keys(value, ("organ",))


class HormonesConfig(BaseModel):
    """激素的配置（aureus.toml 的 [hormones]，设计见 docs/10-decisions.md 的 D69）。

    下面的数值都是随手挑的初值，没有实测依据，跑起来之后按表现调整。
    """

    # 严格类型，理由同 SafetyConfig：阈值写成字符串、开关写成数字要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 激素的总开关（D5）；关掉后不触发、不进状态摘要、不影响行为。
    enabled: Annotated[
        bool, meta_field("激素调节", "是否启用整套激素反应。", "hormones", order=141)
    ] = True
    # 四种激素各自的开关（D5）；关掉的那种不触发、不进摘要、不影响行为。
    anger_enabled: Annotated[
        bool, meta_field("怒气反应", "是否允许事件引起怒气变化。", "hormones", order=142)
    ] = True
    joy_enabled: Annotated[
        bool, meta_field("愉悦反应", "是否允许事件引起愉悦变化。", "hormones", order=143)
    ] = True
    hurt_enabled: Annotated[
        bool, meta_field("低落反应", "是否允许事件引起低落变化。", "hormones", order=144)
    ] = True
    surprise_enabled: Annotated[
        bool, meta_field("惊讶反应", "是否允许事件引起惊讶变化。", "hormones", order=145)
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
    # 判断器官报的事：上涨量 = 基础量 × 强度 × 把握，单次不超过上限（D69 第 2 条）。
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
            order=173,
        ),
    ] = Field(default=5, ge=1, le=20)
    profile_alias_maintenance_in_reply_enabled: Annotated[
        bool,
        meta_field(
            "回复使用本地人物别名",
            "回复检索人物资料时，是否也用本地维护的别名匹配人物。",
            "people",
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
        float, meta_field("用户初始好感", "首次建立用户资料时采用的好感值。", "people", order=176)
    ] = Field(default=80.0, gt=0, lt=100)
    stranger_affinity: Annotated[
        float, meta_field("陌生人初始好感", "初次遇到陌生人时采用的好感值。", "people", order=177)
    ] = Field(default=30.0, gt=0, lt=100)
    # 判断器官报的事：基础变化量 = 基础量 × 强度 × 把握，再按好感的高低打折（D66 第 3 条）。
    praise_amount: Annotated[
        float, meta_field("夸奖增量", "受到夸奖后好感增加多少。", "people", order=178)
    ] = Field(default=3.0, ge=0)
    offense_amount: Annotated[
        float, meta_field("冒犯减量", "受到冒犯后好感减少多少。", "people", order=179)
    ] = Field(default=4.0, ge=0)
    rejection_amount: Annotated[
        float, meta_field("拒绝减量", "被拒绝后好感减少多少。", "people", order=180)
    ] = Field(default=2.0, ge=0)
    # 每个「一天」第一次有判断过的对话时，按互动量涨这么多（同样按好感打折）。
    interaction_amount: Annotated[
        float, meta_field("日常互动增量", "当天有过交流时好感增加多少。", "people", order=181)
    ] = Field(default=0.5, ge=0)
    # 每个人每天涨、跌各自的上限，刷屏刷不动（D71 第 2 条）。
    daily_rise_cap: Annotated[
        float, meta_field("每日增幅上限", "一天内好感最多可以增加多少。", "people", order=182)
    ] = Field(default=5.0, ge=0)
    daily_fall_cap: Annotated[
        float, meta_field("每日降幅上限", "一天内好感最多可以减少多少。", "people", order=183)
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


class EmpathyConfig(BaseModel):
    """同理心的配置（aureus.toml 的 [empathy]，设计见 docs/10-decisions.md 的 D72）。

    单次上限、刷屏递减、窗口和最低把握复用 [hormones] 的，不另设（D72 第 3 条）。
    下面的数值是随手挑的初值，没有实测依据。
    """

    # 严格类型，理由同 SafetyConfig：开关写成数字要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 共情的开关（D5）。关掉后判断器官照常调用，只是不产生共情触发（D72 第 1 条）。
    enabled: Annotated[
        bool, meta_field("同理心", "是否根据对方的感受产生共情反应。", "empathy", order=184)
    ] = True
    # 基础量：共情上涨量 = 基础量 × 强度 × 把握 × 好感系数。比直接被冒犯的基础量小。
    base_amount: Annotated[
        float, meta_field("共情基础量", "计算一次共情反应时采用的起始强度。", "empathy", order=185)
    ] = Field(default=0.3, gt=0, le=1)
    # 好感系数 = 下限 + (1 − 下限) × 好感 ÷ 100；下限大于 0，对讨厌的人共情变弱但不会反过来。
    affinity_floor: Annotated[
        float,
        meta_field("好感系数下限", "好感很低时，计算共情至少使用这个系数。", "empathy", order=186),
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
        float, meta_field("激素影响权重", "激素变化对心情有多大影响。", "mood", order=164)
    ] = Field(default=0.5, ge=0)
    # 反馈结果：成功加、失败减；失败分量更重。
    success_amount: Annotated[
        float, meta_field("成功增量", "一次成功让心情提高多少。", "mood", order=165)
    ] = Field(default=0.05, ge=0)
    failure_amount: Annotated[
        float, meta_field("失败减量", "一次失败让心情降低多少。", "mood", order=166)
    ] = Field(default=0.1, ge=0)
    # 每件事单次贡献的上限（绝对值）。
    max_single_change: Annotated[
        float, meta_field("单次变化上限", "一件事最多能让心情改变多少。", "mood", order=167)
    ] = Field(default=0.2, gt=0, le=1)
    # 此刻的压力往下拉多少：−权重 × 压力，不累积。
    stress_weight: Annotated[
        float, meta_field("压力影响权重", "压力对心情的下拉作用有多强。", "mood", order=168)
    ] = Field(default=0.3, ge=0, le=1)
    # 低于 cautious_below 进入谨慎，回到 recover_above 以上才恢复（D73 第 5 条）。
    cautious_below: Annotated[
        float, meta_field("谨慎门槛", "心情低于多少时进入谨慎状态。", "mood", order=169)
    ] = Field(default=-0.3, ge=-1, le=1)
    recover_above: Annotated[
        float, meta_field("恢复门槛", "心情回升到多少时退出谨慎状态。", "mood", order=170)
    ] = Field(default=-0.15, ge=-1, le=1)

    @model_validator(mode="after")
    def _check_caution_levels(self) -> Self:
        if not self.cautious_below < self.recover_above:
            raise ValueError("要满足 cautious_below < recover_above")
        return self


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
            "每人待办上限", "同一个人名下最多同时保留多少条未完成事项。", "agenda", order=195
        ),
    ] = Field(default=20, ge=1)
    # 到期时间最远能定在几天后；更远的只丢掉时间，条目照记。
    max_due_days: Annotated[
        int,
        meta_field("最远到期日（天）", "新事项的截止日期最远能定在多少天后。", "agenda", order=196),
    ] = Field(default=90, ge=1)
    # 到期后再过几天还没交代，就算过期（承诺失败）。
    expire_grace_days: Annotated[
        float, meta_field("逾期宽限期（天）", "到期后再等多少天才标为过期。", "agenda", order=197)
    ] = Field(default=3.0, ge=0)
    # 回复时上下文里最多列几条这个人名下未完成的条目。
    context_items: Annotated[
        int, meta_field("回复待办条数", "回复时最多带上多少条相关待办。", "agenda", order=198)
    ] = Field(default=5, ge=1)


class InterestsConfig(BaseModel):
    """兴趣的开关、容量和自行改动限额（D79）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool, meta_field("兴趣管理", "是否允许记录和调整兴趣。", "interests", order=205)
    ] = False
    max_active: Annotated[
        int, meta_field("活跃兴趣上限", "同时可以保留多少个活跃兴趣。", "interests", order=206)
    ] = Field(default=10, ge=1, le=50)
    max_changes_per_day: Annotated[
        int, meta_field("每日兴趣变更上限", "一天最多自行调整兴趣多少次。", "interests", order=207)
    ] = Field(default=3, ge=0)


class ExplorationConfig(BaseModel):
    """只读小探索的频率、网页限制和总结器官（D79）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool, meta_field("自主探索", "是否允许围绕兴趣主动查找资料。", "exploration", order=208)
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
        int, meta_field("每日探索上限", "一天最多发起多少次探索。", "exploration", order=211)
    ] = Field(default=3, ge=1)
    min_interval_hours: Annotated[
        float,
        meta_field("探索间隔下限（小时）", "两次探索至少相隔多少小时。", "exploration", order=212),
    ] = Field(default=4.0, gt=0)
    max_results: Annotated[
        int,
        meta_field("搜索结果上限", "一次探索最多查看多少条搜索结果。", "exploration", order=213),
    ] = Field(default=5, ge=1, le=10)
    fetch_timeout_seconds: Annotated[
        float,
        meta_field("网页读取超时（秒）", "读取一个网页最多等待多少秒。", "exploration", order=214),
    ] = Field(default=10.0, gt=0, le=60)
    max_page_bytes: Annotated[
        int,
        meta_field(
            "网页体积上限（字节）", "读取一个网页时最多接收多少字节。", "exploration", order=215
        ),
    ] = Field(default=1048576, ge=1024, le=10485760)
    max_page_chars: Annotated[
        int,
        meta_field("网页字数上限", "每个网页最多提取多少字符作为资料。", "exploration", order=216),
    ] = Field(default=6000, ge=200, le=20000)
    share_within_days: Annotated[
        float,
        meta_field(
            "发现分享期限（天）", "多少天以内的探索发现可以在对话中分享。", "exploration", order=217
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


class MemoryConfig(BaseModel):
    """增量记忆索引和按关键词召回的开关与上限（D80）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool, meta_field("记忆索引", "是否为记忆建立可搜索的索引。", "memory", order=218)
    ] = True
    recall_enabled: Annotated[
        bool, meta_field("回复记忆检索", "回复前是否查找相关旧记忆。", "memory", order=219)
    ] = True
    heuristic_recall_enabled: Annotated[
        bool,
        meta_field(
            "规划前自动召回",
            "按当前对话里的回忆提示词预取记忆，并为规划器补充当前批次发送者的简略画像。",
            "memory",
            order=220,
        ),
    ] = True
    graph_recall_enabled: Annotated[
        bool,
        meta_field(
            "关系图谱检索", "允许检索关系图中的人物和关联证据作为回复参考。", "memory", order=221
        ),
    ] = True
    recall_feedback_enabled: Annotated[
        bool,
        meta_field(
            "人工召回评价",
            "允许评价已投递回复使用的召回依据，不改变召回结果。",
            "memory",
            order=230,
        ),
    ] = True
    removal_operations_enabled: Annotated[
        bool,
        meta_field(
            "允许可逆移除记忆资料",
            "是否开放对记忆资料的移除与撤销操作；不是删除原始记录。",
            "memory",
            order=222,
        ),
    ] = True
    # 普通检索与融合后的最终条数；自然召回和查询工具各有自己的上限（D118）。
    max_results: Annotated[
        int, meta_field("记忆检索上限", "一次最多找回多少条相关记忆。", "memory", order=223)
    ] = Field(default=6, ge=1, le=20)
    # 每轮规划前按回忆提示词自然召回的条数（D118）。
    heuristic_max_results: Annotated[
        int,
        meta_field(
            "自然召回条数", "每轮规划前按回忆提示词自然召回的条数，范围 1–20。", "memory", order=224
        ),
    ] = Field(default=3, ge=1, le=20)
    heuristic_profile_max_results: Annotated[
        int,
        meta_field(
            "简略画像条数",
            "每轮规划前最多提供几位已认识发送者的画像，范围 0–5，0 关闭。",
            "memory",
            order=225,
        ),
    ] = Field(default=2, ge=0, le=5)
    heuristic_fact_max_results: Annotated[
        int,
        meta_field(
            "自然召回事实条数",
            "每轮规划前单独提供的事实条数，范围 0–20，0 关闭，不影响主动查询。",
            "memory",
            order=226,
        ),
    ] = Field(default=0, ge=0, le=20)
    heuristic_profile_chars: Annotated[
        int,
        meta_field(
            "简略画像字数", "每位发送者的简略画像字数上限，范围 40–300。", "memory", order=227
        ),
    ] = Field(default=120, ge=40, le=300)
    # 规划器的 query_memory 不传 limit 时的条数（D118）。
    query_default_limit: Annotated[
        int,
        meta_field(
            "查询工具默认条数",
            "规划器查询记忆时没有指定条数，就使用这个默认条数，范围 1–20。",
            "memory",
            order=228,
        ),
    ] = Field(default=8, ge=1, le=20)
    # 多轮规划器记忆召回合并后的完整条目字符预算（D172）。
    max_recall_chars: Annotated[
        int,
        meta_field(
            "多轮召回字符上限",
            "规划器合并多轮记忆查询时的总字符预算，范围 100–20000；只保留放得下的完整条目。",
            "memory",
            order=229,
        ),
    ] = Field(default=4000, ge=100, le=20000)
    index_batch: Annotated[
        int, meta_field("索引批量条数", "每次最多把多少条记录加入索引。", "memory", order=231)
    ] = Field(default=200, ge=1, le=5000)
    consolidation_enabled: Annotated[
        bool,
        meta_field("后台记忆整理", "允许在后台整理之前尚未处理的记忆记录。", "memory", order=232),
    ] = True
    consolidation_batch: Annotated[
        int,
        meta_field("记忆整理批量条数", "每批后台整理最多读取多少条候选记录。", "memory", order=233),
    ] = Field(default=64, ge=1, le=500)
    consolidation_half_life_days: Annotated[
        float,
        meta_field(
            "记忆权重半衰期（天）",
            "整理记忆时，按这个时长计算时间衰减：经过一个半衰期，记忆的时间权重减半。",
            "memory",
            order=234,
        ),
    ] = Field(default=30.0, gt=0, allow_inf_nan=False)
    consolidation_extract_enabled: Annotated[
        bool,
        meta_field(
            "整理时提取记忆要点",
            "开启后台记忆整理后，是否再用总结器官提取事实或关系。",
            "memory",
            order=235,
        ),
    ] = True
    knowledge_vector_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    knowledge_vector_backfill_batch: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=32, ge=1, le=200
    )
    rrf_k: Annotated[int, FILE_ONLY_FIELD] = Field(default=60, ge=1, le=200)
    rrf_sparse_weight: Annotated[float, FILE_ONLY_FIELD] = Field(default=0.40, ge=0, le=1)
    rrf_vector_weight: Annotated[float, FILE_ONLY_FIELD] = Field(default=0.45, ge=0, le=1)
    rrf_graph_weight: Annotated[float, FILE_ONLY_FIELD] = Field(default=0.15, ge=0, le=1)
    rerank_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    heuristic_impression_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    heuristic_impression_ttl_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=120, ge=10, le=600
    )
    heuristic_impression_min_new_messages: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=3, ge=1, le=20
    )
    reinforcement_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    reinforcement_max_half_life_days: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=180.0, ge=30.0, le=730.0
    )
    auto_correction_enabled: Annotated[bool, FILE_ONLY_FIELD] = True


class LanguageConfig(BaseModel):
    """习得语言的召回、增量学习与表达向量候选上限（D89、D119）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    recall_enabled: Annotated[
        bool,
        meta_field(
            "回复参考习得语言",
            "回复前检索可用的表达方式和黑话。配好本机嵌入模型后，自动使用表达向量；"
            "没有向量结果时使用普通候选。",
            "language",
            order=236,
        ),
    ] = True
    cleanup_enabled: Annotated[
        bool,
        meta_field(
            "定期整理学习条目",
            "合并重复表达与黑话，停用无释义且从未进入回复参考的学习条目；不删除，可恢复。",
            "language",
            order=67,
        ),
    ] = True
    curation_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    curation_mode: Annotated[Literal["report", "apply"], FILE_ONLY_FIELD] = "report"
    curation_expression_similarity: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=0.92, ge=0.7, le=0.99
    )
    curation_persona_mode: Annotated[Literal["conservative", "adapt"], FILE_ONLY_FIELD] = (
        "conservative"
    )
    curation_jargon_window_days: Annotated[int, FILE_ONLY_FIELD] = Field(default=14, ge=1, le=90)
    curation_jargon_recheck_days: Annotated[int, FILE_ONLY_FIELD] = Field(default=30, ge=7, le=365)
    curation_emoji_similarity: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=0.95, ge=0.8, le=0.99
    )
    cleanup_interval_hours: Annotated[
        int,
        meta_field(
            "学习整理间隔（小时）",
            "后台检查重复和无用学习条目的间隔；恢复的条目至少保护一天。",
            "language",
            order=68,
        ),
    ] = Field(default=24, ge=1, le=168)
    cleanup_batch_limit: Annotated[
        int,
        meta_field(
            "每批学习整理上限",
            "每次维护最多停用的条目总数，由表达和黑话共享，余下留到后续批次。",
            "language",
            order=69,
        ),
    ] = Field(default=200, ge=1, le=1000)
    # 器官绑定固定（D107）；向量索引随嵌入模型自动启用，不再有开关。
    organ: ClassVar[str] = "summarizer"
    expression_quality_enabled: Annotated[
        bool,
        meta_field(
            "独立质检表达",
            "默认开启。判断器官每批最多额外检查 10 个表达，按可选模型预算计费。"
            "不合适、检查失败或预算拒绝的条目不入库；质检通过的条目无需人工批准。",
            "language",
            order=237,
        ),
    ] = True
    # 质检固定走 judge：原默认为空时，开启质检会拒收全部新表达。
    expression_quality_organ: ClassVar[str] = "judge"
    # 表达向量召回最多取多少条候选，范围 1–50，默认 20（D119、D184）。
    expression_vector_candidates: Annotated[
        int,
        meta_field(
            "表达召回候选数",
            "表达向量召回时最多取多少条候选，范围 1–50，默认 20。",
            "language",
            order=238,
        ),
    ] = Field(default=20, ge=1, le=50)
    expression_rerank_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    expression_rerank_pool_size: Annotated[int, FILE_ONLY_FIELD] = Field(default=50, ge=10, le=100)
    expression_rerank_top_k: Annotated[int, FILE_ONLY_FIELD] = Field(default=15, ge=5, le=30)

    @model_validator(mode="after")
    def _check_rerank_limits(self) -> Self:
        if self.expression_rerank_top_k > self.expression_rerank_pool_size:
            raise ValueError("表达重排序返回条数不能超过粗召回条数。")
        return self

    # 表达选择固定走 fast_model（D119）；没有配置时退回向量前 5，不整池注入。
    expression_selector_organ: ClassVar[str] = "fast_model"

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_keys(cls, value: object) -> object:
        """旧配置里已删除或已固定的键照常读取、忽略（D107、D109、D120）。"""
        return drop_legacy_keys(
            value,
            (
                "organ",
                "expression_quality_organ",
                "expression_selector_organ",
                "use_vector_expression",
                "learning_enabled",
                "reference_chars",
            ),
        )


class DiaryConfig(BaseModel):
    """每日日记的器官、当地写作时刻和长度限制（D80）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool, meta_field("日记", "是否根据当天的经历写日记。", "diary", order=239)
    ] = True
    # 固定使用 summarizer 器官（D107）。
    organ: ClassVar[str] = "summarizer"
    write_after_hour: Annotated[
        int, meta_field("日记起写时间", "每天几点以后可以开始写日记。", "diary", order=240)
    ] = Field(default=22, ge=0, le=23)
    max_input_chars: Annotated[
        int, meta_field("经历字数上限", "写日记时最多参考多少字符的经历。", "diary", order=241)
    ] = Field(default=6000, ge=1000, le=50000)
    max_chars: Annotated[
        int, meta_field("日记字数上限", "单篇日记最多保留多少字符。", "diary", order=242)
    ] = Field(default=1500, ge=100, le=10000)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_organ(cls, value: object) -> object:
        """旧配置里的 organ 照常读取、忽略（D107）。"""
        return drop_legacy_keys(value, ("organ",))


class PersonaGrowthConfig(BaseModel):
    """人设成长的慢速调整规则；会改自己的行为默认关闭（D81）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field("人设成长", "是否允许根据经历调整可成长的人设层。", "persona_growth", order=243),
    ] = False
    # 固定使用 summarizer 器官（D107）。
    organ: ClassVar[str] = "summarizer"
    max_input_chars: Annotated[
        int,
        meta_field(
            "材料字数上限", "提出建议前最多参考多少字符的材料。", "persona_growth", order=244
        ),
    ] = Field(default=6000, ge=1000, le=50000)
    layer_cooldown_days: Annotated[
        int,
        meta_field(
            "同层调整间隔（天）", "同一层人设两次调整至少相隔多少天。", "persona_growth", order=245
        ),
    ] = Field(default=7, ge=1, le=365)
    min_similarity: Annotated[
        float,
        meta_field(
            "新旧相似度下限",
            "新内容和原内容至少要有多相似才允许采用。",
            "persona_growth",
            order=246,
        ),
    ] = Field(default=0.7, ge=0.3, le=0.99)
    max_chars_from_empty: Annotated[
        int,
        meta_field(
            "空层首写字数上限",
            "首次填写空白人设层时最多可以写多少字符。",
            "persona_growth",
            order=247,
        ),
    ] = Field(default=200, ge=20, le=1000)
    max_layer_chars: Annotated[
        int,
        meta_field("单层字数上限", "一层人设最多可以保留多少字符。", "persona_growth", order=248),
    ] = Field(default=1000, ge=100, le=5000)

    check_immutable_conflict: Annotated[bool, FILE_ONLY_FIELD] = True
    include_diary: Annotated[bool, FILE_ONLY_FIELD] = False
    include_whitelisted_friends: Annotated[bool, FILE_ONLY_FIELD] = False
    whitelisted_friend_person_ids: Annotated[tuple[int, ...], FILE_ONLY_FIELD] = ()
    whitelisted_friend_min_affinity: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=70.0, ge=50.0, le=99.0
    )

    @field_validator("whitelisted_friend_person_ids", mode="before")
    @classmethod
    def read_friend_ids(cls, value: object) -> object:
        """TOML 数组进入不可变配置后保持稳定顺序。"""
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_organ(cls, value: object) -> object:
        """旧配置里的 organ 照常读取、忽略（D107）。"""
        return drop_legacy_keys(value, ("organ",))


class RuntimeConfig(BaseModel):
    """运行配置（config/aureus.toml）。

    第一批只放步骤 0.2 用得到的字段；以后每个子系统要用什么再加，
    新字段必须有默认值（见 docs/11-dev-guide.md 第 2.5 节）。
    """

    # extra="forbid"：不认识的字段直接报错。写错字段名时宁可停下来，
    # 也不要悄悄忽略、让人以为设置生效了。
    model_config = ConfigDict(extra="forbid", frozen=True)

    config_version: Annotated[
        int,
        meta_field(
            "配置版本",
            "标记程序应按哪个版本的格式读取这份配置。",
            "",
            order=72,
            readonly_reason="配置格式由程序维护，网页仅显示当前版本。",
        ),
    ] = Field(default=CONFIG_FORMAT_VERSION, ge=1)
    log_level: Annotated[
        LogLevel,
        meta_field(
            "日志级别",
            "控制日志记录的详细程度。",
            "",
            choice_labels={"DEBUG": "调试", "INFO": "信息", "WARNING": "警告", "ERROR": "错误"},
            order=71,
        ),
    ] = "INFO"
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    style_guard: StyleGuardConfig = Field(default_factory=StyleGuardConfig)
    speech_rules: SpeechRulesConfig = Field(default_factory=SpeechRulesConfig)
    chinese_typo: TypoConfig = Field(default_factory=TypoConfig)
    heartbeat: HeartbeatConfig = Field(default_factory=HeartbeatConfig)
    attention_drift: AttentionDriftConfig = Field(default_factory=AttentionDriftConfig)
    indexing: IndexingConfig = Field(default_factory=IndexingConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    body: BodyConfig = Field(default_factory=BodyConfig)
    time: TimeConfig = Field(default_factory=TimeConfig)
    snapshots: SnapshotsConfig = Field(default_factory=SnapshotsConfig)
    background: BackgroundConfig = Field(default_factory=BackgroundConfig)
    web: WebConfig = Field(default_factory=WebConfig)
    qq: QQConfig = Field(default_factory=QQConfig)
    qzone: QzoneConfig = Field(default_factory=QzoneConfig)
    feedback: FeedbackConfig = Field(default_factory=FeedbackConfig)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    hormones: HormonesConfig = Field(default_factory=HormonesConfig)
    cortisol: CortisolConfig = Field(default_factory=CortisolConfig)
    people: PeopleConfig = Field(default_factory=PeopleConfig)
    empathy: EmpathyConfig = Field(default_factory=EmpathyConfig)
    mood: MoodConfig = Field(default_factory=MoodConfig)
    agenda: AgendaConfig = Field(default_factory=AgendaConfig)
    initiative: InitiativeConfig = Field(default_factory=InitiativeConfig)
    interests: InterestsConfig = Field(default_factory=InterestsConfig)
    exploration: ExplorationConfig = Field(default_factory=ExplorationConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    language: LanguageConfig = Field(default_factory=LanguageConfig)
    diary: DiaryConfig = Field(default_factory=DiaryConfig)
    persona_growth: PersonaGrowthConfig = Field(default_factory=PersonaGrowthConfig)

    @model_validator(mode="after")
    def _check_exploration(self) -> Self:
        if self.exploration.enabled and not self.interests.enabled:
            raise ValueError("exploration 开启时 interests 也必须开启")
        return self

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        # 允许写小写（debug），统一转成大写再检查。
        return value.upper() if isinstance(value, str) else value


@dataclass(frozen=True)
class Settings:
    """一次启动用到的全部配置：路径和运行配置。"""

    paths: AureusPaths
    runtime: RuntimeConfig


_REASON_BY_ERROR_TYPE = {
    "missing": "缺少必填字段",
    "extra_forbidden": "不认识这个字段（是不是拼错了？）",
}


def _describe_errors(source: str, error: ValidationError) -> str:
    """把校验错误改写成中文：只保留字段名和原因，不带填进去的值。"""
    lines = [f"{source} 有问题："]
    for item in error.errors(include_url=False, include_context=False, include_input=False):
        field_name = ".".join(str(part) for part in item["loc"]) or "（整个文件）"
        reason = _REASON_BY_ERROR_TYPE.get(item["type"], f"格式不对（{item['msg']}）")
        lines.append(f"  - 字段 {field_name}：{reason}")
    return "\n".join(lines)


def validate_runtime_config(raw: Mapping[str, Any], source: str) -> RuntimeConfig:
    """校验运行配置，来源说明由调用方提供；失败抛 ConfigError，不回显填入的值。"""
    try:
        config = RuntimeConfig.model_validate(raw)
    except ValidationError as error:
        raise ConfigError(_describe_errors(source, error)) from None
    if config.config_version > CONFIG_FORMAT_VERSION:
        raise ConfigError(
            f"{source} 的 config_version 是 {config.config_version}，"
            f"比当前软件认识的版本 {CONFIG_FORMAT_VERSION} 更新。请先升级软件。"
        )
    return config


def load_runtime_config(paths: AureusPaths) -> RuntimeConfig:
    """读取运行配置 config/aureus.toml。

    Args:
        paths: 数据根目录的路径集合。

    Returns:
        校验过的配置。文件不存在时，返回全部默认值。

    Raises:
        ConfigError: 文件读不了、不是合法的 TOML、字段不对，或者来自更新的软件版本。
    """
    path = paths.runtime_config_file
    if not path.exists():
        return RuntimeConfig()
    try:
        with path.open("rb") as file:
            raw = tomllib.load(file)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"配置文件 {path} 不是合法的 TOML：{error}") from None
    except OSError as error:
        raise ConfigError(f"读不了配置文件 {path}：{error}") from None
    return validate_runtime_config(raw, f"配置文件 {path}")


def load_settings(paths: AureusPaths) -> Settings:
    """读取全部配置。

    Args:
        paths: 数据根目录的路径集合。

    Returns:
        路径和运行配置。

    Raises:
        ConfigError: 运行配置有问题。
    """
    return Settings(paths=paths, runtime=load_runtime_config(paths))
