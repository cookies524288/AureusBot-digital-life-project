"""公共地基 common：配置读取。

运行配置在数据根目录下的 config/aureus.toml，不含密钥；文件不存在就全部用默认值。
密钥不归这里管：它们在加密的密钥库里，由 organs/api_keys.py 读取（D36，D52 第 3 条）。

配置缺字段、多字段或格式不对时，报错是中文，指出是哪个文件的哪个字段，
但不回显填进去的值：万一填错的是密钥，也不会被打印出来。
软件升级时新增的字段必须有默认值，旧配置文件照样能读（见 docs/14-user-data.md 第 3 节）。
"""

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from aureus.common.config_body import (
    BodyConfig,
    CortisolConfig,
    EmpathyConfig,
    HormonesConfig,
    MoodConfig,
)
from aureus.common.config_heartbeat import HeartbeatConfig
from aureus.common.config_memory import (
    DiaryConfig,
    IndexingConfig,
    LanguageConfig,
    MemoryConfig,
    PersonaGrowthConfig,
)
from aureus.common.config_meta import meta_field
from aureus.common.config_operation import (
    BackgroundConfig,
    SafetyConfig,
    SnapshotsConfig,
    TimeConfig,
)
from aureus.common.config_platform import QQConfig, QzoneConfig, WebConfig
from aureus.common.config_social import (
    AgendaConfig,
    ExplorationConfig,
    FeedbackConfig,
    InitiativeConfig,
    InterestsConfig,
    JudgeConfig,
    PeopleConfig,
)
from aureus.common.config_speech import (
    AttentionAnchorPolicy,
    AttentionDriftConfig,
    AttentionDriftLevel,
    AttentionReactionStyle,
    SpeechRule,
    SpeechRuleGroup,
    SpeechRulesConfig,
    StyleGuardConfig,
    StyleRule,
    TypoConfig,
)
from aureus.common.config_types import (
    CONFIG_FORMAT_VERSION,
    DEFAULT_EMOJI_REGISTRATION_LIMIT,
    DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS,
    DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT,
    DEFAULT_THOUGHT_DEADLINE_SECONDS,
    DEFAULT_WEB_INBOUND_QUEUE_LIMIT,
    DEFAULT_WEB_PORT,
    ConfigError,
    LogLevel,
    QQEmojiID,
    drop_legacy_keys,
)
from aureus.common.config_vision import VisionConfig
from aureus.common.paths import AureusPaths

__all__ = [
    "CONFIG_FORMAT_VERSION",
    "DEFAULT_EMOJI_REGISTRATION_LIMIT",
    "DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS",
    "DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT",
    "DEFAULT_THOUGHT_DEADLINE_SECONDS",
    "DEFAULT_WEB_INBOUND_QUEUE_LIMIT",
    "DEFAULT_WEB_PORT",
    "AgendaConfig",
    "AttentionAnchorPolicy",
    "AttentionDriftConfig",
    "AttentionDriftLevel",
    "AttentionReactionStyle",
    "BackgroundConfig",
    "BodyConfig",
    "ConfigError",
    "CortisolConfig",
    "DiaryConfig",
    "EmpathyConfig",
    "ExplorationConfig",
    "FeedbackConfig",
    "HeartbeatConfig",
    "HormonesConfig",
    "IndexingConfig",
    "InitiativeConfig",
    "InterestsConfig",
    "JudgeConfig",
    "LanguageConfig",
    "LogLevel",
    "MemoryConfig",
    "MoodConfig",
    "PeopleConfig",
    "PersonaGrowthConfig",
    "QQConfig",
    "QQEmojiID",
    "QzoneConfig",
    "RuntimeConfig",
    "SafetyConfig",
    "Settings",
    "SnapshotsConfig",
    "SpeechRule",
    "SpeechRuleGroup",
    "SpeechRulesConfig",
    "StyleGuardConfig",
    "StyleRule",
    "TimeConfig",
    "TypoConfig",
    "VisionConfig",
    "WebConfig",
    "drop_legacy_keys",
    "load_runtime_config",
    "load_settings",
    "validate_runtime_config",
]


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
    # Legacy files shared two gates. Only explicit independent values override them.
    style = raw.get("style_guard")
    legacy_errors = isinstance(style, Mapping) and "intercept_model_errors" not in style
    if isinstance(style, Mapping) and "block_upstream_policy_errors" in style:
        migrated = dict(style)
        old = migrated.pop("block_upstream_policy_errors")
        migrated.setdefault("intercept_model_errors", old)
        raw = {**raw, "style_guard": migrated}
    typo = raw.get("chinese_typo")
    if isinstance(typo, Mapping) and "recall_delay_seconds" in typo:
        migrated = dict(typo)
        old = migrated.pop("recall_delay_seconds")
        if "correction_delay_seconds" not in migrated and old is not None:
            if isinstance(old, bool):
                migrated["correction_delay_seconds"] = old
            elif isinstance(old, int):
                migrated["correction_delay_seconds"] = str(old)
            elif isinstance(old, float):
                migrated["correction_delay_seconds"] = (
                    f"{old:.6f}".rstrip("0").rstrip(".") if math.isfinite(old) else str(old)
                )
            else:
                migrated["correction_delay_seconds"] = old
        raw = {**raw, "chinese_typo": migrated}
    heartbeat_raw = raw.get("heartbeat")
    if isinstance(heartbeat_raw, Mapping):
        legacy_thought_keys = {
            "open_loops_enabled": "thoughts_enabled",
            "open_loops_max_active": "thoughts_max_active",
            "open_loops_decay_hours": "thoughts_decay_hours",
        }
        retired_todo_keys = ("thought_todo_retention_days", "thought_todo_max_pending")
        if any(key in heartbeat_raw for key in (*legacy_thought_keys, *retired_todo_keys)):
            migrated_hb = dict(heartbeat_raw)
            for old_key, new_key in legacy_thought_keys.items():
                if old_key in migrated_hb:
                    migrated_hb.setdefault(new_key, migrated_hb.pop(old_key))
            for retired_key in retired_todo_keys:
                migrated_hb.pop(retired_key, None)
            raw = {**raw, "heartbeat": migrated_hb}
    try:
        config = RuntimeConfig.model_validate(raw)
    except ValidationError as error:
        raise ConfigError(_describe_errors(source, error)) from None
    if legacy_errors and not config.style_guard.enabled:
        config = config.model_copy(
            update={
                "style_guard": config.style_guard.model_copy(
                    update={"intercept_model_errors": False}
                )
            }
        )
    heartbeat = raw.get("heartbeat")
    if (
        isinstance(heartbeat, Mapping)
        and "qq_repeat_text_enabled" not in heartbeat
        and not config.heartbeat.qq_emoji_selection_enabled
    ):
        config = config.model_copy(
            update={
                "heartbeat": config.heartbeat.model_copy(update={"qq_repeat_text_enabled": False})
            }
        )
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
