"""心跳节奏、消息防抖和规划器控制。"""

from collections.abc import Mapping
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.config_types import (
    DEFAULT_THOUGHT_DEADLINE_SECONDS,
    drop_legacy_keys,
)

MEMO_LIMIT_HINT = (
    "所有会话共用此上限。满额时新增会替换最久未更新的一条。"
    "降低上限前先核对清单，确认后永久删除列出的备忘录。"
    "已有条数超出上限时保留全部备忘录，暂停新增，仍可编辑和删除。"
)


class HeartbeatPlanningConfig(BaseModel):
    """心跳的配置（aureus.toml 的 [heartbeat]，设计见 docs/10-decisions.md 的 D41）。"""

    # 和 SafetyConfig 一样用严格类型：写成字符串或 true/false 的数字直接报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    thoughts_enabled: Annotated[
        bool,
        meta_field(
            "念头",
            "允许自动记录并继续推进短期念头（来自探索收获、夜间反思与空闲联想）。",
            "heartbeat",
            order=138,
        ),
    ] = True
    thoughts_max_active: Annotated[
        int,
        meta_field(
            "同时保留念头上限",
            "超限时放下热情最低、最久未碰的旧念头。",
            "heartbeat",
            order=139,
            depends_on="heartbeat.thoughts_enabled",
        ),
    ] = Field(default=8, ge=1, le=30)
    thoughts_decay_hours: Annotated[
        float,
        meta_field(
            "念头热情半衰期（小时）",
            "经过这么久未推进，念头热情减半；跌破门槛后自动放下。",
            "heartbeat",
            order=140,
            depends_on="heartbeat.thoughts_enabled",
        ),
    ] = Field(default=48.0, ge=1, le=720)
    memos_enabled: Annotated[
        bool,
        meta_field(
            "备忘录",
            "允许长期记录并手动维护正在推进的事项，不会按时间过期。",
            "heartbeat",
            order=141,
        ),
    ] = True
    memos_max_items: Annotated[
        int,
        meta_field(
            "备忘录条数上限",
            MEMO_LIMIT_HINT,
            "heartbeat",
            effect="live",
            order=142,
            depends_on="heartbeat.memos_enabled",
        ),
    ] = Field(default=20, ge=1, le=100)
    impulse_arbiter_enabled: Annotated[
        bool,
        meta_field(
            "空闲冲动竞争",
            "按当下状态选择空闲行为，关闭时恢复原有顺序。",
            "heartbeat",
            effect="live",
            order=143,
        ),
    ] = True
    impulse_min_score: Annotated[
        float,
        meta_field(
            "空闲行动最低分",
            "没有候选达到此分时保持安静。",
            "heartbeat",
            order=144,
            depends_on="heartbeat.impulse_arbiter_enabled",
        ),
    ] = Field(default=0.35, ge=0, le=1)
    impulse_repeat_penalty: Annotated[
        float,
        meta_field(
            "重复行动扣分",
            "近期完成过的同类行动分数暂时降低。",
            "heartbeat",
            order=145,
            depends_on="heartbeat.impulse_arbiter_enabled",
        ),
    ] = Field(default=0.25, ge=0, le=1)
    impulse_jitter: Annotated[
        float,
        meta_field(
            "冲动分数浮动",
            "为接近的候选分数添加轻微随机浮动。",
            "heartbeat",
            order=146,
            depends_on="heartbeat.impulse_arbiter_enabled",
        ),
    ] = Field(default=0.08, ge=0, le=0.25)

    inbox_stale_message_seconds: Annotated[
        float,
        meta_field(
            "旧消息过期间隔（秒）",
            "超过此时长的未读优先来信和被抢占退回的旧批次不再作为新消息自动触发回复；"
            "设为 0 表示不按时长过期。",
            "heartbeat",
            effect="live",
            order=96,
        ),
    ] = Field(default=1800.0, ge=0.0, le=86400.0, allow_inf_nan=False)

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
        meta_field(
            "心跳间隔（秒）",
            "程序每隔多少秒检查一次待处理的事。",
            "heartbeat",
            effect="live",
            order=80,
        ),
    ] = Field(default=60.0, ge=1)
    # 已废弃（D69 第 7 条）：旧的四种神经递质模型已删，这个开关不再起作用。
    # 写了它的旧配置照常启动，启动时警告一次；下个阶段删掉这个字段。None 表示没写。
    advance_biomodel: Annotated[bool | None, FILE_ONLY_FIELD] = None
    # 每拍算出的认知状态是否在自述变化时写进时间线（D34、D41 第 4 条；D5 每个机制都能单独关）。
    broadcast_cognitive_state: Annotated[
        bool,
        meta_field(
            "状态变化记录", "是否把认知状态的变化记进时间线。", "heartbeat", effect="live", order=87
        ),
    ] = True
    # 关闭时最多等进行中的器官调用多少秒，等不到就取消（D41 第 6 条）。
    shutdown_grace_seconds: Annotated[
        float,
        meta_field(
            "关机等待上限（秒）",
            "关机时最多给正在执行的任务多少秒收尾。",
            "heartbeat",
            effect="live",
            order=88,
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
        int,
        meta_field(
            "常规对话条数",
            "平时回复时可以参考最近多少条对话。",
            "heartbeat",
            effect="live",
            order=89,
        ),
    ] = Field(default=20, ge=1)
    # 正文就绪后最多再等表情多久，超时就只发文字（D117）。
    emoji_selection_grace_seconds: Annotated[
        float,
        meta_field(
            "表情等待宽限（秒）",
            "正文就绪后最多等多久让表情一起发。超过时先发文字；启用补发后，仍可在本轮稍后发表情。",
            "heartbeat",
            effect="live",
            order=90,
        ),
    ] = Field(default=0.8, ge=0, le=5)
    emoji_selection_cancel_wait_seconds: Annotated[
        float,
        meta_field(
            "表情取消等待（秒）",
            "取消表情选择后最多再等多久；超时只发文字。",
            "heartbeat",
            effect="live",
            order=86,
        ),
    ] = Field(default=1.0, ge=0.1, le=5.0, allow_inf_nan=False)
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
            "每次进入会话处理的最新未读条数",
            "成功接收本批后，更早的普通未读也会标为已读，仍可在收件箱查找。"
            "维护员来信超出上限仍有后续处理机会。此项与每页显示条数、工作记忆分开。",
            "heartbeat",
            effect="live",
            order=95,
        ),
    ] = Field(default=15, ge=1, le=200)
    inbox_residence_seconds: Annotated[
        float,
        meta_field(
            "会话驻留时长（秒）",
            "回复后留在当前会话继续接收消息的时间；设为零关闭，其他值为三十到三千六百秒。",
            "heartbeat",
            effect="live",
            order=56,
        ),
    ] = Field(default=300.0, ge=0, le=3600)
    mention_pull_enabled: Annotated[
        bool,
        meta_field(
            "聊天中提示其他会话的点名和特别关心",
            "只控制驻留时的跨会话提示。关闭后仍可优先排队；特别关心不会授予维护员权限。",
            "heartbeat",
            effect="live",
            order=57,
        ),
    ] = True
    priority_handoff_enabled: Annotated[
        bool,
        meta_field(
            "回复发完后优先切换会话",
            "发完当前回复后，优先处理其他会话的高优先级消息，再返回原会话。关闭后按正常会话顺序排队。",
            "heartbeat",
            effect="live",
            order=57,
        ),
    ] = True

    @model_validator(mode="before")
    @classmethod
    def map_legacy_priority_handoff(cls, value: object) -> object:
        """读取旧交接设置，优先使用显式的新值。"""
        if not isinstance(value, Mapping) or "idle_priority_handoff_enabled" not in value:
            return value
        data = dict(value)
        data.setdefault("priority_handoff_enabled", data.pop("idle_priority_handoff_enabled"))
        return data

    @model_validator(mode="before")
    @classmethod
    def ignore_removed_weariness_fields(cls, value: object) -> object:
        """接收升级前的群聊和私聊厌倦配置。"""
        suffixes = ("enabled", "window_seconds", "reply_window", "min_samples", "high_at")
        private_keys = ("private_window_seconds", "private_half_life_seconds", "private_full_turns")
        return drop_legacy_keys(
            value,
            (
                *(f"conversation_boredom_{key}" for key in suffixes),
                *(f"conversation_weariness_{key}" for key in (*suffixes, *private_keys)),
            ),
        )

    # 等待连续来信（D142）：off 不等待；fast/natural/steady 的等待规则见 heartbeat/debounce.py。
    # 群聊和私聊共用一个档位。
    message_debounce_mode: Annotated[
        Literal["off", "fast", "natural", "steady"],
        meta_field(
            "等待连续来信",
            "合并同一会话短时间内连续来信的等待档位：关闭不等待；快速安静 1 秒、活跃 3 秒、同人 1 "
            "秒、换人 0.5 秒；自然 2/5/2/0.5 秒；沉稳 "
            "4/7/4/2 秒。三档共用规则：裸图开批至少 4 秒，批次内纯表情包不延长，整批最多 8 秒，"
            "@或提及最多 1 秒。群聊和私聊共用一个档位。",
            "heartbeat",
            choice_labels={"off": "关闭", "fast": "快速", "natural": "自然", "steady": "沉稳"},
            effect="live",
            order=96,
        ),
    ] = "steady"
    # 快速反应模式（D142）：规划器使用流式请求，新消息可打断并带上新消息重来。
    planner_message_steering: Annotated[
        bool,
        meta_field(
            "规划时如何处理新来信",
            "普通模式等待完整规划结果，流式模式逐步接收。仅允许重来时，符合条件的新来信才会打断规划。"
            "重来可能增加模型调用，任何模式都可能选择不回复。",
            "heartbeat",
            effect="live",
            order=97,
        ),
    ] = True
    # 一轮规划最多因新消息打断重来几次；0 表示从不打断（D142）。
    planner_steering_max_interrupts: Annotated[
        int,
        meta_field(
            "打断重来上限",
            "仅在流式规划且允许重来时生效。达到上限后，AI伙伴继续当前规划，再决定是否回复。",
            "heartbeat",
            effect="live",
            order=98,
        ),
    ] = Field(default=0, ge=0, le=20)
    # Planner 工具循环上限（D158）；第 1 小步仍保持每轮单工具行为。
    inner_monologue_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    associative_thoughts_enabled: Annotated[
        bool, meta_field("空闲联想", "空闲时从记忆和黑话中联想念头。", "heartbeat", effect="live")
    ] = True
    associative_thought_interval_minutes: Annotated[
        int,
        meta_field(
            "联想间隔", "两次空闲联想取材之间至少相隔的分钟数。", "heartbeat", effect="live"
        ),
    ] = Field(default=30, ge=1, le=1440)
    inner_monologue_max_age_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=7200, ge=300, le=86400
    )
    planner_deferred_tools_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    planner_max_lobby_hops: Annotated[int, FILE_ONLY_FIELD] = Field(default=3, ge=1, le=10)

    planner_subagent_enabled: Annotated[
        bool,
        meta_field(
            "允许委派查询和整理任务",
            "可交给另一个模型独立使用已授权工具，完成后返回结论。可能额外调用模型并产生费用。",
            "heartbeat",
            effect="restart",
            order=64,
        ),
    ] = True
    planner_subagent_organ: Annotated[
        str,
        meta_field(
            "委派任务使用的模型分工",
            "可选：指定子代理执行多轮工具调用时使用的器官名；"
            "留空时默认复用 planner 器官。保存后重启生效。",
            "heartbeat",
            effect="restart",
            order=65,
        ),
    ] = ""
    planner_subagent_async_enabled: Annotated[
        bool,
        meta_field(
            "后台执行并在完成时通知",
            "交出任务后可以继续聊天，完成后结果送回并唤醒规划器。关闭后等待任务完成。",
            "heartbeat",
            effect="restart",
            order=66,
            depends_on="heartbeat.planner_subagent_enabled",
        ),
    ] = True
    planner_subagent_max_concurrent_per_session: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=3, ge=1, le=8
    )
    planner_subagent_max_rounds: Annotated[int, FILE_ONLY_FIELD] = Field(default=6, ge=1, le=16)
    planner_subagent_max_total_calls: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=10, ge=1, le=32
    )
    planner_subagent_timeout_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=45, ge=5, le=300
    )
    planner_subagent_result_max_chars: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=1200, ge=200, le=4000
    )
    tool_result_preview_chars: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=1000, ge=300, le=4000
    )
    tool_micro_compact_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    tool_micro_compact_min_steps: Annotated[int, FILE_ONLY_FIELD] = Field(default=5, ge=3, le=16)
    tool_micro_compact_keep_recent: Annotated[int, FILE_ONLY_FIELD] = Field(default=3, ge=1, le=8)
    planner_context_max_tokens: Annotated[
        int,
        meta_field(
            "规划上下文目标（Token）",
            "0 按可用模型的窗口自动计算，未知时按 12000 估算。正整数可手动指定目标。"
            "为保留近期原文和摘要，实际输入可超过目标，但不会突破已知输入上限。"
            "上下文越长，模型用量可能越高。",
            "heartbeat",
            effect="live",
            order=59,
        ),
    ] = Field(default=0, ge=0)
    planner_input_limit_tokens: Annotated[int | None, FILE_ONLY_FIELD] = Field(default=None, gt=0)
    planner_max_rounds: Annotated[
        int,
        meta_field(
            "规划工具轮数上限",
            "一轮思考中最多执行多少轮工具查询，达到上限后停止继续查询。",
            "heartbeat",
            effect="live",
            order=60,
        ),
    ] = Field(default=8, ge=1, le=32)
    planner_tool_budget_seconds: Annotated[
        float,
        meta_field(
            "规划工具执行预算（秒）",
            "只累计工具执行时间，不含模型调用。0 关闭工具计时，整轮思考时限仍独立生效。",
            "heartbeat",
            effect="live",
            order=64,
        ),
    ] = Field(default=20.0, ge=0, le=180, allow_inf_nan=False)
    planner_max_calls_per_round: Annotated[
        int,
        meta_field(
            "每轮规划工具上限",
            "一次规划响应最多允许执行多少个工具调用。",
            "heartbeat",
            effect="live",
            order=61,
        ),
    ] = Field(default=4, ge=1, le=8)
    planner_max_total_calls: Annotated[
        int,
        meta_field(
            "本次规划工具总上限",
            "一次思考的所有规划轮次合计最多执行多少个工具调用。",
            "heartbeat",
            effect="live",
            order=62,
        ),
    ] = Field(default=12, ge=1, le=64)
    planner_duplicate_call_limit: Annotated[
        int,
        meta_field(
            "重复规划工具上限",
            "同一工具与同一参数最多允许重复调用多少次，避免无限查询。",
            "heartbeat",
            effect="live",
            order=63,
        ),
    ] = Field(default=2, ge=1, le=5)
    plan_organ: ClassVar[str] = "planner"
    viewport_page_size: Annotated[
        int,
        meta_field(
            "伪 CLI 每页消息数",
            "Planner 与 Replyer 当前屏幕显示的会话消息数。",
            "heartbeat",
            effect="live",
            order=148,
        ),
    ] = Field(default=25, ge=10, le=50)
    viewport_max_page_hops: Annotated[int, FILE_ONLY_FIELD] = Field(default=3, ge=1, le=10)
    focus_activity_retain: Annotated[int, FILE_ONLY_FIELD] = Field(default=10, ge=5, le=40)
    lobby_idle_wakeup_minutes: Annotated[
        int,
        meta_field(
            "大厅自然巡检间隔（分钟）",
            "空闲后查看大厅。设为 0 时，仅新的未读消息触发常规巡检，不重复查看同一批未读。",
            "heartbeat",
            effect="live",
            order=150,
        ),
    ] = Field(default=15, ge=0, le=180)
    unified_lobby_wakeup_enabled: Annotated[
        bool,
        meta_field(
            "大厅统一唤醒",
            "常规巡检和主动联系由大厅统一判断。收获、反思或临期话题可提前唤醒，但不打断等待。",
            "heartbeat",
            effect="live",
            order=151,
        ),
    ] = True
    conversation_affinity_enabled: Annotated[
        bool,
        meta_field(
            "会话亲和度偏好",
            "主动聊天时优先选择亲和度较高的 QQ 会话。关闭后仍显示亲和度。",
            "heartbeat",
            order=152,
        ),
    ] = True

    @field_validator("thought_deadline_seconds")
    @classmethod
    def validate_thought_deadline(cls, value: float) -> float:
        """D148：0 关闭；启用时允许 30～900 秒的单轮生成时限。"""
        if value != 0 and not 30 <= value <= 900:
            raise ValueError("单轮思考时限必须为 0 或 30～900 秒。")
        return value

    @field_validator("inbox_residence_seconds")
    @classmethod
    def validate_residence_seconds(cls, value: float) -> float:
        """驻留窗口为 0（关闭）或至少 30 秒（D148）。"""
        if 0 < value < 30:
            raise ValueError("inbox_residence_seconds 必须为 0 或 30–3600 秒")
        return value
