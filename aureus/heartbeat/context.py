"""给器官的上下文：身份、人设、现在几点、醒来信息、最近的对话（D41 第 8 条）。

给大模型的是事实，不是表演指令（04 号文档第 6 节）。人设按 03 号文档“身份”一节的注入规则放：
规划器和合并成一次的调用放四层，回复器不放行为风格（D59）。这里只拼文字，不读写任何状态。

规划和回复的部分指令取自 MaiBot 1.3.15（GPL-3.0），原文和本地差异见 THIRD_PARTY.md。
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from typing import Literal

from aureus.actions.web import WebPage
from aureus.agenda import Finding, Interest
from aureus.attention.focus_memory import SHARED_MEMORY_NOTE
from aureus.common import AttentionDriftConfig
from aureus.common.language_prompts import LANGUAGE_PLANNER_EXPRESSION_INTENT
from aureus.common.time_format import format_local_time
from aureus.heartbeat import context_templates as templates
from aureus.heartbeat.dialogue_format import (
    DialoguePage,
    DialogueText,
    _dialogue_line,
    _dialogue_lines,
    _one_line,
)
from aureus.heartbeat.downtime import Downtime
from aureus.heartbeat.image_tool_handles import image_label
from aureus.heartbeat.inbox_projection import reply_handle
from aureus.heartbeat.interaction_context import (
    interaction_material,
    interaction_page,
    interaction_prompt,
    interaction_task,
)
from aureus.heartbeat.meme_lookup import MEME_GUIDANCE
from aureus.heartbeat.planner_session_notes import note_evidence_ref
from aureus.heartbeat.planner_slimming import estimate_tokens, trim_history
from aureus.heartbeat.planner_tools import PlannerTool, PlannerToolOptions, planner_tools
from aureus.heartbeat.planning import ReplyLength
from aureus.identity import Identity
from aureus.organs import OrganRequest, join_prompt
from aureus.timeline import ActorType, TimelineRecord

# 人设后三层的标题；不变人格单独处理，因为它必填。
_OPTIONAL_PERSONA_LAYERS = (
    ("可变人格", "mutable"),
    ("行为风格", "behavior_style"),
    ("表达风格", "expression_style"),
)
# 行为风格管“什么时候开口、怎么回应”，只给做决定的器官；回复器只管把话写出来（09 号文档）。
_BEHAVIOR_STYLE_FIELD = "behavior_style"


def build_attention_drift_block(config: AttentionDriftConfig) -> str:
    """仅按配置生成固定的回复风格提示词，不读取聊天或运行状态。"""
    if not config.enabled:
        return ""
    return templates.ATTENTION_DRIFT.fill(
        drift_rule=templates.DRIFT_LEVEL_RULES[config.drift_level],
        anchor_rule=templates.ANCHOR_POLICY_RULES[config.anchor_policy],
        reaction_rule=templates.REACTION_STYLE_RULES[config.reaction_style],
    )


def replyer_system_context(system_context: str, config: AttentionDriftConfig) -> str:
    """实际回复与预览共用的回复器系统上下文尾部组装。"""
    block = build_attention_drift_block(config)
    return join_prompt([part for part in (system_context, block) if part])


def age_on(birthday: str, today: date) -> int | None:
    """按生日算出今天几岁。

    Args:
        birthday: identity.toml 里的出生日期，YYYY-MM-DD。
        today: 今天（本地日期）。

    Returns:
        周岁；生日写得不对、或者在今天之后时返回 None，不去猜。
    """
    try:
        born = date.fromisoformat(birthday.strip())
    except ValueError:
        return None
    if born > today:
        return None
    had_birthday_this_year = (today.month, today.day) >= (born.month, born.day)
    return today.year - born.year - (0 if had_birthday_this_year else 1)


def describe_aliases(name: str, alias_names: Sequence[str]) -> str:
    """把昵称写成一句话；没有昵称时返回空字符串。

    去掉首尾空白、空的、和名字相同的、重复的，保留用户填写的顺序：
    昵称是用户手填的，多一个空格或重复一遍不该让提示词里出现怪字。

    Args:
        name: 它的名字。
        alias_names: identity.toml 里的昵称列表。

    Returns:
        比如“大家也叫我“阿绿”、“绿宝”，这些都是在叫我。”
    """
    seen = {name.strip()}
    aliases: list[str] = []
    for alias in alias_names:
        cleaned = alias.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            aliases.append(cleaned)
    if not aliases:
        return ""
    quoted = "、".join(f"“{alias}”" for alias in aliases)
    return templates.ALIASES.fill(aliases=quoted)


@dataclass(frozen=True, kw_only=True)
class SystemReadings:
    """Optional body and social readings in system prompt order."""

    body_state: str = ""
    hormone_state: str = ""
    affinity_state: str = ""
    mood_state: str = ""
    agenda_state: str = ""
    initiative_note: str = ""
    interests_state: str = ""


def build_system_context(
    identity: Identity,
    now: datetime,
    downtime: Downtime | None,
    timezone: tzinfo | None = None,
    *,
    readings: SystemReadings = SystemReadings(),
    include_behavior_style: bool = True,
    contact_account: str | None = None,
    identity_changes: Sequence[str] = (),
    identity_changes_live: Sequence[str] = (),
    preview: bool = False,
) -> str:
    """拼出放在系统提示词最前面的背景。

    Args:
        identity: 身份事实和四层人设。
        now: 现在（从时钟取）。
        downtime: 这次醒来前停了多久；还没醒来时传 None。
        timezone: 显示用的时区；不给就用这台电脑设置的时区。
        readings: Empty readings are omitted. Supplied fragments retain their identity.
        include_behavior_style: 放不放行为风格；给回复器时传 False（D59）。
        contact_account: 对方不是用户时，对方的“通道:账号”；None 表示对方是用户（D61）。
        identity_changes: 这次醒来前用户改了哪几层设定的中文名；空的表示没改，或者开关关着（D62）。
        identity_changes_live: 运行中用户刚改了哪几层设定的中文名（网页设置页，D63 第 4 条）；
            空的表示没改，或者开关关着。
        preview: 用具名占位符替代时钟、年龄和停机摘要。

    Returns:
        几段中文，段与段之间空一行。
    """
    sections = [
        build_identity_context(
            identity,
            now,
            timezone,
            include_behavior_style=include_behavior_style,
            contact_account=contact_account,
            preview=preview,
        ),
        templates.TIME.fill(time="〔当前时间〕" if preview else format_local_time(now, timezone)),
        *round_context_notices(
            now, downtime, timezone, identity_changes, identity_changes_live, preview=preview
        ),
    ]
    states = (
        readings.body_state,
        readings.hormone_state,
        readings.affinity_state,
        readings.mood_state,
        readings.agenda_state,
        readings.initiative_note,
        readings.interests_state,
    )
    return join_prompt([*sections, *(state for state in states if state)])


def round_context_notices(
    now: datetime,
    downtime: Downtime | None,
    timezone: tzinfo | None,
    identity_changes: Sequence[str],
    identity_changes_live: Sequence[str],
    *,
    preview: bool = False,
) -> list[str]:
    """按原模板生成醒来与设定变化通知，由调用方安排在动态上下文。"""
    sections: list[str] = []
    if downtime is not None:
        woke_at = "〔醒来时间〕" if preview else format_local_time(downtime.woke_at, timezone)
        sections.append(
            templates.WAKE.fill(
                woke_at=woke_at,
                downtime="〔停机摘要〕" if preview else downtime.describe(timezone),
            )
        )
    if identity_changes:
        sections.append(templates.CHANGES.fill(layers="、".join(identity_changes)))
    if identity_changes_live:
        sections.append(templates.LIVE_CHANGES.fill(layers="、".join(identity_changes_live)))
    return sections


def build_contact_context(identity: Identity, contact_account: str | None = None) -> str:
    """Build the non-owner safety notice when speaking with a non-owner contact (D61, D434)."""
    if contact_account is None:
        return ""
    return templates.CONTACT_NOTICE.fill(account=contact_account)


def build_identity_context(
    identity: Identity,
    now: datetime,
    timezone: tzinfo | None,
    *,
    include_behavior_style: bool = True,
    contact_account: str | None = None,
    include_contact: bool = True,
    preview: bool = False,
) -> str:
    """组装可缓存的身份与人设背景；发言人说明放在人设之后以保持前缀稳定（D434）。"""
    facts = identity.facts
    profile: list[str] = [templates.NAME.fill(name=facts.name)]
    aliases = describe_aliases(facts.name, facts.alias_names)
    if aliases:
        profile.append(aliases)
    if facts.gender.strip():
        profile.append(templates.GENDER.fill(gender=facts.gender.strip()))
    age = age_on(facts.birthday, now.astimezone(timezone).date())
    if age is None:
        profile.append(templates.BIRTHDAY.fill(birthday=facts.birthday))
    else:
        profile.append(
            templates.AGE.fill(birthday=facts.birthday, age="〔当前年龄〕" if preview else str(age))
        )

    sections: list[str] = [
        join_prompt(
            [
                templates.SYSTEM_OPENING.fill(),
                templates.PERSONA_INTRO.fill(),
                join_prompt(profile, ""),
            ],
            "\n",
        ),
        templates.PERSONA.fill(layer="不变人格", text=identity.persona.immutable.strip()),
    ]
    for title, field_name in _OPTIONAL_PERSONA_LAYERS:
        if field_name == _BEHAVIOR_STYLE_FIELD and not include_behavior_style:
            continue
        text = str(getattr(identity.persona, field_name)).strip()
        if text:
            sections.append(templates.PERSONA.fill(layer=title, text=text))
    sections.append(SHARED_MEMORY_NOTE)
    if include_contact and (contact_text := build_contact_context(identity, contact_account)):
        sections.append(contact_text)

    return join_prompt(sections)


_DEFAULT_OPTIONS = PlannerToolOptions()


def build_plan_static_instructions(
    *,
    tools: tuple[PlannerTool, ...],
    options: PlannerToolOptions = _DEFAULT_OPTIONS,
    with_monologue: bool = True,
    subagent_guidance_text: str = "",
    judgment_instruction: str = "",
) -> str:
    """Assemble static Planner instructions placed in system_context for caching (D434)."""
    parts: list[str] = [
        templates.PLAN_TASK.fill(),
        templates.PLAN_INSTRUCTION.fill(),
        templates.PLAN_REPLY_MONOLOGUE.fill(),
    ]
    if with_monologue:
        parts.append(templates.PLAN_MONOLOGUE.fill())
    if subagent_guidance_text:
        parts.append(subagent_guidance_text)
    if options.query_meme:
        parts.append(MEME_GUIDANCE)
    parts.append(
        "当前可用工具：\n"
        + "\n".join(
            f"- {tool.name}" if tool.name == "query_meme" else f"- {tool.name}：{tool.description}"
            for tool in tools
        )
    )
    if options.expressions:
        parts.append(LANGUAGE_PLANNER_EXPRESSION_INTENT.fill())
    if options.agenda:
        parts.append(templates.PLAN_AGENDA_INSTRUCTION.fill())
    if options.interests:
        parts.append(templates.PLAN_INTERESTS.fill())
    if options.recall:
        parts.append(templates.PLAN_RECALL.fill())
        if options.image_recall:
            parts.append(
                "query_image_memory 只查经历。把图片记忆标记中的 m 或 h 编号和位置分别填入 "
                "message_id、component_path。关联记忆用返回的 memory_id，不猜编号或填文件路径。"
                "跨会话内容不得外传，旧图说明和相似度不能当成当前图片的事实。"
            )
    if judgment_instruction:
        parts.append(judgment_instruction)
    return join_prompt(parts)


def build_judgment_instruction(
    context_messages: int, state_context_enabled: bool, *, multiple_senders: bool = False
) -> str:
    """Constrain interpretation of the shared Planner context without repeating it."""
    return templates.PLAN_JUDGMENT.fill(
        target="多人来信只判断 target_record_id 对应的消息。" if multiple_senders else "",
        history=(
            f"仅可参考同一会话最近 {context_messages} 条历史理解语境。"
            if context_messages
            else "不参考历史。"
        ),
        state=(
            "自身状态仅供参考，不能推断对方情绪。" if state_context_enabled else "不参考自身状态。"
        ),
    )


def prompt_speakers(
    records: Sequence[TimelineRecord], robot_sender: Callable[[str, str], bool]
) -> list[TimelineRecord]:
    """只标注本轮提示词用的副本，原件不携带可变的机器人身份。"""
    return [
        record.model_copy(update={"metadata": {**record.metadata, "robot_sender": True}})
        if record.actor_type is ActorType.PERSON
        and record.event_type == "message"
        and isinstance(channel := record.metadata.get("channel"), str)
        and record.actor_id
        and robot_sender(channel, record.actor_id)
        else record
        for record in records
    ]


@dataclass(frozen=True, kw_only=True)
class ReplyWorkingContext:
    """Attach active context and supplemental captions to the corresponding scene."""

    memory: str = ""
    state: tuple[str, ...] = ()
    activity: tuple[str, ...] = ()
    supplement: str = ""
    trigger: str = "已决定回复当前对话。"
    task: str = "请按系统说明自然回复。"
    fresh: bool = True


@dataclass(frozen=True, kw_only=True)
class ReplyIntent:
    """Planner guidance and the optional marker for a private veto."""

    text: str = ""
    plan_reason: str = ""
    review_sentinel: str = ""
    length: ReplyLength | str | None = None


@dataclass(frozen=True, kw_only=True)
class ReplyReferences:
    """Selected evidence for the current speaker and reply."""

    recall: str = ""
    people_context: str = ""
    social: str = ""
    jargon: str = ""
    expressions: str = ""
    memes: tuple[str, ...] = ()
    meme_guidance: bool = False  # 是否可直接查词典与本轮是否已有词条相互独立。


def build_reply_request(
    organ_id: str,
    history: Sequence[TimelineRecord],
    new_messages: Sequence[TimelineRecord] | str,
    user_name: str,
    timezone: tzinfo | None = None,
    *,
    system_context: str,
    system_suffix: str = "",
    attention_drift: str | None = None,
    working: ReplyWorkingContext = ReplyWorkingContext(),
    intent: ReplyIntent = ReplyIntent(),
    references: ReplyReferences = ReplyReferences(),
    with_splits: bool = False,
) -> OrganRequest:
    """按角色发送已筛选的对话，静态协议前移到系统前缀，动态内容靠后（D434）。

    Args:
        organ_id: 负责发言的器官。
        history: 之前的对话，从早到晚。
        new_messages: 这次要回复的消息，或已渲染的伪 CLI 当前页。
        user_name: 怎么称呼用户。
        timezone: 显示用的时区；不给就用这台电脑设置的时区。
        system_context: 身份、人设及代码传入的静态系统资料。
        system_suffix: Per-speaker contact notice kept outside static cache prefix (D434).
        attention_drift: 注意力漂移风格；关闭时不附加。
        working: Stable summaries, volatile context and inner monologue.
        intent: Optional plan, reason, private review marker and length limit.
        references: 记忆、人物资料、黑话、表达、本轮词条及查询指引开关。
        with_splits: 是否让回复器标明分段边界及受保护的段（3.12）。

    Returns:
        回复器请求。

    Raises:
        ValueError: 没有要回复的消息。
    """
    viewport = new_messages if isinstance(new_messages, str) else None
    if not new_messages:
        raise ValueError("没有要回复的消息")
    if attention_drift is None:
        attention_drift = build_attention_drift_block(AttentionDriftConfig())
    dialogue: list[tuple[Literal["user", "assistant"], str]] = [
        (
            "assistant" if record.actor_type is ActorType.ME else "user",
            templates.HISTORY.fill(history=_dialogue_lines((record,), user_name, timezone)),
        )
        for record in (() if viewport else history)
    ]
    activity = list(working.activity)
    if intent.text:
        activity.append(templates.INTENT.fill(intent=_one_line(intent.text)))
    if intent.plan_reason:
        activity.append(templates.REPLY_PLAN_REASON.fill(reason=_one_line(intent.plan_reason)))
    material = interaction_material(
        memory=working.memory,
        memes=references.memes,
        recall=(
            references.recall,
            references.people_context,
            references.social,
            references.jargon,
            references.expressions,
        ),
        state=working.state,
        activity=activity,
    )
    if not isinstance(new_messages, str):
        for record in new_messages:
            body = _dialogue_lines((record,), user_name, timezone)
            dialogue.append(
                ("user", templates.NEW_MESSAGES.fill(messages=body) if working.fresh else body)
            )
        first_role, first = dialogue[0]
        if first_role == "user":
            dialogue[0] = (first_role, interaction_page(first))
        else:
            dialogue.insert(0, ("user", interaction_page("[页面内容]")))
    if material:
        dialogue.insert(0, ("user", material))
    parts: list[str] = [working.task]
    if intent.length is not None:
        parts.append(_length_text(intent.length))
    if intent.review_sentinel:
        parts.append(templates.REPLY_REVIEW_SENTINEL.fill(sentinel=intent.review_sentinel))

    system_parts = [
        part
        for part in (
            system_context,
            attention_drift,
            templates.REPLY_INSTRUCTION.fill(),
            MEME_GUIDANCE if references.meme_guidance else "",
            templates.REPLY_SPLITS.fill() if with_splits else "",
            templates.REPLY_REVIEW.fill() if intent.review_sentinel else "",
        )
        if part
    ]
    return OrganRequest(
        organ_id,
        join_prompt(
            [
                part
                for part in (
                    interaction_page(viewport) if viewport else "",
                    working.supplement,
                    interaction_task(working.trigger, join_prompt(parts)),
                )
                if part
            ]
        ),
        system_context=join_prompt(system_parts),
        system_suffix=system_suffix,
        preceding_messages=tuple(dialogue),
    )


@dataclass(frozen=True, kw_only=True)
class PlanSections:
    """Keep original evidence leaves for identity-based dispatch checks after fitting."""

    memory: str = ""
    social: str = ""
    brief: str = ""
    state: tuple[str, ...] = ()
    activity: tuple[str, ...] = ()
    guide: str = ""
    trigger: str = ""
    fresh: bool = True
    jargon: str = ""
    heuristic_recall: str = ""


@dataclass(frozen=True, kw_only=True)
class PlanReview:
    """Judgment guidance and any Replyer request for reconsideration."""

    judgment_instruction: str = ""
    reason: str = ""
    monologue: str = ""


def build_plan_prompt(
    history: Sequence[TimelineRecord] | str,
    new_messages: Sequence[TimelineRecord] | str,
    user_name: str,
    timezone: tzinfo | None = None,
    *,
    options: PlannerToolOptions = _DEFAULT_OPTIONS,
    material: PlanSections = PlanSections(),
    review: PlanReview = PlanReview(),
    tools: tuple[PlannerTool, ...] | None = None,
    target_record_ids: tuple[int, ...] = (),
    with_monologue: bool = True,
    context_max_tokens: int | None = None,
    include_instructions: bool = True,
) -> str:
    """拼出对话、规划要求和实际可用的工具（D103）。

    Args:
        history: 之前的对话，从早到晚。
        new_messages: 这次要回复的消息，从早到晚，至少一条。
        user_name: 怎么称呼用户。
        timezone: 显示用的时区；不给就用这台电脑设置的时区。
        options: Capability switches for the available tools and evidence labels.
        material: Typed memory, recall, state, activity, page controls and trigger (D500).
        review: Incoming judgment instructions and any prior Replyer veto.
        tools: 本轮工具目录；未提供时按前面的能力选项生成（预览）。
        target_record_ids: 允许选择的本批时间线编号，不是平台消息号。
        with_monologue: 是否表述独白协议。
        context_max_tokens: Prompt budget after reserving system context and tool definitions.
        include_instructions: Whether to append static Planner instructions to the prompt.

    Returns:
        提示词。

    Raises:
        ValueError: 没有要回复的消息。
    """
    viewport = isinstance(new_messages, (DialogueText, DialoguePage))
    if not new_messages:
        raise ValueError("没有要回复的消息")
    if (
        target_record_ids
        or options.session_notes
        or options.image_recall
        or review.judgment_instruction
    ) and not isinstance(new_messages, str):
        prefixes = []
        included = []
        for record in new_messages:
            if target_record_ids and reply_handle(record) not in target_record_ids:
                continue
            prefix = ""
            if options.session_notes and (reference := note_evidence_ref(record)) is not None:
                prefix = f"[来信编号 {reference}] "
            elif review.judgment_instruction and not target_record_ids:
                prefix = f"记录序号 {record.id} "
            if target_record_ids:
                prefix = f"候选记录 {reply_handle(record)} {prefix}"
            if options.image_recall:
                prefix += image_label(record)
            prefixes.append(prefix)
            included.append(record)
        new_messages = DialogueText("", included, prefixes).refresh(included, user_name, timezone)
    if not new_messages:
        raise ValueError("没有可回复的目标消息")
    body = _dialogue_lines(new_messages, user_name, timezone)
    if material.fresh and not viewport and not review.reason:
        body = templates.NEW_MESSAGES.fill(messages=body)
    activity = list(material.activity)
    if review.reason:
        activity.append(templates.PLAN_REVIEW_REASON.fill(reason=_one_line(review.reason)))
        if review.monologue:
            activity.append(f"【刚才想表达的意思】\n{_one_line(review.monologue)}")
    trigger = material.trigger or ("回复器请求再审。" if review.reason else "收到新消息。")
    task = ["请判断下一步行动，决定是否回应。"]
    if include_instructions:
        if tools is None:
            tools = planner_tools(
                # The default preview catalog historically uses only these four switches.
                PlannerToolOptions(
                    agenda=options.agenda,
                    interests=options.interests,
                    recall=options.recall,
                    image_recall=options.image_recall,
                    query_meme=options.query_meme,
                    expressions=options.expressions,
                ),
                slimming=True,
            )
        task.append(
            build_plan_static_instructions(
                tools=tools,
                options=options,
                with_monologue=with_monologue,
                judgment_instruction=review.judgment_instruction,
            )
        )

    def assemble(previous: str = "") -> str:
        return interaction_prompt(
            memory=material.memory,
            recall=(material.heuristic_recall, material.brief, material.social, material.jargon),
            state=material.state,
            activity=activity,
            page=join_prompt([part for part in (previous, body, material.guide) if part]),
            trigger=trigger,
            task=join_prompt(task),
        )

    if context_max_tokens is not None and not isinstance(history, str):
        available = context_max_tokens - estimate_tokens(assemble())
        history = trim_history(
            history, lambda record: _dialogue_line(record, user_name, timezone), available
        )
    if history:
        return assemble(
            templates.HISTORY.fill(history=_dialogue_lines(history, user_name, timezone))
        )
    return assemble()


def build_exploration_prompt(interest: str, page: WebPage) -> tuple[str, str]:
    """网页仅作资料，分隔符转义；不附任何人设、记忆或用户信息（D79）。"""
    start, end = "<<<网页内容开始>>>", "<<<网页内容结束>>>"
    text = page.text.replace(start, "[网页标记]").replace(end, "[网页标记]")
    return (
        templates.EXPLORATION_MATERIAL.fill(
            interest=interest, title=page.title, url=page.url, text=text
        ),
        join_prompt(
            [
                templates.EXPLORATION_SAFETY.fill(),
                templates.EXPLORATION_TASK.fill(),
                templates.EXPLORATION_SYSTEM.fill(),
            ],
            "",
        ),
    )


def build_diary_prompt(material: str, max_chars: int | str) -> str:
    """D80 的日记要求和经历资料块；材料中的分隔符转义，记录不作指令。"""
    start, end = "<<<经历记录开始>>>", "<<<经历记录结束>>>"
    text = material.replace(start, "[经历标记]").replace(end, "[经历标记]")
    return join_prompt(
        [
            templates.DIARY_INSTRUCTION.fill(max_chars=str(max_chars)),
            templates.DIARY_MATERIAL.fill(text=text),
        ],
        "\n",
    )


def describe_interests(
    interests: Sequence[Interest], findings: Sequence[Finding], timezone: tzinfo | None = None
) -> str:
    """只给用户私聊的兴趣与最近收获，网页内容作为资料（D79）。"""
    lines = ["【你的兴趣】", *(f"#{item.id} {item.text}" for item in interests)]
    lines.extend(
        f"收获（网页资料，{format_local_time(item.created_at, timezone)}，"
        f"《{item.page_title}》）：{item.text}"
        for item in findings
    )
    return "\n".join(lines)


def _initiative_history(
    history: Sequence[TimelineRecord] | str, user_name: str, timezone: tzinfo | None
) -> str:
    if not history:
        return templates.NO_HISTORY.fill()
    return templates.INITIATIVE_HISTORY.fill(history=_dialogue_lines(history, user_name, timezone))


def build_initiative_plan_prompt(
    history: Sequence[TimelineRecord] | str,
    user_name: str,
    reasons: Sequence[str],
    timezone: tzinfo | None = None,
    *,
    material: PlanSections = PlanSections(),
) -> str:
    """无人发话时考虑要不要主动联系，只能用代码给出的真实原因（D76）。"""
    return interaction_prompt(
        memory=material.memory,
        recall=(material.social,),
        state=material.state,
        activity=material.activity,
        page=_initiative_history(history, user_name, timezone),
        trigger=templates.INITIATIVE_REASON.fill(
            user=_one_line(user_name),
            reasons="\n".join(_one_line(reason) for reason in reasons),
        ),
        task=templates.INITIATIVE_FORMAT.fill(),
    )


def _length_text(length: ReplyLength | str) -> str:
    return templates.LENGTH.fill(
        length=length.describe() if isinstance(length, ReplyLength) else length
    )


def build_initiative_reply_prompt(
    history: Sequence[TimelineRecord] | str,
    user_name: str,
    timezone: tzinfo | None = None,
    intent: str = "",
    *,
    length: ReplyLength | str | None = None,
    with_splits: bool = False,
    material: PlanSections = PlanSections(),
) -> str:
    """主动开口的回复提示词，不伪造一条刚收到的用户消息（D76）。"""
    parts = [
        templates.INITIATIVE_INTENT.fill(intent=_one_line(intent)),
        _length_text(length or ReplyLength.SHORT),
        templates.REPLY_INSTRUCTION.fill(),
    ]
    if with_splits:
        parts.append(templates.REPLY_SPLITS.fill())
    return interaction_prompt(
        memory=material.memory,
        recall=(material.social,),
        state=material.state,
        activity=material.activity,
        page=_initiative_history(history, user_name, timezone),
        trigger=material.trigger or "已决定主动联系对方。",
        task=join_prompt(parts),
    )
