"""器官页的结构图。None 端点代表核心，以免与旧配置里的器官名冲突。"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass

from aureus.common.config import RuntimeConfig


@dataclass(frozen=True)
class OrganDefinition:
    """核心与该器官交换的内容，以及经核心衔接的后续步骤。"""

    request: str
    response: str
    next_steps: tuple[tuple[str, str], ...] = ()


# 登记新器官时在同一处说明职责和后续步骤。所有器官都遵循请求 / 建议协议。
ORGAN_DEFINITIONS = {
    "replyer": OrganDefinition("生成回复", "返回回复文本"),
    "planner": OrganDefinition(
        "规划行动并按需判断来信情绪",
        "返回行动建议和可选的情绪判断",
        (("replyer", "核心采纳发言计划后传递回复意图"),),
    ),
    "judge": OrganDefinition("核验会话注意事项、人设修改或表达质量", "返回核验建议"),
    "summarizer": OrganDefinition("提交待整理的材料", "返回整理结果"),
    "memory": OrganDefinition("提取有原文依据的事实与偏好", "返回候选记忆"),
    "utils": OrganDefinition("压缩工作记忆，在专职器官未配置时整理材料", "返回摘要或整理建议"),
    "focus": OrganDefinition("筛选当前页值得保留的消息", "返回值得记住的消息编号与理由"),
    "fast_model": OrganDefinition("为表达候选终选并概括聊天话题", "返回终选建议或聊天印象"),
    "emoji": OrganDefinition("按 QQ 对话和情绪挑选表情", "返回单个候选编号"),
    "vlm": OrganDefinition("理解 QQ 来信中的图片", "返回图片描述"),
    "voice": OrganDefinition("转写 QQ 来信中的语音", "返回转写文本"),
    "text_embedding": OrganDefinition("向量化记忆与检索词", "返回文本向量"),
    "image_embedding": OrganDefinition("向量化入站图片", "返回图片向量"),
    "reranker": OrganDefinition(
        "为表达和长期记忆候选重排相关性",
        "返回候选下标与分数",
        (("fast_model", "核心将重排后的表达候选交给快速模型终选"),),
    ),
}
BUILTIN_ORGANS = tuple(ORGAN_DEFINITIONS)
_FALLBACK_ORGANS = {
    "judge": "fast_model",
    "exploration_summary": "utils",
    "diary": "utils",
    "persona_review": "utils",
    "language_learning": "utils",
    "learn_style": "utils",
    "learn_jargon": "utils",
    "jargon_inference_with_context": "utils",
    "jargon_inference_content_only": "utils",
    "jargon_compare_inference": "utils",
}


def resolve_task_organ(primary: str, task: object, available: Collection[str]) -> str:
    """按模型配置选器官，保留专职绑定和旧版记忆整理的默认路线。"""
    if (
        task in ("memory_consolidation", "fact_deduplication", "conversation_episodes")
        and "memory" in available
    ):
        return "memory"
    if task == "emoji" and "emoji" in available:
        return "emoji"
    if task == "working_memory_focus":
        return next(
            (name for name in (primary, "fast_model", "utils") if name in available), primary
        )
    if primary not in available and isinstance(task, str):
        fallback = _FALLBACK_ORGANS.get(task)
        if fallback is not None and fallback in available:
            return fallback
    return primary


def organ_tasks(runtime: RuntimeConfig, available: Collection[str] = ()) -> dict[str, str]:
    """从启动配置取得各调用任务实际交给哪个器官。"""
    tasks = {
        "plan": runtime.heartbeat.plan_organ,
        "initiative_plan": runtime.heartbeat.plan_organ,
        "reply": runtime.heartbeat.reply_organ,
        "initiative_reply": runtime.heartbeat.reply_organ,
        "exploration_summary": runtime.exploration.organ,
        "diary": runtime.diary.organ,
        "persona_review": runtime.persona_growth.organ,
        "language_learning": runtime.language.organ,
        # 向量召回后由快速模型从候选里挑 0–5 条表达（D119）。
        "expression_selection": "fast_model",
        "memory_recall_impression": "fast_model",
        "rerank": "reranker",
        "memory_consolidation": "summarizer",
        "conversation_episodes": "summarizer",
        "fact_deduplication": "summarizer",
        "person_fact_writeback": "utils",
        "working_memory_summary": "utils",
        "working_memory_focus": "focus",
        "image_description": "vlm",
    }
    if runtime.heartbeat.nightly_reflection_enabled:
        tasks["nightly_reflection"] = "summarizer"
    if runtime.language.expression_quality_enabled and runtime.language.expression_quality_organ:
        tasks["expression_quality"] = runtime.language.expression_quality_organ
    if runtime.heartbeat.qq_emoji_selection_enabled:
        if runtime.heartbeat.qq_emoji_visual_enabled:
            tasks["emoji_visual_selection"] = "vlm"
        else:
            tasks["emoji"] = runtime.heartbeat.reply_organ
    return {task: resolve_task_organ(primary, task, available) for task, primary in tasks.items()}


def organ_connections(
    names: Iterable[str], runtime: RuntimeConfig, available: Collection[str] = ()
) -> list[dict[str, str | None]]:
    """由本次运行的职责分配生成布线；流程是可能执行的路径，分支取决于当次心跳。"""
    tasks = organ_tasks(runtime, available)
    routes: dict[str, tuple[str, ...]] = {role: (role,) for role in ORGAN_DEFINITIONS}
    routes.update(
        {
            "planner": (tasks["plan"],),
            "replyer": (tasks["reply"],),
            "summarizer": tuple(
                dict.fromkeys(
                    tasks[key]
                    for key in (
                        "exploration_summary",
                        "diary",
                        "persona_review",
                        "language_learning",
                    )
                )
            ),
            "focus": (tasks["working_memory_focus"],),
        }
    )
    endpoints = dict.fromkeys((*ORGAN_DEFINITIONS, *names))
    links: list[dict[str, str | None]] = []
    for name in endpoints:
        jobs = [
            definition for role, definition in ORGAN_DEFINITIONS.items() if name in routes[role]
        ]
        request = "、".join(job.request for job in jobs) or "通过器官总线派发请求"
        response = "、".join(job.response for job in jobs) or "返回器官建议"
        links.append({"source": None, "target": name, "kind": "call", "label": request})
        links.append({"source": name, "target": None, "kind": "return", "label": response})
    # 同一个器官可承担多个职责，把同向且同端点的工作流说明合在一根线上。
    relays: dict[tuple[str, str], list[str]] = {}
    for role, definition in ORGAN_DEFINITIONS.items():
        for successor, label in definition.next_steps:
            for source in routes[role]:
                for target in routes[successor]:
                    if source in endpoints and target in endpoints:
                        relays.setdefault((source, target), []).append(label)
    for (source, target), labels in relays.items():
        links.append(
            {"source": source, "target": target, "kind": "relay", "label": "；".join(labels)}
        )
    return links
