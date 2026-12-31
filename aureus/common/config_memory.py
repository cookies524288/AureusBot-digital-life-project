"""索引、长期记忆与语言学习配置。"""

from collections.abc import Mapping
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from pydantic.fields import FieldInfo

from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.config_types import (
    drop_legacy_keys,
)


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
            effect="live",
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
            effect="live",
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
            effect="live",
            order=66,
        ),
    ] = Field(default=5.0, ge=0, le=3600, allow_inf_nan=False)


_MAX_NATURAL_RESULTS = 20


class _LegacyRecallLimits(BaseModel):
    """Validate the old counts independently before combining them."""

    model_config = ConfigDict(strict=True)

    heuristic_max_results: int = Field(default=3, ge=1, le=_MAX_NATURAL_RESULTS)
    heuristic_fact_max_results: int = Field(ge=0, le=_MAX_NATURAL_RESULTS)


def _image(
    title: str,
    hint: str,
    order: int,
    parent: str = "image_recall_enabled",
    *,
    effect: Literal["live", "restart"] = "restart",
) -> FieldInfo:
    return meta_field(
        title, hint, "memory", order=order, effect=effect, depends_on=f"memory.{parent}"
    )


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
    image_write_enabled: Annotated[
        StrictBool,
        _image(
            "记录新的图片记忆",
            "在获准学习的会话中记录新图片、说明和关联。关闭后保留已有记忆，"
            "不影响当前对话看图或发送记录。开启不会补录历史图片。",
            238,
            "enabled",
        ),
    ] = True
    image_self_enabled: Annotated[
        StrictBool,
        _image(
            "记录自己发出的图片",
            "只记录已确认发出的图片。要记录已发出的表情包，还需开启「记录表情包」。",
            239,
            "image_write_enabled",
        ),
    ] = True
    image_stickers_enabled: Annotated[
        StrictBool,
        _image(
            "记录表情包",
            "允许记录会话中出现的表情包。与表情包的收集、登记和发送权限分别控制。",
            240,
            "image_write_enabled",
        ),
    ] = True
    image_forwards_enabled: Annotated[
        StrictBool,
        _image(
            "记录转发内容中的图片",
            "允许记录转发消息内的图片。转发中的表情包还需开启表情包记录。",
            241,
            "image_write_enabled",
        ),
    ] = True
    image_local_compensation_enabled: Annotated[
        StrictBool,
        _image(
            "在本机补充图片关联",
            "图片说明稍后到达时，在本机核对已有记忆并补充关联。这一步不额外调用模型。",
            242,
            "image_write_enabled",
        ),
    ] = True
    image_paid_compensation_enabled: Annotated[
        StrictBool,
        _image(
            "允许模型补充图片关联",
            "本机核对仍有疑问时，允许在权限和预算内调用总结模型复核新消息，可能产生费用。"
            "需开启后台记忆整理和记忆要点提取。开启不会自动补跑积压或历史任务。",
            243,
            "image_local_compensation_enabled",
        ),
    ] = False
    image_recall_enabled: Annotated[
        StrictBool,
        _image(
            "查找图片记忆",
            "控制自动联想和工具查询，不影响记录和管理。",
            244,
            "recall_enabled",
            effect="live",
        ),
    ] = True
    image_auto_recall_enabled: Annotated[
        StrictBool,
        _image("自动联想图片记忆", "需开启规划前自动召回，工具查询单独控制。", 245, effect="live"),
    ] = True
    image_exact_recall_enabled: Annotated[
        StrictBool,
        _image("查找相同原图", "关闭后相同原图也不算相似图，不影响当前识图。", 246, effect="live"),
    ] = True
    image_similar_recall_enabled: Annotated[
        StrictBool,
        _image(
            "联想相似图片",
            "仅用已有向量查找相似图片。画面相似时，图中的对象仍可能不同。当前识图单独控制。",
            247,
            effect="live",
        ),
    ] = True
    image_text_recall_enabled: Annotated[
        StrictBool,
        _image(
            "按文字和记忆查图", "从文字、事实或事件查图，工具查询也受此限制。", 248, effect="live"
        ),
    ] = True
    image_query_tool_enabled: Annotated[
        StrictBool,
        _image(
            "允许规划器主动查图", "按消息、文字或记忆查图，不上传历史图片。", 249, effect="live"
        ),
    ] = True
    image_sticker_auto_enabled: Annotated[
        StrictBool,
        _image(
            "主动联想日常表情包",
            "关闭后仍可按明确指示、已核实的事件关联或工具查询查找表情包。",
            250,
            "image_auto_recall_enabled",
            effect="live",
        ),
    ] = False
    image_replyer_enabled: Annotated[
        StrictBool,
        _image(
            "回复时参考图片记忆",
            "仅向回复器提供规划器本轮已经看到的相关自动联想。工具查询独立。",
            251,
            "image_auto_recall_enabled",
            effect="live",
        ),
    ] = True
    image_query_count: Annotated[
        int,
        _image("每轮查图上限", "每轮最多查询多少张图，范围 1–8。", 252, effect="live"),
    ] = Field(default=3, ge=1, le=8)
    image_candidate_limit: Annotated[
        int,
        _image(
            "每次查图候选上限", "每次查图最多保留多少张不同原图，范围 1–100。", 253, effect="live"
        ),
    ] = Field(default=8, ge=1, le=100)
    image_result_limit: Annotated[
        int,
        _image(
            "自动联想图片条数",
            "每轮最多保留多少条图片记忆，范围 1–20，与其他自然召回共用总上限。",
            254,
            "image_auto_recall_enabled",
            effect="live",
        ),
    ] = Field(default=3, ge=1, le=20)
    image_planner_chars: Annotated[
        int,
        _image(
            "规划器图片记忆字数",
            "最多 4000 字。与其他记忆共用预算，填零关闭。",
            255,
            "image_auto_recall_enabled",
            effect="live",
        ),
    ] = Field(default=800, ge=0, le=4000)
    image_replyer_chars: Annotated[
        int,
        _image(
            "回复器图片记忆字数",
            "自动联想最多使用 0–2000 字，不超出本轮规划器已见范围。填零不提供。",
            256,
            "image_replyer_enabled",
            effect="live",
        ),
    ] = Field(default=400, ge=0, le=2000)
    image_similarity_explicit: Annotated[
        float,
        _image(
            "明确查找相似图的最低分",
            "仅在明确要求相似图时使用，须低于需佐证的最低分。",
            257,
            "image_similar_recall_enabled",
            effect="live",
        ),
    ] = Field(default=0.72, ge=0, le=1, allow_inf_nan=False)
    image_similarity_context: Annotated[
        float,
        _image(
            "需佐证的相似图最低分",
            "还需话题、说话人或有效关联佐证。须在明确查找和高度相似的最低分之间。",
            258,
            "image_similar_recall_enabled",
            effect="live",
        ),
    ] = Field(default=0.80, ge=0, le=1, allow_inf_nan=False)
    image_similarity_high: Annotated[
        float,
        _image(
            "高度相似的最低分",
            "达到此分可独立联想，仍标为相似图。须高于需佐证的最低分。",
            259,
            "image_similar_recall_enabled",
            effect="live",
        ),
    ] = Field(default=0.90, ge=0, le=1, allow_inf_nan=False)
    recall_enabled: Annotated[
        bool,
        meta_field(
            "回复记忆检索",
            "回复时是否允许查找长期记忆，包括规划工具查询。",
            "memory",
            effect="live",
            order=219,
        ),
    ] = True
    heuristic_recall_enabled: Annotated[
        bool,
        meta_field(
            "规划前自动召回",
            "开启自然联想和发送者简略画像。关闭后仍可响应明确的回忆提示或工具请求。",
            "memory",
            effect="live",
            order=220,
        ),
    ] = True
    heuristic_topic_enabled: Annotated[
        bool,
        meta_field(
            "日常话题联想",
            "从普通来信提取话题，在本机查找有关记忆。关闭后仍可用明确的回忆提示和查询工具。",
            "memory",
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
            order=226,
            depends_on="memory.heuristic_recall_enabled",
        ),
    ] = Field(default=30, ge=1, le=3600)
    graph_recall_enabled: Annotated[
        bool,
        meta_field(
            "关系图谱检索",
            "允许检索关系图中的人物和关联证据作为回复参考。",
            "memory",
            effect="live",
            order=221,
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
            effect="live",
            order=224,
        ),
    ] = Field(default=5, ge=1, le=_MAX_NATURAL_RESULTS)
    heuristic_profile_max_results: Annotated[
        int,
        meta_field(
            "简略画像条数",
            "每轮规划前最多提供几位已认识发送者的画像，范围 0–5，0 关闭。",
            "memory",
            effect="live",
            order=225,
        ),
    ] = Field(default=2, ge=0, le=5)
    heuristic_profile_chars: Annotated[
        int,
        meta_field(
            "简略画像字数",
            "每位发送者的简略画像字数上限，范围 40–300。",
            "memory",
            effect="live",
            order=227,
        ),
    ] = Field(default=120, ge=40, le=300)
    # 规划器的 query_memory 不传 limit 时的条数（D118）。
    query_default_limit: Annotated[
        int,
        meta_field(
            "查询工具默认条数",
            "规划器查询记忆时没有指定条数，就使用这个默认条数，范围 1–20。",
            "memory",
            effect="live",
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
            effect="live",
            order=229,
        ),
    ] = Field(default=4000, ge=100, le=20000)
    index_batch: Annotated[
        int,
        meta_field(
            "长期记忆索引批量条数",
            "每次最多增量写入多少条长期记忆。",
            "memory",
            effect="live",
            order=231,
        ),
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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
            order=236,
        ),
    ] = True
    reinforcement_max_half_life_days: Annotated[
        float,
        meta_field(
            "强化后最长半衰期（天）",
            "每想起一次，半衰期增加基础时长的一半，最多延长到这里设定的天数。",
            "memory",
            effect="live",
            order=237,
            depends_on="memory.reinforcement_enabled",
        ),
    ] = Field(default=180.0, ge=30.0, le=730.0)
    auto_correction_enabled: Annotated[bool, FILE_ONLY_FIELD] = True

    @model_validator(mode="after")
    def ordered_image_thresholds(self) -> Self:
        """Keep the three inclusive retrieval tiers distinct on edit and reset."""
        if (
            not self.image_similarity_explicit
            < self.image_similarity_context
            < self.image_similarity_high
        ):
            raise ValueError("相似图最低分须依次升高：明确查找 < 需佐证 < 高度相似。")
        return self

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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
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
            effect="live",
            order=239,
        ),
    ] = False
    expression_rerank_min_score: Annotated[
        float,
        meta_field(
            "重排序最低相关度分数",
            "纯重排序直接选表达时，低于该分数的候选会被过滤，全不达标则本轮不注入表达；按所用重排序模型分值区间调整。",
            "language",
            effect="live",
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
            effect="live",
            order=240,
        ),
    ] = Field(default=22, ge=0, le=23)
    max_input_chars: Annotated[
        int,
        meta_field(
            "经历字数上限", "写日记时最多参考多少字符的经历。", "diary", effect="live", order=241
        ),
    ] = Field(default=6000, ge=1000, le=50000)
    max_chars: Annotated[
        int,
        meta_field("日记字数上限", "单篇日记最多保留多少字符。", "diary", effect="live", order=242),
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
            "材料字数上限",
            "提出建议前最多参考多少字符的材料。",
            "persona_growth",
            effect="live",
            order=244,
        ),
    ] = Field(default=6000, ge=1000, le=50000)
    layer_cooldown_days: Annotated[
        int,
        meta_field(
            "同层调整间隔（天）",
            "同一层人设两次调整至少相隔多少天。",
            "persona_growth",
            effect="live",
            order=245,
        ),
    ] = Field(default=7, ge=1, le=365)
    min_similarity: Annotated[
        float,
        meta_field(
            "新旧相似度下限",
            "新内容和原内容至少要有多相似才允许采用。",
            "persona_growth",
            effect="live",
            order=246,
        ),
    ] = Field(default=0.7, ge=0.3, le=0.99)
    max_chars_from_empty: Annotated[
        int,
        meta_field(
            "空层首写字数上限",
            "首次填写空白人设层时最多可以写多少字符。",
            "persona_growth",
            effect="live",
            order=247,
        ),
    ] = Field(default=200, ge=20, le=1000)
    max_layer_chars: Annotated[
        int,
        meta_field(
            "单层字数上限",
            "一层人设最多可以保留多少字符。",
            "persona_growth",
            effect="live",
            order=248,
        ),
    ] = Field(default=1000, ge=100, le=5000)

    check_immutable_conflict: Annotated[bool, FILE_ONLY_FIELD] = True
    include_diary: Annotated[bool, FILE_ONLY_FIELD] = False
    include_reflection: Annotated[
        bool,
        meta_field(
            "人设回顾参考反思",
            "只将有效的自主反思作为背景。改变仍需独立的原始经历和审查。",
            "persona_growth",
            effect="live",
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
