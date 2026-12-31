"""发言规则、出站文字处理与注意力漂移设置。"""

import math
import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aureus.common.config_meta import meta_field

_CORRECTION_DELAY_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)(?:\s*-\s*(\d+(?:\.\d+)?))?\s*$")
_MAX_CORRECTION_DELAY_SECONDS = 30.0


def parse_correction_delay_range(value: str) -> tuple[float, float]:
    """Parse a single delay or inclusive ``low-high`` range within 0–30 seconds."""
    if not isinstance(value, str):
        raise ValueError("纠错延迟格式无效，请填写 0–30 秒内的数字或范围（如 1.5-3）")
    match = _CORRECTION_DELAY_RE.fullmatch(value)
    if match is None:
        raise ValueError("纠错延迟格式无效，请填写 0–30 秒内的数字或范围（如 1.5-3）")
    low = float(match.group(1))
    high = float(match.group(2)) if match.group(2) is not None else low
    if (
        not (math.isfinite(low) and math.isfinite(high))
        or low < 0.0
        or high > _MAX_CORRECTION_DELAY_SECONDS
    ):
        raise ValueError("纠错延迟须在 0–30 秒之间")
    if low > high:
        raise ValueError("纠错延迟下限不能大于上限")
    return low, high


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
        except OverflowError as error:
            raise ValueError("语气规则正则中的重复次数过大。") from error
        except IndexError as error:
            raise ValueError("语气规则替换值引用了不存在的命名组。") from error
        return self


class StyleGuardConfig(BaseModel):
    """回复出站前的本地语气守卫配置。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: Annotated[
        bool,
        meta_field(
            "整理发送前的语气",
            "控制替换规则、闲聊格式和客服尾句清理，不影响模型报错拦截。",
            "style_guard",
            effect="live",
            order=38,
        ),
    ] = True
    strip_markdown_in_casual_chat: Annotated[
        bool,
        meta_field(
            "简化闲聊格式",
            "移除闲聊中的标题、粗体和列表符号。",
            "style_guard",
            effect="live",
            order=39,
        ),
    ] = True
    clean_ai_tropes: Annotated[
        bool,
        meta_field(
            "移除客服尾句", "清理日常闲聊中多余的客服话术。", "style_guard", effect="live", order=40
        ),
    ] = True
    intercept_model_errors: Annotated[
        bool,
        meta_field(
            "拦截模型风控报错",
            "独立检查聊天、主动回复和 QQ 空间正文，命中的上游报错按调用失败处理，发送前再次检查。",
            "style_guard",
            effect="live",
            order=41,
        ),
    ] = True
    max_replace_per_rule: Annotated[
        int,
        meta_field(
            "单条规则的替换次数",
            "限制一条回复内每条规则可以替换多少处。",
            "style_guard",
            effect="live",
            order=42,
        ),
    ] = Field(default=3, ge=1, le=20)
    rules: Annotated[
        tuple[StyleRule, ...],
        meta_field(
            "语气替换规则",
            "按顺序使用启用的正则规则替换正文，保留代码和网址。",
            "style_guard",
            effect="live",
            order=43,
        ),
    ] = ()
    policy_error_patterns: Annotated[
        tuple[str, ...],
        meta_field(
            "风控报错识别规则",
            "每条匹配式独立判断。清空后不会匹配任何报错。",
            "style_guard",
            effect="live",
            order=44,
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
            except OverflowError as error:
                raise ValueError("上游错误识别正则中的重复次数过大。") from error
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
            "启用的要求会交给回复器。闲聊组还允许清理格式与客服尾句。改名或删除前请先检查下方绑定。",
            "speech_rules",
            effect="live",
            order=15,
        ),
    ] = ()
    active: Annotated[
        str,
        meta_field(
            "全局规则组", "填写默认组名，空白表示未选择。", "speech_rules", effect="live", order=16
        ),
    ] = ""
    bindings: Annotated[
        dict[str, str],
        meta_field(
            "会话绑定",
            "指定会话优先使用绑定，未绑定时使用全局组。QQ 空间可以单独绑定。",
            "speech_rules",
            effect="live",
            order=17,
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
            "让 QQ 普通文字回复偶尔写错字。可能补发、引用、撤回重发或保留错字；"
            "可用方式权重全为零时保留错字。",
            "chinese_typo",
            order=22,
        ),
    ] = False
    error_rate: Annotated[
        float,
        meta_field(
            "单字替换概率",
            "未触发或未命中整词替换时，每个汉字尝试替换为同音易混字的概率（实际替换还受字频权重筛选）。"
            "仅在触发单字替换后，才会按「错声调概率」额外混入其他声调候选。",
            "chinese_typo",
            effect="live",
            order=23,
        ),
    ] = Field(default=0.01, ge=0.0, le=0.5)
    min_freq: Annotated[
        int,
        meta_field(
            "最低字频",
            "按结巴词典聚合归一化到 0–1000 的汉字使用频率筛选替换候选，数值越大候选越常见。",
            "chinese_typo",
            order=24,
        ),
    ] = Field(default=9, ge=0, le=1000)
    tone_error_rate: Annotated[
        float,
        meta_field(
            "错声调概率", "替换时选取错声调候选的概率。", "chinese_typo", effect="live", order=25
        ),
    ] = Field(default=0.1, ge=0.0, le=1.0)
    word_replace_rate: Annotated[
        float,
        meta_field(
            "整词替换概率", "将整词替换为易混词的概率。", "chinese_typo", effect="live", order=26
        ),
    ] = Field(default=0.006, ge=0.0, le=0.5)
    correction_max_cjk: Annotated[
        int,
        meta_field(
            "纠错汉字上限",
            "限制后续纠错片段的汉字数；原句总字数由「纠错原句字数上限」单独限制。",
            "chinese_typo",
            effect="live",
            order=27,
        ),
    ] = Field(default=20, ge=1, le=200)
    correction_max_text_chars: Annotated[
        int,
        meta_field(
            "纠错原句字数上限",
            "单条回复超过该字数时，仍可能产生错字，但不再补发、引用或撤回纠错；设为 0 表示不限制。",
            "chinese_typo",
            effect="live",
            order=27,
        ),
    ] = Field(default=25, ge=0, le=500)
    blacklist: Annotated[
        tuple[str, ...],
        meta_field(
            "受保护的汉字",
            "输入多个字会逐字保护。例如输入“北京”，其他词里的“北”和“京”也会受保护。",
            "chinese_typo",
            order=28,
        ),
    ] = ()
    weight_direct: Annotated[
        float,
        meta_field(
            "直接纠错权重",
            "决定是否采用直接补发纠错的相对概率。",
            "chinese_typo",
            effect="live",
            order=29,
        ),
    ] = Field(default=0.35, ge=0.0)
    weight_quote: Annotated[
        float,
        meta_field(
            "引用纠错权重",
            "决定是否采用引用原消息纠错的相对概率。",
            "chinese_typo",
            effect="live",
            order=30,
        ),
    ] = Field(default=0.25, ge=0.0)
    weight_recall: Annotated[
        float,
        meta_field(
            "撤回重发权重",
            "决定是否采用撤回并重发的相对概率。",
            "chinese_typo",
            effect="live",
            order=31,
        ),
    ] = Field(default=0.20, ge=0.0)
    weight_none: Annotated[
        float,
        meta_field(
            "保留错字权重", "决定是否保留错字的相对概率。", "chinese_typo", effect="live", order=32
        ),
    ] = Field(default=0.20, ge=0.0)
    last_correction_enabled: Annotated[
        bool,
        meta_field(
            "允许推迟至末段纠错",
            "分段发送时允许把纠错延后到最后一段。",
            "chinese_typo",
            effect="live",
            order=33,
        ),
    ] = True
    last_correction_probability: Annotated[
        float,
        meta_field(
            "推迟纠错概率",
            "允许延迟纠错时，决定将纠错延至最后一段的概率。",
            "chinese_typo",
            effect="live",
            order=34,
        ),
    ] = Field(default=0.5, ge=0.0, le=1.0)
    correction_delay_seconds: Annotated[
        str,
        meta_field(
            "纠错延迟",
            "所有错别字纠错方式（直接补发、引用、撤回）共用的等待秒数。"
            "支持填写范围（如 1.5-3，表示区间内随机等待）或固定秒数（如 2），范围 0–30 秒。",
            "chinese_typo",
            effect="live",
            order=35,
        ),
    ] = Field(default="1.5-3")
    recall_resend_delay_multiplier: Annotated[
        float,
        meta_field(
            "撤回重发延迟倍率",
            "撤回成功后再等待“纠错延迟 × 倍率”后重发，默认 1.5 倍；设为 0 则撤回后立即重发。",
            "chinese_typo",
            effect="live",
            order=35,
        ),
    ] = Field(default=1.5, ge=0.0, le=10.0)
    disable_recall_in_private: Annotated[
        bool,
        meta_field(
            "私聊禁用撤回纠错",
            "开启后私聊不会撤回重发。关闭后也需通道支持撤回，其他纠错方式仍可用。",
            "chinese_typo",
            effect="live",
            order=36,
        ),
    ] = True

    @field_validator("correction_delay_seconds")
    @classmethod
    def validate_correction_delay_seconds(cls, value: str) -> str:
        """Validate and normalize spacing around the range separator."""
        parse_correction_delay_range(value)
        return "-".join(part.strip() for part in value.strip().split("-"))

    @property
    def correction_delay_range(self) -> tuple[float, float]:
        """Return the validated ``(low, high)`` delay interval in seconds."""
        return parse_correction_delay_range(self.correction_delay_seconds)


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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
            order=49,
        ),
    ] = "lively"
