"""用只读身份和具名占位符构造器官预览（D90）。"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime

from aureus.actions.web import WebPage
from aureus.attention import build_working_memory_summary_request
from aureus.attention.experience import SummaryText
from aureus.attention.focus_memory import FocusContext, build_focus_select_request
from aureus.common import AttentionDriftConfig, JudgeConfig
from aureus.common.language_prompts import (
    LANGUAGE_EXPRESSION_ITEM,
    LANGUAGE_JARGON_ITEM,
    LANGUAGE_TEMPLATES,
    language_reference_block,
)
from aureus.heartbeat.body_summary import ROLEPLAY_NOTE
from aureus.heartbeat.chat_plugins import MemeMatch
from aureus.heartbeat.context import (
    PlanReview,
    PlanSections,
    ReplyIntent,
    ReplyReferences,
    ReplyWorkingContext,
    SystemReadings,
    build_attention_drift_block,
    build_contact_context,
    build_diary_prompt,
    build_exploration_prompt,
    build_identity_context,
    build_initiative_plan_prompt,
    build_initiative_reply_prompt,
    build_judgment_instruction,
    build_plan_prompt,
    build_plan_static_instructions,
    build_reply_request,
    build_system_context,
    replyer_system_context,
    round_context_notices,
)
from aureus.heartbeat.context_templates import CONTEXT_TEMPLATES
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.emoji_recognition import EMOJI_GROUPED_TAGS, build_emoji_analysis_request
from aureus.heartbeat.emoji_selection import build_text_selection_request
from aureus.heartbeat.emoji_visual_selection import build_visual_selection_request
from aureus.heartbeat.fact_deduplication import COMPARISON_PROMPT
from aureus.heartbeat.inbox_media import build_image_description_request
from aureus.heartbeat.language_requests import (
    build_comparison,
    build_content_only,
    build_expression_quality,
    build_extraction,
    build_with_context,
)
from aureus.heartbeat.meme_lookup import MemeObservation, MemeQuery, render_memes
from aureus.heartbeat.memory_consolidation import (
    EXTRACTION_FORMAT,
    EXTRACTION_PROMPT,
    build_extraction_prompt,
)
from aureus.heartbeat.people_context import PEOPLE_CONTEXT_TEMPLATE
from aureus.heartbeat.person_fact_writeback import build_person_prompt
from aureus.heartbeat.persona_growth import REVIEW_TEMPLATES, build_prompt
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools
from aureus.heartbeat.recall import (
    HEURISTIC_MEMORY_REFERENCE_MARKER,
    REPLYER_MEMORY_REFERENCE_MARKER,
    recall_reference,
)
from aureus.heartbeat.recall_impressions import IMPRESSION_PROMPT
from aureus.identity import Identity
from aureus.memory import LanguageKind
from aureus.memory.conversation_episodes import build_episode_prompt
from aureus.memory.meme_wiki import MemeEntry
from aureus.organs import (
    EMPTY_SYSTEM_MESSAGE,
    ModelPreference,
    OrganRequest,
    PromptTemplate,
    join_prompt,
    prompt_template_keys,
)
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

_CONVERSATION_TASKS = {"plan", "reply", "initiative_plan", "initiative_reply"}
_HISTORY = "〔聊天历史〕"
_INPUT = "〔当前消息〕"
_NUMBERED_INPUT = "记录序号 〔当前消息记录号〕 " + _INPUT
_LENGTH = "〔回复长度〕"
_INTENT = "〔规划意图〕"
_PLAN_REASON = "〔规划理由〕"
_REVIEW_SENTINEL = "reply_review_0123456789abcdef0123456789abcdef"
_CONDITIONAL = {
    "plan": (
        "开启来信情绪判断且精力允许时，规划器在行动建议中一并返回判断。"
        "按需附加黑话、表达意图、日程、兴趣及召回。再审时附回复器的理由。"
    ),
    "reply": "自动召回的事实只取本轮已发给规划器且与对象和话题相关的完整条目。"
    "规划后附回复意图和再审协议，标记每次更新。",
    "language_learning": "收到合格的新样本后，在回复任务空闲时学习。",
    "expression_quality": "开启独立质检后，每批最多单独检查 10 个表达；只附一组情境与说法。",
    "memory_consolidation": (
        "空闲时，获准的同会话消息满一批或静默 1 小时后，可由已启用的总结器官提取。"
        "白天按配置的最短间隔整理，夜间不受此限制。"
    ),
    "fact_deduplication": "启用语义去重且处于空闲时，仅比较归属和时间相符、有疑义的事实。",
    "conversation_episodes": "启用会话事件整理后，空闲时把时间和参与者相关的已核验记录归入事件。",
    "person_fact_writeback": "首次确认送达后，空闲时从实际回复对象的本人陈述中提取事实。",
    "memory_recall_impression": "在可选额度和精力允许时，后台生成的聊天印象只用于搜索。",
    "working_memory_summary": "由 utils 将各来源的短期记忆压缩成一条滚动摘要。",
    "initiative_plan": "有历史时附对话，没有历史时显示首次联系提示。",
    "initiative_reply": "仅在主动规划决定开口时使用；无长度设置时使用短回复。",
    "image_description": "实际请求会附上来信图片；预览不读取或发送图片。",
    "emoji_static": "仅用于 QQ 标记的静态表情；预览不读取或发送图片。",
    "emoji_gif": "仅用于 QQ 标记的 GIF 表情，实际请求会附上抽帧拼图；预览不读取或发送图片。",
    "emoji": "需要按文字选择 QQ 表情时调用；预览仅显示合成对话与候选描述。",
    "emoji_visual_selection": "仅在显式开启并需要选择 QQ 表情时调用；预览不读取或发送图片。",
}


@dataclass(frozen=True)
class PromptScene:
    """一个可能发给指定器官的场景及其预览请求。"""

    key: str
    task: str
    label: str
    request: OrganRequest
    image_label: str | None = None

    @property
    def note(self) -> str:
        """说明此调用场景的条件。"""
        if self.task in _CONVERSATION_TASKS or self.task in {"diary", "persona_review"}:
            source = "本场景会带入当前身份或人设，聊天与经历使用示例。"
        elif self.image_label is not None:
            source = "图片以文字占位。"
        else:
            source = "本场景使用示例材料，不读取聊天记录。"
        return source + _CONDITIONAL.get(self.task, "")

    def template_keys(self) -> set[str]:
        """本场景用到的模板，包括空系统提示。"""
        keys = prompt_template_keys(
            self.request.prompt,
            self.request.system_context,
            self.request.system_suffix,
            *(content for _, content in self.request.preceding_messages),
        )
        if not self.request.system_context and not self.request.system_suffix:
            keys.add(EMPTY_SYSTEM_MESSAGE.key)
        return keys


def registered_templates() -> tuple[PromptTemplate, ...]:
    """汇总内置消息构造代码登记的模板。"""
    return (
        EMPTY_SYSTEM_MESSAGE,
        *CONTEXT_TEMPLATES,
        *REVIEW_TEMPLATES,
        *LANGUAGE_TEMPLATES,
        EXTRACTION_PROMPT,
        EXTRACTION_FORMAT,
        COMPARISON_PROMPT,
        IMPRESSION_PROMPT,
        PEOPLE_CONTEXT_TEMPLATE,
        HEURISTIC_MEMORY_REFERENCE_MARKER,
        REPLYER_MEMORY_REFERENCE_MARKER,
        EMOJI_GROUPED_TAGS,
    )


def build_prompt_scenes(
    organ: str,
    tasks: set[str],
    identity: Identity,
    now: datetime,
    *,
    roleplay: bool = False,
    meme_lookup: bool = False,
    judge: JudgeConfig | None = None,
    attention_drift: AttentionDriftConfig | None = None,
) -> list[PromptScene]:
    """按启动时的器官职责及代表性输入组合预览，不查询运行记录。"""
    user = identity.user.name
    scenes: list[PromptScene] = []
    drift_config = attention_drift or AttentionDriftConfig()

    def dynamic_context(*, rich: bool = False, contact: bool = False) -> tuple[str, ...]:
        # Keep volatile sample material in the same role as the live conversation (D434).
        dynamic = ["【当前时间】〔当前时间〕"]
        if rich:
            dynamic.extend(
                round_context_notices(
                    now,
                    Downtime(now, None, False, None),
                    UTC,
                    ["〔醒来前修改的人设层〕"],
                    ["〔刚修改的人设层〕"],
                    preview=True,
                )
            )
        if roleplay:
            dynamic.append(ROLEPLAY_NOTE)
        elif rich:
            dynamic.append("〔身体状态〕")
        if rich:
            dynamic.extend(["〔人际状态〕", "〔当前日程〕"])
            if not contact:
                dynamic.append("〔兴趣和最近收获〕")
        if rich:
            dynamic.extend(["〔当前心情〕", "〔激素状态和行为说明〕"])
        return tuple(dynamic)

    def add(
        task: str,
        variant: str,
        label: str,
        prompt: str | OrganRequest,
        system: str = "",
        *,
        contact: bool = False,
    ) -> None:
        if task not in tasks:
            return
        request = (
            prompt
            if isinstance(prompt, OrganRequest)
            else OrganRequest(organ, prompt, system_context=system)
        )
        if task in _CONVERSATION_TASKS:
            request = replace(
                request,
                system_suffix=build_contact_context(
                    identity, "〔联系人账号〕" if contact else None
                ),
            )
        scenes.append(PromptScene(variant, task, label, request))

    def sample(ident: int, actor: ActorType, text: str) -> TimelineRecord:
        return TimelineRecord(
            id=ident,
            timestamp=now,
            actor_type=actor,
            actor_id="〔发言者〕" if actor is not ActorType.ME else "",
            event_type="message",
            content=text,
            visibility=VisibilityScope.GROUP,
        )

    def system() -> str:
        return build_system_context(
            identity,
            now,
            None,
            readings=SystemReadings(body_state=ROLEPLAY_NOTE if roleplay else ""),
            preview=True,
        )

    if tasks & _CONVERSATION_TASKS:
        planner_identity = build_identity_context(
            identity, now, UTC, include_contact=False, preview=True
        )
        replyer_identity = build_identity_context(
            identity, now, UTC, include_behavior_style=False, include_contact=False, preview=True
        )

        jargon = language_reference_block(
            [LANGUAGE_JARGON_ITEM.fill(text="〔习得黑话〕", detail="〔黑话释义〕")], jargon=True
        )
        expression = language_reference_block(
            [LANGUAGE_EXPRESSION_ITEM.fill(text="〔习得表达〕", detail="〔适用情景〕")],
            jargon=False,
        )
        people = PEOPLE_CONTEXT_TEMPLATE.fill(people_records="〔人物资料〕")
        automatic = recall_reference(
            "〔启发式记忆召回：查询词、命中数、时间、说话人和记录〕", heuristic=True
        )
        judge = judge or JudgeConfig()
        instruction = (
            build_judgment_instruction(
                judge.context_messages, judge.state_context_enabled and not roleplay
            )
            if judge.enabled
            else ""
        )

        def plan_system(options: PlannerToolOptions, *, judgment_instruction: str = "") -> str:
            instructions = build_plan_static_instructions(
                tools=planner_tools(options, slimming=True),
                options=options,
                judgment_instruction=judgment_instruction,
            )
            return join_prompt([planner_identity, instructions])

        show_meme = meme_lookup and not roleplay
        full_options = PlannerToolOptions(
            agenda=True, interests=True, recall=True, expressions=True, query_meme=show_meme
        )
        contact_options = PlannerToolOptions(agenda=True, recall=True)
        reference_options = PlannerToolOptions(recall=True, expressions=True)
        simple = dynamic_context()
        rich = dynamic_context(rich=True)
        stranger = dynamic_context(rich=True, contact=True)
        memory = FocusContext(
            "",
            [{"record_id": 1, "time": now.isoformat(), "speaker": user, "content": "〔精选消息〕"}],
            summary=SummaryText("〔滚动摘要〕", "〔自主反思〕", "ready", 1, now, 1),
        ).with_prefix(separator="\n", timezone=UTC)
        plan_material = PlanSections(jargon=jargon, heuristic_recall=automatic, state=simple)
        working = ReplyWorkingContext(state=simple)
        plan_review = PlanReview(judgment_instruction=instruction)
        plan_input = _NUMBERED_INPUT if instruction else _INPUT
        add(
            "plan",
            "plan",
            "回应规划",
            build_plan_prompt(
                [],
                plan_input,
                user,
                include_instructions=False,
                review=plan_review,
                material=PlanSections(state=simple),
            ),
            plan_system(PlannerToolOptions(), judgment_instruction=instruction),
        )
        add(
            "plan",
            "plan_review",
            "回应规划 · 回复再审",
            build_plan_prompt(
                _HISTORY,
                _INPUT,
                user,
                include_instructions=False,
                review=PlanReview(reason="〔再审理由〕"),
                material=PlanSections(state=simple),
            ),
            plan_system(PlannerToolOptions()),
        )
        add(
            "plan",
            "plan_context",
            "回应规划 · 含可选上下文",
            build_plan_prompt(
                _HISTORY,
                plan_input,
                user,
                include_instructions=False,
                options=full_options,
                review=plan_review,
                material=replace(plan_material, memory=memory, state=rich),
            ),
            plan_system(full_options, judgment_instruction=instruction),
        )
        add(
            "plan",
            "plan_contact",
            "回应规划 · 陌生联系人",
            build_plan_prompt(
                _HISTORY,
                plan_input,
                user,
                include_instructions=False,
                options=contact_options,
                material=PlanSections(state=stranger),
                review=plan_review,
            ),
            plan_system(contact_options, judgment_instruction=instruction),
            contact=True,
        )
        incoming = [sample(3, ActorType.PERSON, _INPUT)]
        reply_history = [
            sample(1, ActorType.PERSON, _HISTORY),
            sample(2, ActorType.ME, "〔先前的回复〕"),
        ]
        drift = build_attention_drift_block(drift_config)
        planned = ReplyIntent(
            text=_INTENT, plan_reason=_PLAN_REASON, review_sentinel=_REVIEW_SENTINEL
        )
        planned_references = ReplyReferences(
            recall=recall_reference("〔记忆召回：查询词、命中数、时间、说话人和记录〕"),
            expressions=expression,
            people_context=people,
        )
        memes = ()
        if show_meme:
            sample_entry = MemeEntry("星轨饼", "虚构的庆功点心", "示例词典")
            memes = render_memes(
                (MemeObservation(MemeQuery("星轨饼", 3), "hit", MemeMatch(sample_entry, "wiki")),)
            )
        add(
            "reply",
            "reply",
            "回复 · 基础布局",
            build_reply_request(
                organ,
                [],
                incoming,
                user,
                UTC,
                system_context=replyer_identity,
                attention_drift=drift,
                working=working,
            ),
        )
        add(
            "reply",
            "reply_context",
            "回复 · 含上下文",
            build_reply_request(
                organ,
                reply_history,
                incoming,
                user,
                UTC,
                system_context=replyer_identity,
                attention_drift=drift,
                working=ReplyWorkingContext(memory=memory, state=rich),
                intent=ReplyIntent(length=_LENGTH),
                references=ReplyReferences(
                    meme_guidance=show_meme,
                    memes=memes,
                    recall=recall_reference(
                        "〔已发给规划器并经核验的相关事实：时间、说话人和来源〕",
                        heuristic=True,
                    ),
                    jargon=jargon,
                    expressions=expression,
                    people_context=people,
                ),
            ),
        )
        add(
            "reply",
            "reply_planned",
            "规划后回复 · 含记忆召回",
            build_reply_request(
                organ,
                reply_history,
                incoming,
                user,
                UTC,
                system_context=replyer_identity,
                attention_drift=drift,
                working=replace(working, state=rich),
                intent=replace(planned, length=_LENGTH),
                references=planned_references,
                with_splits=True,
            ),
        )
        add(
            "reply",
            "reply_contact",
            "规划后回复 · 陌生联系人",
            build_reply_request(
                organ,
                reply_history,
                incoming,
                user,
                UTC,
                system_context=replyer_identity,
                attention_drift=drift,
                working=replace(working, state=stranger),
                intent=planned,
                with_splits=True,
            ),
            contact=True,
        )
        add(
            "plan",
            "plan_references",
            "回应规划 · 含习得语言及启发式记忆",
            build_plan_prompt(
                [],
                plan_input,
                user,
                include_instructions=False,
                options=reference_options,
                review=plan_review,
                material=plan_material,
            ),
            plan_system(reference_options, judgment_instruction=instruction),
        )
        add(
            "reply",
            "reply_references",
            "规划后回复 · 含人际、记忆及习得表达",
            build_reply_request(
                organ,
                reply_history,
                incoming,
                user,
                UTC,
                system_context=replyer_identity,
                attention_drift=drift,
                working=working,
                intent=replace(planned, length=_LENGTH),
                references=planned_references,
                with_splits=True,
            ),
        )
        add(
            "initiative_plan",
            "initiative_plan",
            "主动规划",
            build_initiative_plan_prompt(
                _HISTORY,
                user,
                ["〔主动联系原因〕"],
                material=PlanSections(memory=memory, state=rich),
            ),
            planner_identity,
        )
        add(
            "initiative_plan",
            "initiative_first",
            "主动规划 · 无历史",
            build_initiative_plan_prompt(
                [], user, ["〔主动联系原因〕"], material=PlanSections(state=simple)
            ),
            planner_identity,
        )
        add(
            "initiative_reply",
            "initiative_reply",
            "主动发言",
            build_initiative_reply_prompt(
                _HISTORY,
                user,
                intent=_INTENT,
                length=_LENGTH,
                with_splits=True,
                material=PlanSections(memory=memory, state=rich, trigger="〔主动联系触发原因〕"),
            ),
            replyer_system_context(replyer_identity, drift_config),
        )
        add(
            "initiative_reply",
            "initiative_reply_first",
            "主动发言 · 无历史",
            build_initiative_reply_prompt(
                [],
                user,
                intent=_INTENT,
                with_splits=True,
                material=PlanSections(state=simple, trigger="〔主动联系触发原因〕"),
            ),
            replyer_system_context(replyer_identity, drift_config),
        )
    if "exploration_summary" in tasks:
        prompt, background = build_exploration_prompt(
            "〔探索主题〕", WebPage("〔网页地址〕", "〔网页标题〕", "〔网页正文〕", False)
        )
        add("exploration_summary", "exploration", "探索总结", prompt, background)
    if "diary" in tasks:
        add(
            "diary",
            "diary",
            "日记",
            build_diary_prompt("〔当天经历〕", "〔日记字数上限〕"),
            system(),
        )
    if "persona_review" in tasks:
        add(
            "persona_review",
            "persona_review",
            "人设回顾",
            build_prompt("〔可引用经历〕", identity),
            system(),
        )
    language_sample = ("〔新入站样本文本〕",)
    for label, request in (
        ("增量学习 · 表达抽取", build_extraction(organ, LanguageKind.EXPRESSION, language_sample)),
        ("增量学习 · 黑话抽取", build_extraction(organ, LanguageKind.JARGON, language_sample)),
        (
            "黑话释义 · 根据上下文",
            build_with_context(organ, "〔词条〕", ("〔会话证据〕",), "〔上次释义〕"),
        ),
        ("黑话释义 · 仅词条", build_content_only(organ, "〔词条〕")),
        ("黑话释义 · 比较", build_comparison(organ, "〔根据上下文的释义〕", "〔仅词条的释义〕")),
    ):
        add("language_learning", str(request.context["task"]), label, request)
    add(
        "expression_quality",
        "expression_quality",
        "表达方式 · 独立质检",
        build_expression_quality(organ, "〔使用情境〕", "〔候选说法〕"),
    )
    add(
        "memory_consolidation",
        "memory_consolidation",
        "长期记忆增量总结",
        build_extraction_prompt("〔合成会话窗口、历史摘要和图片目录 JSON〕"),
        "",
    )
    add(
        "person_fact_writeback",
        "person_fact_writeback",
        "回复后提取人物事实",
        build_person_prompt("〔合成目标消息、邻近上下文和图片目录 JSON〕"),
        "",
    )
    add(
        "conversation_episodes",
        "conversation_episodes",
        "整理会话事件",
        build_episode_prompt("〔合成消息编号、匿名参与者与时间段 JSON〕"),
    )
    add(
        "fact_deduplication",
        "fact_deduplication",
        "会话事实语义去重",
        COMPARISON_PROMPT.fill(payload="〔合成事实及其可比较的候选 JSON〕"),
    )
    add(
        "memory_recall_impression",
        "memory_recall_impression",
        "生成聊天印象",
        IMPRESSION_PROMPT.fill(material="〔合成会话近期发言、时间和引用 JSON〕"),
    )
    if "working_memory_summary" in tasks:
        add(
            "working_memory_summary",
            "working_memory_summary",
            "工作记忆摘要",
            build_working_memory_summary_request(
                "〔上一条滚动摘要〕",
                [
                    sample(1, ActorType.USER, "〔第一条新增经历〕"),
                    sample(2, ActorType.PERSON, "〔第二条新增经历〕"),
                ],
                ModelPreference.PREFERRED,
            ),
        )
    if "working_memory_focus" in tasks:
        add(
            "working_memory_focus",
            "working_memory_focus",
            "FOCUS 当前页精选工作记忆",
            build_focus_select_request(
                [sample(1, ActorType.PERSON, "〔当前页的一条消息〕")],
                "用户",
                None,
                ModelPreference.PREFERRED,
            ),
            "",
        )
    if "image_description" in tasks:
        scenes.extend(
            [
                PromptScene(
                    "image_description",
                    "image_description",
                    "普通图片描述",
                    build_image_description_request(),
                    image_label="〔来信图片〕",
                ),
                PromptScene(
                    "emoji_static",
                    "emoji_static",
                    "静态 QQ 表情识别",
                    build_emoji_analysis_request("STATIC"),
                    image_label="〔静态表情〕",
                ),
                PromptScene(
                    "emoji_gif",
                    "emoji_gif",
                    "GIF QQ 表情识别",
                    build_emoji_analysis_request("GIF"),
                    image_label="〔GIF 表情拼图〕",
                ),
            ]
        )
    if "emoji" in tasks:
        add(
            "emoji",
            "emoji",
            "QQ 表情文字选择",
            build_text_selection_request(
                organ, _HISTORY, "〔表情情绪意图〕", ("〔候选表情描述一〕", "〔候选表情描述二〕")
            ),
        )
    if "emoji_visual_selection" in tasks:
        scenes.append(
            PromptScene(
                "emoji_visual_selection",
                "emoji_visual_selection",
                "QQ 表情视觉选择",
                build_visual_selection_request(_HISTORY, "〔表情情绪意图〕", 3),
                image_label="〔候选表情拼图〕",
            )
        )
    return scenes or [
        PromptScene("custom", "custom", "通用请求", OrganRequest(organ, "〔调用方提示词〕"))
    ]


def catalog_template_keys(organ: str, tasks: set[str]) -> set[str]:
    """在完整模拟身份下盘点每个器官可能使用的模板。"""
    identity = Identity.model_validate(
        {
            "facts": {
                "name": "模拟身份",
                "birthday": "2000-01-01",
                "gender": "模拟",
                "alias_names": ["模拟昵称"],
            },
            "user": {"name": "模拟用户"},
            "persona": {
                "immutable": "甲",
                "mutable": "乙",
                "behavior_style": "丙",
                "expression_style": "丁",
            },
        }
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    keys = set().union(
        *(scene.template_keys() for scene in build_prompt_scenes(organ, tasks, identity, now))
    )
    if "identity_age" in keys:
        keys.add("identity_birthday")
    return keys
