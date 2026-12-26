"""图片视觉、索引、长期记忆与语言学习配置。"""

from collections.abc import Mapping
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.config_types import (
    drop_legacy_keys,
)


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
            "单次附图上限",
            "每次规划或回复请求中，普通图片和缺少画面说明的表情包共用此上限。填零不附图。",
            "vision",
            order=51,
        ),
    ] = Field(default=3, ge=0, le=10)
    history_scan_limit: Annotated[
        int,
        meta_field(
            "选图回看条数",
            "规划和回复选图时回看的历史记录条数，包含缺少画面说明的表情包，不改变文字上下文。",
            "vision",
            order=52,
        ),
    ] = Field(default=20, ge=1, le=50)
    image_compression_threshold_mb: Annotated[
        float,
        meta_field(
            "普通图片压缩阈值（MB）",
            "直传、后台说明和图片索引仅在普通静图超过此大小时尝试压缩。"
            "1 MB 为 1024 × 1024 字节。填零时每张普通静图都尝试压缩。",
            "vision",
            order=53,
        ),
    ] = Field(default=1.5, ge=0, le=8)
    image_max_side: Annotated[
        int,
        meta_field(
            "压缩后最长边（像素）",
            "压缩普通静图时按此上限等比缩小，不放大小图。文件未变小时沿用原图。"
            "表情包附图最长边不超过 256 像素。原件不变。",
            "vision",
            order=54,
        ),
    ] = Field(default=512, ge=256, le=2048)
    background_descriptions: Annotated[
        bool,
        meta_field(
            "后台图片说明", "在后台生成缺少的普通图片说明，独立于模型直接看图。", "vision", order=55
        ),
    ] = True
    background_description_limit: Annotated[
        int,
        meta_field(
            "每轮后台描述上限", "每轮最多处理多少张缺少说明的普通图片。", "vision", order=56
        ),
    ] = Field(default=8, ge=1, le=20)
    similar_caption_hints: Annotated[
        StrictBool,
        meta_field(
            "参考相似图片说明",
            "相似图片的细节可能不同，说明只作未确认的提示。关闭后仍可识别原图、"
            "复用相同图片的说明和匹配表情包。",
            "vision",
            order=57,
        ),
    ] = True
    continue_recognition_on_switch: Annotated[
        StrictBool,
        meta_field(
            "切换会话后继续识图",
            "切换会话后，允许已接收的识图任务继续完成。关闭后会取消原会话的任务。"
            "仍需通过权限检查，串行调用时优先处理前台请求。",
            "vision",
            order=58,
        ),
    ] = True
    text_image_wait_seconds: Annotated[
        float,
        meta_field(
            "纯文本识图等待上限（秒）",
            "纯文本规划和回复每轮共用一次等待，只等已在识别的本轮图片。"
            "填零或串行调用时不等待，发送前仍会读取已有说明。",
            "vision",
            order=59,
        ),
    ] = Field(default=2.0, ge=0, le=5, allow_inf_nan=False)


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
            "后台向量索引批量条数",
            "每批处理 1–200 个向量目标。表情标签和图片分批处理，知识索引还受自身上限约束。",
            "indexing",
            order=65,
        ),
    ] = Field(default=32, ge=1, le=200)
    # 两批之间等待多少秒；0 表示不额外等待，让出一拍就继续。
    interval_seconds: Annotated[
        float,
        meta_field(
            "索引批次间隔（秒）",
            "批次间等待 0–3600 秒，切换索引类型也要等待。0 表示让出执行机会后继续。",
            "indexing",
            order=66,
        ),
    ] = Field(default=5.0, ge=0, le=3600, allow_inf_nan=False)


_MAX_NATURAL_RESULTS = 20


class _LegacyRecallLimits(BaseModel):
    """Validate the old counts independently before combining them."""

    model_config = ConfigDict(strict=True)

    heuristic_max_results: int = Field(default=3, ge=1, le=_MAX_NATURAL_RESULTS)
    heuristic_fact_max_results: int = Field(ge=0, le=_MAX_NATURAL_RESULTS)


class MemoryConfig(BaseModel):
    """增量记忆索引和按关键词召回的开关与上限（D80）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool, meta_field("记忆索引", "是否为记忆建立可搜索的索引。", "memory", order=218)
    ] = True
    record_lived_episodes: Annotated[
        bool,
        meta_field(
            "记录长期亲历事件",
            "记录新收到的定向空间评论、已确认的互动、完成的约定和探索收获，供日后按主题或日期查找。"
            "关闭后保留已有记录，常规探索收获仍会进入索引。重启后生效。",
            "memory",
            order=222,
            depends_on="memory.enabled",
        ),
    ] = True
    recall_enabled: Annotated[
        bool,
        meta_field(
            "回复记忆检索", "回复时是否允许查找长期记忆，包括规划工具查询。", "memory", order=219
        ),
    ] = True
    heuristic_recall_enabled: Annotated[
        bool,
        meta_field(
            "规划前自动召回",
            "开启自然联想和发送者简略画像。关闭后仍可响应明确的回忆提示或工具请求。",
            "memory",
            order=220,
        ),
    ] = True
    heuristic_topic_enabled: Annotated[
        bool,
        meta_field(
            "日常话题联想",
            "从普通来信提取话题，在本机查找有关记忆。关闭后仍可用明确的回忆提示和查询工具。",
            "memory",
            order=223,
            depends_on="memory.heuristic_recall_enabled",
        ),
    ] = True
    replyer_automatic_facts_enabled: Annotated[
        bool,
        meta_field(
            "回复时参考自动召回的事实",
            "允许回复器使用本轮已发给规划器、与回复对象和话题相关的完整事实。"
            "关闭后仍可使用主动查询的结果。",
            "memory",
            order=224,
            depends_on="memory.recall_enabled",
        ),
    ] = True
    heuristic_impression_window: Annotated[
        int,
        meta_field(
            "聊天印象消息数",
            "生成搜索用的聊天印象时，最多参考同一会话最近多少条消息，范围 3–64。",
            "memory",
            order=226,
            depends_on="memory.heuristic_recall_enabled",
        ),
    ] = Field(default=20, ge=3, le=64)
    heuristic_impression_min_interval_seconds: Annotated[
        int,
        meta_field(
            "聊天印象最短间隔（秒）",
            "同一会话两次调用快速模型至少间隔多少秒，范围 1–3600。失败和超时也计入间隔。",
            "memory",
            order=226,
            depends_on="memory.heuristic_recall_enabled",
        ),
    ] = Field(default=30, ge=1, le=3600)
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
            "评价已投递回复的记忆依据。标为有用可提高后续排序，标为无用可降低排序。",
            "memory",
            order=230,
        ),
    ] = True
    heuristic_max_results: Annotated[
        int,
        meta_field(
            "自然召回条数",
            "每轮规划前自动召回的记忆和事实合计最多多少条，范围 1–20。简略画像单独计数。",
            "memory",
            order=224,
        ),
    ] = Field(default=5, ge=1, le=_MAX_NATURAL_RESULTS)
    heuristic_profile_max_results: Annotated[
        int,
        meta_field(
            "简略画像条数",
            "每轮规划前最多提供几位已认识发送者的画像，范围 0–5，0 关闭。",
            "memory",
            order=225,
        ),
    ] = Field(default=2, ge=0, le=5)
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
            "规划器合并多轮记忆查询时共用此字符上限（100–20000）。"
            "自动召回单独计数，上限取此值与 900 中的较小值。"
            "两种召回都只保留能完整放下的条目。",
            "memory",
            order=229,
        ),
    ] = Field(default=4000, ge=100, le=20000)
    index_batch: Annotated[
        int,
        meta_field("长期记忆索引批量条数", "每次最多增量写入多少条长期记忆。", "memory", order=231),
    ] = Field(default=200, ge=1, le=5000)
    consolidation_enabled: Annotated[
        bool,
        meta_field(
            "后台记忆整理",
            "空闲时整理记忆。夜间照常整理，白天每次一批，成功后按设置的最短间隔冷却，"
            "重启不重置。关闭睡眠节律时沿用白天规则。停止整理后仍能召回已有的有效记忆。",
            "memory",
            order=232,
        ),
    ] = True
    consolidation_batch: Annotated[
        int,
        meta_field(
            "记忆整理批量条数",
            "后台整理每批最多读取的记录数，也是会话批量条数的上限。非会话记忆需满一批。",
            "memory",
            order=233,
        ),
    ] = Field(default=64, ge=1, le=500)
    conversation_batch: Annotated[
        int,
        meta_field(
            "会话整理批量条数",
            "同一会话积累到此条数即可整理，最多取记忆整理批量条数。"
            "不足时，连续 1 小时没有新消息后也可整理。",
            "memory",
            order=233,
            depends_on="memory.consolidation_extract_enabled",
        ),
    ] = Field(default=36, ge=1, le=500)
    consolidation_min_interval_seconds: Annotated[
        int,
        meta_field(
            "白天整理最短间隔（秒）",
            "白天或关闭睡眠节律时，从上一次成功整理开始计时。"
            "重启后继续计时，设为 3600 可恢复每小时一批。",
            "memory",
            order=233,
            depends_on="memory.consolidation_enabled",
        ),
    ] = Field(default=60, ge=1, le=3600)
    consolidation_attempt_limit: Annotated[
        int,
        meta_field(
            "会话整理自动尝试上限",
            "同一批原件每个阶段的自动尝试总次数，包含首次。失败后至少等待 1 分钟，达到上限后暂停。",
            "memory",
            order=233,
            depends_on="memory.consolidation_extract_enabled",
        ),
    ] = Field(default=2, ge=1, le=3)
    consolidation_half_life_days: Annotated[
        float,
        meta_field(
            "记忆基础半衰期（天）",
            "一条尚未想起过的记忆，每过这么多天，时间权重减半。权重低的记忆在召回时排得更靠后。",
            "memory",
            order=234,
        ),
    ] = Field(default=30.0, gt=0, allow_inf_nan=False)
    consolidation_extract_enabled: Annotated[
        bool,
        meta_field(
            "整理时提取记忆要点",
            "开启后台记忆整理后，是否再用总结器官提取事实或关系。关闭后已有的有效事实和摘要仍可召回。",
            "memory",
            order=235,
        ),
    ] = True
    person_fact_writeback_enabled: Annotated[
        bool,
        meta_field(
            "回复后提取人物事实",
            "确认回复送达后，在空闲时从实际回复对象的原话提取事实。"
            "需要开启后台整理和记忆要点提取，关闭后保留已有事实。",
            "memory",
            order=235,
            depends_on="memory.consolidation_extract_enabled",
        ),
    ] = True
    semantic_deduplication_enabled: Annotated[
        bool,
        meta_field(
            "比较含义相近的事实",
            "空闲时可使用总结模型和已配置的向量模型比较相近说法，可能产生费用。"
            "关闭后仍会核对来源、完全相同的事实和明确更正。",
            "memory",
            order=235,
            depends_on="memory.consolidation_extract_enabled",
        ),
    ] = True
    conversation_episodes_enabled: Annotated[
        bool,
        meta_field(
            "整理会话事件",
            "空闲时用总结模型将有关联的事实和摘要整理成带时间的会话事件，可能产生费用。"
            "关闭后保留已有事件，不影响亲历事件的记录。",
            "memory",
            order=235,
            depends_on="memory.consolidation_extract_enabled",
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
    reinforcement_enabled: Annotated[
        bool,
        meta_field(
            "长期记忆衰减与强化",
            "长期记忆进入规划器（Planner）的实际输入就算想起，即使本轮没有回复。想起后重新计时，衰减也会变慢。",
            "memory",
            order=236,
        ),
    ] = True
    reinforcement_max_half_life_days: Annotated[
        float,
        meta_field(
            "强化后最长半衰期（天）",
            "每想起一次，半衰期增加基础时长的一半，最多延长到这里设定的天数。",
            "memory",
            order=237,
            depends_on="memory.reinforcement_enabled",
        ),
    ] = Field(default=180.0, ge=30.0, le=730.0)
    auto_correction_enabled: Annotated[bool, FILE_ONLY_FIELD] = True

    @model_validator(mode="before")
    @classmethod
    def merge_legacy_recall_limits(cls, value: object) -> object:
        """Preserve the previous combined capacity when loading a split configuration."""
        value = drop_legacy_keys(value, ("max_results", "removal_operations_enabled"))
        if not isinstance(value, Mapping) or "heuristic_fact_max_results" not in value:
            return value
        limits = _LegacyRecallLimits.model_validate(value)
        data = dict(value)
        del data["heuristic_fact_max_results"]
        data["heuristic_max_results"] = min(
            limits.heuristic_max_results + limits.heuristic_fact_max_results, _MAX_NATURAL_RESULTS
        )
        return data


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
    expression_clusters_enabled: Annotated[
        bool,
        meta_field(
            "按表达方式簇召回",
            "将相同使用情景的不同说法归为一簇。普通和向量召回时，每个相关簇随机取一条可用表达。"
            "关闭后按单条召回。控制台始终展示全部可用表达方式簇。",
            "language",
            order=236,
        ),
    ] = True
    cleanup_enabled: Annotated[
        bool,
        meta_field(
            "定期整理学习条目",
            "默认仅合并用法和内容完全相同的表达与黑话，保留原件可恢复。相似、人设和闲置问题只建议。",
            "language",
            order=67,
        ),
    ] = True
    curation_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    curation_mode: Annotated[
        Literal["exact", "report", "apply"],
        meta_field(
            "学习整理方式",
            "exact 仅自动合并完全重复项；report 仅生成建议；"
            "apply 允许额外执行相似表达合并、人设筛选、黑话复核和表情整理。",
            "language",
            choice_labels={
                "exact": "仅合并完全重复项",
                "report": "仅生成建议",
                "apply": "执行扩展整理",
            },
            order=70,
        ),
    ] = "exact"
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
            "每次自动合并完全重复项的总上限，也是每类轮换复核的批次上限。",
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
            "未启用或回退重排序时，表达向量召回最多取多少条候选，范围 1–50，默认 20；"
            "启用重排序时改用重排序粗召回上限（默认 50）。",
            "language",
            order=238,
        ),
    ] = Field(default=20, ge=1, le=50)
    expression_rerank_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    expression_rerank_pool_size: Annotated[int, FILE_ONLY_FIELD] = Field(default=50, ge=10, le=100)
    expression_rerank_top_k: Annotated[int, FILE_ONLY_FIELD] = Field(default=15, ge=5, le=30)
    expression_selector_enabled: Annotated[
        bool,
        meta_field(
            "表达二次模型终选",
            "启用重排序后，是否再调用快速模型从精排候选中挑选 0–5 条表达；"
            "默认关闭以省去额外模型耗时。未配置重排序时自动回退快速模型。",
            "language",
            order=239,
        ),
    ] = False
    expression_rerank_min_score: Annotated[
        float,
        meta_field(
            "重排序最低相关度分数",
            "纯重排序直接选表达时，低于该分数的候选会被过滤，全不达标则本轮不注入表达；按所用重排序模型分值区间调整。",
            "language",
            order=240,
        ),
    ] = Field(default=0.25, ge=-10.0, le=10.0, allow_inf_nan=False)
    expression_rerank_dedup_similarity: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=0.85, ge=0.5, le=1.0, allow_inf_nan=False
    )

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
        int,
        meta_field(
            "每日回顾最早时间（当地小时）",
            "日记和人设成长共用此时间。关闭日记后，成长仍需等到此时。开启日记时须先尝试写日记。",
            "diary",
            order=240,
        ),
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
    include_reflection: Annotated[
        bool,
        meta_field(
            "人设回顾参考反思",
            "只将有效的自主反思作为背景。改变仍需独立的原始经历和审查。",
            "persona_growth",
            order=249,
        ),
    ] = True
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
