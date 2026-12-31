"""心跳回复、表情和对话工具配置。"""

from collections.abc import Mapping
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator
from pydantic.fields import FieldInfo

from aureus.common.config_heartbeat_planning import HeartbeatPlanningConfig
from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.config_types import (
    DEFAULT_EMOJI_REGISTRATION_LIMIT,
    QQEmojiID,
    drop_legacy_keys,
)

MAX_REFLECTION_CALLS = 24
DEFAULT_WORKING_MEMORY_CAPACITY = 50


def _live_emoji(title: str, hint: str, *, order: int) -> FieldInfo:
    return meta_field(title, hint, "emoji", group="emoji", effect="live", order=order)


class HeartbeatConfig(HeartbeatPlanningConfig):
    """心跳的配置（aureus.toml 的 [heartbeat]，设计见 docs/10-decisions.md 的 D41）。"""

    qq_emoji_collection_enabled: Annotated[
        bool,
        meta_field(
            "表情收集",
            "收集收到的 QQ 表情并识别内容。识别后需手动登记，Aureus 才能发送。",
            "emoji",
            group="emoji",
            order=276,
        ),
    ] = False
    qq_emoji_selection_enabled: Annotated[
        bool,
        meta_field(
            "回复表情选择",
            "允许从已登记的表情中选图，关闭后停用补图、斗图、图片复读和计划复读原生表情。收集和随机贴表情独立。",
            "emoji",
            group="emoji",
            order=277,
        ),
    ] = True
    qq_emoji_followup_enabled: Annotated[
        bool,
        _live_emoji(
            "正文后补发表情",
            "正文全部送达后，可补发计划中尚未选好的表情。本轮未安排表情时，"
            "可按所回复的消息和正文自动匹配，没选到合适的就不发。",
            order=278,
        ),
    ] = True
    qq_emoji_followup_seconds: Annotated[
        float,
        _live_emoji(
            "表情补发时限（秒）",
            "补发表情最多等多久。超过时限就不再补发。",
            order=279,
        ),
    ] = Field(default=15.0, gt=0, le=120)
    qq_emoji_followup_threshold: Annotated[
        float,
        _live_emoji(
            "补图匹配阈值",
            "自动补图时，每张候选都要达到此分数，内容相关度还须至少为 0.35。"
            "缺少可用向量或没有合适的图就不补发。调高可减少补图，不影响主动选图。",
            order=261,
        ),
    ] = Field(default=0.42, ge=0, le=1)
    qq_emoji_followup_quiet_seconds: Annotated[
        float,
        _live_emoji(
            "补图前静默（秒）",
            "正文全部送达之后，至少安静这么久才尝试选图；同会话新来信会取消。",
            order=281,
        ),
    ] = Field(default=4.0, ge=0, le=120)
    qq_emoji_followup_round_window_seconds: Annotated[
        float,
        _live_emoji(
            "随机补图轮次时限（秒）",
            "从本轮开始投递计时，与表情补发时限相比取更早的期限。",
            order=282,
        ),
    ] = Field(default=90.0, gt=0, le=120)
    qq_emoji_followup_cooldown_seconds: Annotated[
        float,
        _live_emoji(
            "正文补图冷却（秒）",
            "从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 60，0 "
            "不限制补图间隔。",
            order=283,
        ),
    ] = Field(default=60.0, ge=0, le=86400)
    qq_emoji_duel_cooldown_seconds: Annotated[
        float,
        _live_emoji(
            "自动斗图冷却（秒）",
            "从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 180，0 "
            "不限制斗图间隔。",
            order=290,
        ),
    ] = Field(default=180.0, ge=0, le=86400)
    qq_emoji_had_emoji_window_seconds: Annotated[
        float,
        _live_emoji(
            "近期已发表情窗口（秒）",
            "本轮开始前这么久内发过图片表情或贴过表情，就不再随机补图。",
            order=284,
        ),
    ] = Field(default=15.0, ge=0, le=120)
    qq_repeat_text_enabled: Annotated[
        bool,
        _live_emoji(
            "跟读群友的纯文字",
            "需开启计划斗图与复读。不同群友连续说相同短句时可跟一句，无需图片选取。"
            "QQ 原生 +1 独立控制。",
            order=285,
        ),
    ] = True
    qq_emoji_play_enabled: Annotated[
        bool,
        _live_emoji(
            "计划斗图与复读",
            "同群两分钟内只跟一次，失败不计。图片和斗图需开启回复表情选择，"
            "原生表情还需 QQ 原生聊天动作。",
            order=285,
        ),
    ] = True
    qq_emoji_duel_enabled: Annotated[
        bool,
        _live_emoji(
            "随机斗图",
            "需开启回复表情选择。不同群友连续发图时，偶尔接一张相近的已登记表情。",
            order=286,
        ),
    ] = True
    qq_emoji_duel_threshold: Annotated[
        int,
        _live_emoji(
            "随机斗图人数",
            "连续发图至少来自这么多不同群友，才会尝试斗图。",
            order=287,
        ),
    ] = Field(default=2, ge=2, le=20)
    qq_emoji_duel_probability: Annotated[
        float,
        _live_emoji(
            "随机斗图概率",
            "0–1；0 关闭随机斗图，不影响明确安排的群聊动作。",
            order=288,
        ),
    ] = Field(default=0.4, ge=0, le=1)
    qq_emoji_duel_window_seconds: Annotated[
        float,
        _live_emoji(
            "群友连续发图窗口（秒）",
            "只看这段时间内的连续图片。",
            order=289,
        ),
    ] = Field(default=120.0, gt=0, le=3600)
    qq_reaction_enabled: Annotated[
        bool,
        meta_field(
            "随机贴原生表情",
            "需要 QQ 原生聊天动作和非空表情名单。只对获准群聊的其他群友原消息贴表情，不发文字。",
            "qq",
            group="actions",
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
            order=294,
        ),
    ] = Field(default=180.0, ge=0, le=86400)
    qq_reaction_min_text_length: Annotated[
        int,
        meta_field(
            "贴表情的最短文本",
            "不对比此长度更短的文本贴表情。",
            "qq",
            group="actions",
            effect="live",
            order=295,
        ),
    ] = Field(default=2, ge=1, le=500)
    qq_reaction_allowed_ids: Annotated[
        list[QQEmojiID],
        meta_field(
            "随机贴表情白名单",
            "填写 QQ 原生表情数字 ID，用逗号或空格分隔；留空不随机贴。",
            "qq",
            group="actions",
            effect="live",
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
            "表情定期复查",
            "定期检查表情可用性。每 3 小时在空闲时补全缺少的情绪标签、内容标签和画面描述，"
            "每批最多 30 张，间隔至少 1 分钟。识别会消耗视觉模型额度，不会自动登记。",
            "emoji",
            group="emoji",
            order=297,
        ),
    ] = True
    qq_emoji_registration_limit: Annotated[
        int,
        meta_field(
            "表情登记上限",
            "限制新增活跃登记；不自动撤销旧登记。",
            "emoji",
            group="emoji",
            order=298,
        ),
    ] = Field(default=DEFAULT_EMOJI_REGISTRATION_LIMIT, ge=1)
    qq_emoji_review_auto_register: Annotated[
        bool,
        meta_field(
            "审核后自动登记",
            "审核通过且有原件、描述和容量时自动登记；容量满会明确显示待登记。",
            "emoji",
            group="emoji",
            order=299,
        ),
    ] = Field(default=True, strict=True)
    qq_emoji_candidate_limit: Annotated[
        int,
        _live_emoji(
            "表情候选上限",
            "向量排序整个候选集之后再取此上限，范围 1–200。",
            order=300,
        ),
    ] = Field(default=50, ge=1, le=200)
    qq_emoji_image_similarity_enabled: Annotated[
        bool,
        _live_emoji(
            "表情图片相似选择",
            "仅用图片向量进行斗图或相似图选择，不用文字匹配图片向量。",
            order=301,
        ),
    ] = Field(default=True, strict=True)
    qq_emoji_inbound_match_enabled: Annotated[
        bool,
        meta_field(
            "入站表情库匹配",
            "收到相同表情时可复用已识别的说明，相似匹配只用已登记表情。开启自动索引且只有一个"
            "可用图片向量空间时，即使关闭回复选图也会在后台补建相似匹配索引。关闭后按原流程识别。",
            "emoji",
            group="emoji",
            order=302,
        ),
    ] = Field(default=True, strict=True)
    qq_emoji_inbound_match_threshold: Annotated[
        float,
        _live_emoji(
            "入站表情匹配阈值",
            "最高余弦相似度至少达到此值才命中，范围 0.50–0.99；越高越保守。",
            order=303,
        ),
    ] = Field(default=0.90, ge=0.50, le=0.99, allow_inf_nan=False)
    qq_emoji_inbound_match_margin: Annotated[
        float,
        _live_emoji(
            "入站表情匹配领先差距",
            "第一名要比第二名至少高出此差值才命中，范围 0–0.20，避免相似候选难以区分。",
            order=304,
        ),
    ] = Field(default=0.03, ge=0.0, le=0.20, allow_inf_nan=False)
    qq_emoji_cooldown_seconds: Annotated[
        float,
        _live_emoji(
            "同图重复降权时间（秒）",
            "表情发送成功后，跨会话降低向量选图再次选中同一张图的概率，随时间恢复。"
            "只有一张合适时仍可选中。范围 0–86400 秒，0 仅关闭按时间降权，"
            "仍会尽量避开近期用图。补发和斗图间隔单独设置。",
            order=305,
        ),
    ] = Field(default=180.0, ge=0, le=86400, allow_inf_nan=False)
    qq_emoji_replacement_suggestion_enabled: Annotated[
        bool,
        meta_field(
            "表情替换建议",
            "默认关闭。只在手动请求时通过表情器官建议一个旧登记，可能收费，不自动改动目录。",
            "emoji",
            group="emoji",
            order=306,
        ),
    ] = False
    qq_emoji_visual_enabled: Annotated[
        bool,
        _live_emoji(
            "表情视觉选择",
            "主动选图时优先匹配向量。未选中时，开启后让视觉模型查看候选图片，"
            "关闭时按文字选择。自动补图只用向量匹配。",
            order=307,
        ),
    ] = True
    # Retained for existing TOML files. Vector selection has no timed refresh.
    qq_emoji_semantic_refresh_seconds: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=300.0, gt=0, allow_inf_nan=False
    )
    qq_emoji_semantic_threshold: Annotated[
        float,
        _live_emoji(
            "表情语义相似度下限",
            "表情与当前语境的相似度至少达到多少才允许按语义选中。",
            order=309,
        ),
    ] = Field(default=0.3, ge=0, le=1, allow_inf_nan=False)
    # 节省档、低电量（含透支保护）时带上最近多少条对话；都不会超过 recent_message_limit。
    saving_message_limit: Annotated[
        int,
        meta_field(
            "节省档对话条数",
            "节省精力时可以参考最近多少条对话。",
            "heartbeat",
            effect="live",
            order=99,
        ),
    ] = Field(default=10, ge=1)
    low_message_limit: Annotated[
        int,
        meta_field(
            "低电量对话条数",
            "低电量时可以参考最近多少条对话。",
            "heartbeat",
            effect="live",
            order=100,
        ),
    ] = Field(default=5, ge=1)
    # 说话方式（路线图 1.7，D60）：把一段回复拆成几条短消息发出。关掉后整段一条发出。
    split_reply_enabled: Annotated[
        bool,
        meta_field(
            "分条回复", "允许把一次回复拆成多条消息发出。", "heartbeat", effect="live", order=101
        ),
    ] = True
    short_reply_skip_split_max_chars: Annotated[
        int,
        meta_field(
            "不分段的最长短回复",
            "清理格式标记后不超过此字数时整条发送。填 0 关闭。",
            "heartbeat",
            effect="live",
            order=103,
        ),
    ] = Field(default=0, ge=0, le=500)
    chat_reminders_enabled: Annotated[
        bool,
        meta_field(
            "聊天提醒",
            "用户可创建、查看和取消自己的提醒。到期时，AI伙伴根据会话情况决定是否发消息。",
            "heartbeat",
            effect="live",
            order=310,
        ),
    ] = True
    chat_nudges_enabled: Annotated[
        bool,
        meta_field(
            "维护员的限时叮嘱",
            "验证过的维护员可在私聊里给获准会话留叮嘱。该会话实际发言成功后，这条叮嘱就用掉。",
            "heartbeat",
            effect="live",
            order=311,
        ),
    ] = True
    chat_rechecks_enabled: Annotated[
        bool,
        meta_field(
            "稍后回看与续话",
            "允许等一会儿再看本会话，也可以在正文送达后再看一次。新来信会取消原来的等待。",
            "heartbeat",
            effect="live",
            order=312,
        ),
    ] = True
    chat_group_lookup_enabled: Annotated[
        bool,
        meta_field(
            "查询 QQ 群",
            "维护员私聊可问账号所在的群；群友只能按完整群名或群号确认当前群，不能列群。",
            "qq",
            group="scope",
            effect="live",
            order=313,
        ),
    ] = True
    chat_meme_lookup_enabled: Annotated[
        bool,
        meta_field(
            "查询通用梗",
            "允许聊天工具查本机词条和已启用的本地上游副本。查询本身不联网。"
            "QQ 维护员指令 /梗 还需在插件中启用上游词库。",
            "heartbeat",
            effect="live",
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
            "heartbeat",
            order=315,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default_factory=dict, max_length=500)
    chat_assets_enabled: Annotated[
        bool,
        meta_field(
            "受托发送素材",
            "AI伙伴只能发送维护员为当前 QQ 会话授权的普通图片或文件。此功能无权访问其他本机文件。",
            "heartbeat",
            order=316,
        ),
    ] = True
    # 一段回复最多拆成几条。
    max_reply_messages: Annotated[
        int,
        meta_field(
            "回复条数上限", "一次回复最多拆成多少条。", "heartbeat", effect="live", order=104
        ),
    ] = Field(default=4, ge=1)
    incomplete_reply_grace_minutes: Annotated[
        int,
        meta_field(
            "旧草稿核对宽限（分钟）",
            "启动后核对超过宽限的未结清草稿，只检查已记录内容与回执，不自动补发。",
            "heartbeat",
            effect="live",
            order=58,
        ),
    ] = Field(default=10, ge=1, le=1440)
    stop_segments_on_failure: Annotated[
        bool,
        meta_field(
            "分段失败停止后续",
            "文字段投递失败时停止本轮尚未发送的后续段，不自动重试。",
            "heartbeat",
            effect="live",
            order=59,
        ),
    ] = True
    priority_preempt_background: Annotated[
        bool,
        meta_field(
            "高优先级来信抢占后台思考",
            "点名或特别关心来信可取消后台思考，不会截断正在发送的分段。",
            "heartbeat",
            effect="live",
            order=318,
        ),
    ] = True
    typing_hurry_on_new_message: Annotated[
        bool,
        meta_field(
            "新来信催促未发完的分段",
            "同一会话来信时缩短剩余分段的等待。",
            "heartbeat",
            effect="live",
            order=319,
        ),
    ] = True
    typing_hurry_seconds: Annotated[
        float,
        meta_field(
            "催促后的单段最大延迟（秒）",
            "新来信后每段最多等待多久。",
            "heartbeat",
            effect="live",
            order=320,
        ),
    ] = Field(default=0.5, ge=0, le=5, allow_inf_nan=False)
    typing_delay_enabled: Annotated[
        bool,
        meta_field(
            "分段打字延迟", "模拟输入后续分段所需的用时。", "heartbeat", effect="live", order=106
        ),
    ] = True
    quote_once_per_message: Annotated[
        bool,
        meta_field(
            "同一原件只引用一次",
            "以 QQ 投递回执记录已成功引用的原件。",
            "heartbeat",
            effect="live",
            order=45,
        ),
    ] = True
    reply_review_escalate_at: Annotated[
        int,
        meta_field(
            "第几次驳回时提醒简答或结束",
            "超过重新考虑次数上限时不会触发。",
            "heartbeat",
            effect="live",
            order=18,
        ),
    ] = Field(default=2, ge=1, le=5)
    reply_review_max_vetoes: Annotated[
        int,
        meta_field(
            "最多重新考虑几次",
            "驳回后可能再次调用规划和回复模型，增加费用和等待，也可能保持沉默。",
            "heartbeat",
            effect="live",
            order=19,
        ),
    ] = Field(default=3, ge=1, le=8)
    reply_review_window_seconds: Annotated[
        int,
        meta_field(
            "再审窗口（秒）",
            "从首次回复结果返回时计时，超时后不再重试。整轮思考时限从更早阶段开始。",
            "heartbeat",
            effect="live",
            order=20,
        ),
    ] = Field(default=60, ge=30, le=1800)
    inbox_idle_before_reading_seconds: Annotated[
        float,
        meta_field(
            "群聊空闲翻阅等待（秒）",
            "收件箱巡检前需要连续空闲多久。设为 0 表示无需空闲等待，统一唤醒仍遵守大厅的等待期限。",
            "heartbeat",
            effect="live",
            order=65,
        ),
    ] = Field(default=300.0, ge=0, le=3600, allow_inf_nan=False)
    fact_boundary_guard_enabled: Annotated[
        bool,
        meta_field(
            "私聊事实边界",
            "在私聊中提醒区分已确认事实与猜测。",
            "heartbeat",
            effect="live",
            order=21,
        ),
    ] = True
    nightly_reflection_enabled: Annotated[
        bool,
        meta_field(
            "自主反思", "有新经历且自然空闲时可反思，白天和夜间均可进行。", "heartbeat", order=37
        ),
    ] = True
    reflection_daily_limit: Annotated[
        int,
        meta_field(
            "每日反思上限",
            "每个预算日最多调用几次反思模型，默认凌晨四点换日。",
            "heartbeat",
            depends_on="heartbeat.nightly_reflection_enabled",
            effect="live",
            order=38,
        ),
    ] = Field(default=3, ge=1, le=MAX_REFLECTION_CALLS)
    reflection_cooldown_hours: Annotated[
        float,
        meta_field(
            "反思间隔（小时）",
            "两次反思调用之间至少经过的时间，重启和换日不重置。",
            "heartbeat",
            depends_on="heartbeat.nightly_reflection_enabled",
            effect="live",
            order=39,
        ),
    ] = Field(default=4.0, ge=0.25, le=168, allow_inf_nan=False)
    reflection_lookback_hours: Annotated[
        int,
        meta_field(
            "反思回顾时长（小时）",
            "只考虑最近这段时间内未用于反思的真实经历。",
            "heartbeat",
            depends_on="heartbeat.nightly_reflection_enabled",
            effect="live",
            order=40,
        ),
    ] = Field(default=24, ge=1, le=168)
    quote_auto_enabled: Annotated[
        bool,
        meta_field(
            "自动引用较远的回复目标",
            "只影响 auto；规划器显式 always/never 优先。不支持引用的通道和非文字动作不会引用。",
            "heartbeat",
            effect="live",
            order=273,
        ),
    ] = True
    quote_distance_threshold: Annotated[
        int,
        meta_field(
            "自动引用消息距离",
            "目标之后同会话普通消息达到此数量时引用，范围 1–100；默认 8。",
            "heartbeat",
            effect="live",
            order=274,
        ),
    ] = Field(default=8, ge=1, le=100)
    quote_max_age_seconds: Annotated[
        float,
        meta_field(
            "自动引用时间阈值（秒）",
            "QQ 群聊中，目标消息发出这么多秒后自动引用。范围 0–86400，默认 120。"
            "设为 0 仅关闭时间判断。QQ 私聊不按时间自动引用。",
            "heartbeat",
            effect="live",
            order=275,
        ),
    ] = Field(default=120.0, ge=0, le=86400)
    typing_speed_multiplier: Annotated[
        float,
        meta_field(
            "分段打字速度倍率",
            "仅在分段打字延迟启用时生效。1 保持原速，2 表示用时减半。",
            "heartbeat",
            effect="live",
            order=107,
        ),
    ] = Field(default=2.0, ge=0.1, le=10, allow_inf_nan=False)
    typing_han_seconds: Annotated[
        float,
        meta_field(
            "每个汉字用时（秒）",
            "计算后续分段的打字时间时，每个汉字累加的秒数。",
            "heartbeat",
            effect="live",
            order=109,
        ),
    ] = Field(default=0.9, ge=0, allow_inf_nan=False)
    typing_other_seconds: Annotated[
        float,
        meta_field(
            "每个其他字符用时（秒）",
            "计算后续分段的打字时间时，每个非汉字字符累加的秒数。",
            "heartbeat",
            effect="live",
            order=110,
        ),
    ] = Field(default=0.38, ge=0, allow_inf_nan=False)
    typing_jitter_min_seconds: Annotated[
        float,
        meta_field(
            "随机延迟下限（秒）",
            "每个后续分段额外等待的最少秒数。",
            "heartbeat",
            effect="live",
            order=111,
        ),
    ] = Field(default=0.3, ge=0, allow_inf_nan=False)
    typing_jitter_max_seconds: Annotated[
        float,
        meta_field(
            "随机延迟上限（秒）",
            "每个后续分段额外等待的最多秒数。",
            "heartbeat",
            effect="live",
            order=112,
        ),
    ] = Field(default=1.7, ge=0, allow_inf_nan=False)
    # 用户在 identity.toml 里改了设定后，这次运行的系统上下文里告诉它哪几层被改了（D62）。
    # 只说哪几层，不给旧内容；时间线照样记，关掉只影响它知不知道。
    identity_changes_in_prompt: Annotated[
        bool,
        meta_field(
            "设定变更提示",
            "回复时提醒模型你修改过哪些人设层。",
            "heartbeat",
            effect="live",
            order=113,
        ),
    ] = True
    # 扮演模式（路线图 1.12，D65）：实验对照组，默认关闭。开启时 open_core 不创建身体和样本存储，
    # 所有身体信号机制都不起作用，系统上下文里只写一段固定的「你有精力和心情」让模型自己演。
    # 月度上限、失控拦截、急停、权限检查这些安全检查照常生效。
    roleplay_mode: Annotated[bool, FILE_ONLY_FIELD] = False
    # D433 still counts originals when clearing the source chat.
    working_memory_capacity: Annotated[
        int,
        meta_field(
            "短期记忆容量",
            "每条对话或行动结果占一组。同次浏览同帖的新增内容每五条一组。"
            "达到容量或超过规划目标的一半时，空闲时整理较早经历，保留原件。"
            "默认 50 组。保存后重启生效。",
            "heartbeat",
            order=92,
        ),
    ] = Field(default=DEFAULT_WORKING_MEMORY_CAPACITY, ge=2, le=300)
    # Preserve complete recent groups, including the last partial Qzone group.
    working_memory_retain: Annotated[
        int,
        meta_field(
            "保留近期经历组数",
            "整理后完整保留最近这些组中的原件。规划时优先保留它们和中期滚动摘要。"
            "须小于短期记忆容量。默认 20 组。保存后重启生效。",
            "heartbeat",
            order=93,
        ),
    ] = Field(default=20, ge=1)
    remember_action_outcomes: Annotated[
        bool,
        meta_field(
            "记住行动结果",
            "将空间操作、日程变化、探索结果和主动联系的回应情况记入短期记忆。"
            "可能增加后台整理次数。关闭后保留已有记录和近期活动。保存后重启生效。",
            "heartbeat",
            order=93,
        ),
    ] = Field(default=True, strict=True)
    working_memory_summary_max_chars: Annotated[
        int,
        meta_field(
            "中期滚动摘要字数上限",
            "将较早经历整理成一条中期摘要，目标字数为上限的八分之五。默认 1600。",
            "heartbeat",
            effect="live",
            order=93,
        ),
    ] = Field(default=1600, ge=400, le=4000)

    @property
    def effective_qq_emoji_duel_cooldown_seconds(self) -> float:
        """旧配置显式设置共享冷却时，斗图继续沿用该值（D232）。"""
        if "qq_emoji_duel_cooldown_seconds" in self.model_fields_set:
            return self.qq_emoji_duel_cooldown_seconds
        if "qq_emoji_followup_cooldown_seconds" in self.model_fields_set:
            return self.qq_emoji_followup_cooldown_seconds
        return self.qq_emoji_duel_cooldown_seconds

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_organ_names(cls, value: object) -> object:
        """旧配置可照常读取，但规划和回复固定走内置器官的模型绑定。

        表情语义开关已删，向量模型配好后自动启用，旧键同样丢弃（D107）。
        """
        return drop_legacy_keys(
            value,
            (
                "working_memory_enabled",
                "focus_working_memory_enabled",
                "plan_organ",
                "reply_organ",
                "qq_emoji_semantic_enabled",
                "qq_emoji_followup_probability",
                "reply_split_mode",
                "min_message_chars",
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

    @field_validator("inbox_idle_before_reading_seconds")
    @classmethod
    def validate_idle_before_reading_seconds(cls, value: float) -> float:
        """空闲翻阅阈值为零（关闭门槛）或至少 30 秒。"""
        if 0 < value < 30:
            raise ValueError("inbox_idle_before_reading_seconds 必须为 0 或 30–3600 秒")
        return value

    @model_validator(mode="after")
    def validate_typing_jitter(self) -> Self:
        """打字随机延迟的下限不能超过上限。"""
        if self.typing_jitter_min_seconds > self.typing_jitter_max_seconds:
            raise ValueError("typing_jitter_min_seconds 不能超过 typing_jitter_max_seconds")
        return self

    @model_validator(mode="after")
    def validate_working_memory_window(self) -> Self:
        """保留的近期焦点必须比短期记忆容量小。"""
        if self.working_memory_retain >= self.working_memory_capacity:
            raise ValueError("working_memory_retain 必须小于 working_memory_capacity")
        return self
