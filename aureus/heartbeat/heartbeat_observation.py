"""认知状态、身体信号及网页广播（D312）。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any, TypedDict

from aureus.body import sample_from_reading
from aureus.body.signals import GlobalBoredomReading
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.feedback.store import (
    PROACTIVE_CONTACT,
    PROACTIVE_THREAD_FOLLOWUP,
    SELF_TALK_CONTINUATION,
)
from aureus.heartbeat import (
    heartbeat_flow,
    heartbeat_learning,
    language_runner,
)
from aureus.heartbeat.associative_thoughts import TASK as ASSOCIATION_TASK
from aureus.heartbeat.boredom_drive import MEMORY_TASK
from aureus.heartbeat.events import (
    EVENT_COGNITIVE_STATE,
    EVENT_SELF_CHECK,
)
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, LOBBY_TASK
from aureus.heartbeat.heartbeat_routing import _platform_key
from aureus.heartbeat.inbox_attention import SELECTION_TASK
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.live import (
    TOPIC_ROUND,
    LiveEvent,
)
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.perception import (
    MessageKind,
    TrustLevel,
)
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.self_check import describe_self_check
from aureus.heartbeat.subagent_callbacks import CALLBACK_TASK
from aureus.hormones import (
    HormoneKind,
    HormoneTrigger,
    kind_enabled,
)
from aureus.mood import MoodReading
from aureus.timeline import (
    ActorType,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)

TASK_REPLYING = "回复用户"
TASK_REPLYING_CONTACT = "回复联系人"
TASK_REPLYING_GROUP = "回复群聊"
TASK_SELECTING_CONVERSATION = "选择会话"
TASK_LOBBY = "大厅规划"
TASK_CHECKING_CONVERSATION = "查看会话"
TASK_RECHECKING_CONVERSATION = "回看会话"
TASK_SUBAGENT_CALLBACK = "处理后台回调"
TASK_INITIATIVE_USER = "主动联系用户"
TASK_INITIATIVE_CONTACT = "主动联系联系人"
TASK_INITIATIVE_GROUP = "主动群聊"
TASK_INITIATIVE = "主动联系"
TASK_DIARY = "写日记"
TASK_PERSONA_REVIEW = "人设回顾"
TASK_REFLECTION = "自主反思"
TASK_EXPLORATION = "探索"
TASK_QZONE = "浏览空间"
TASK_LEARNING = "语言学习"
TASK_WORKING_MEMORY = "整理工作记忆"
TASK_CONSOLIDATION = "整理长期记忆"
TASK_PROFILE_REFRESH = "刷新人物画像"
TASK_REMINISCE = "回想记忆"
TASK_ASSOCIATION = "自由联想"
TASK_BACKGROUND = "处理任务"
TASK_IDLE = "待机"


@dataclass(frozen=True)
class _ObservedActivity:
    task_name: str
    focus_target: str = ""
    feedback_category: str | None = None
    replying_count: int = 0


def _reply_target_focus(self: Heartbeat, replying_to: Sequence[Any]) -> str:
    if not replying_to:
        return ""
    last = replying_to[-1]
    target = last.perception
    route = target.route
    if route is not None and route.kind == "group":
        return "群聊"
    if target.trust is TrustLevel.VERIFIED_USER:
        return self._identity.user.name
    known = last.record.metadata.get("person_id") is not None or (
        target.trust is TrustLevel.VERIFIED_CONTACT
        and bool(target.sender_nickname or last.record.metadata.get("person_name"))
    )
    return "其他联系人" if known else ""


def _observe_thought(self: Heartbeat) -> _ObservedActivity:
    thought = self._thought
    if thought is None:
        continuation = self._navigation.continuation
        if self._navigation.pending_entry and continuation and continuation.reviewing_reply:
            return _ObservedActivity(TASK_CHECKING_CONVERSATION)
        return _ObservedActivity(TASK_IDLE)
    name = thought.task.get_name()
    if name == "aureus-thought" and thought.replying_to:
        last = thought.replying_to[-1]
        target = last.perception
        route = target.route
        count = len(thought.replying_to)
        if route is not None and route.kind == "group":
            return _ObservedActivity(TASK_REPLYING_GROUP, "群聊", replying_count=count)
        if target.trust is TrustLevel.VERIFIED_USER:
            return _ObservedActivity(TASK_REPLYING, self._identity.user.name, replying_count=count)
        return _ObservedActivity(
            TASK_REPLYING_CONTACT,
            _reply_target_focus(self, thought.replying_to),
            replying_count=count,
        )
    if name == ENTERED_TASK:
        task_name = (
            TASK_RECHECKING_CONVERSATION
            if thought.round_trace is not None and thought.round_trace.navigation_recheck
            else TASK_CHECKING_CONVERSATION
        )
        return _ObservedActivity(task_name, _reply_target_focus(self, thought.replying_to))
    if name == "aureus-chat-recheck":
        category = (
            SELF_TALK_CONTINUATION
            if thought.round_trace is not None
            and thought.round_trace.timed_chat is not None
            and thought.round_trace.timed_chat.kind == "followup"
            else None
        )
        return _ObservedActivity(
            TASK_RECHECKING_CONVERSATION,
            _reply_target_focus(self, thought.replying_to),
            feedback_category=category,
        )
    if name == CALLBACK_TASK:
        return _ObservedActivity(
            TASK_SUBAGENT_CALLBACK, _reply_target_focus(self, thought.replying_to)
        )
    if thought.initiative is not None or name == "aureus-initiative":
        initiative = thought.initiative
        kind = initiative.target_kind if initiative is not None else ""
        if kind == "user":
            task_name, focus = TASK_INITIATIVE_USER, self._identity.user.name
        elif kind == "friend":
            task_name, focus = TASK_INITIATIVE_CONTACT, "其他联系人"
        elif kind == "group":
            task_name, focus = TASK_INITIATIVE_GROUP, "群聊"
        else:
            task_name, focus = TASK_INITIATIVE, ""
        category = (
            PROACTIVE_THREAD_FOLLOWUP
            if initiative is not None and initiative.followup_threads
            else PROACTIVE_CONTACT
        )
        return _ObservedActivity(task_name, focus, feedback_category=category)
    if name == SELECTION_TASK:
        return _ObservedActivity(TASK_SELECTING_CONVERSATION)
    if name == LOBBY_TASK:
        return _ObservedActivity(TASK_LOBBY)
    if name == "aureus-diary":
        return _ObservedActivity(TASK_DIARY, "日记")
    if name == "aureus-persona-review":
        return _ObservedActivity(TASK_PERSONA_REVIEW, "人设回顾")
    if name == REFLECTION_TASK:
        return _ObservedActivity(TASK_REFLECTION, "自主反思")
    if name == "aureus-exploration" or thought.exploration is not None:
        focus = "探索"
        if thought.exploration is not None:
            meta = thought.exploration.metadata
            query = meta.get("query")
            if meta.get("interest_id") is not None and isinstance(query, str) and query.strip():
                focus = query.strip()
        return _ObservedActivity(TASK_EXPLORATION, focus)
    if name == "aureus-qzone-visit":
        return _ObservedActivity(TASK_QZONE, "QQ空间")
    if name == language_runner.TASK_NAME:
        return _ObservedActivity(TASK_LEARNING, "语言学习")
    if name == heartbeat_learning.WORKING_MEMORY_TASK:
        return _ObservedActivity(TASK_WORKING_MEMORY, "工作记忆")
    if name == heartbeat_learning.CONSOLIDATION_TASK:
        return _ObservedActivity(TASK_CONSOLIDATION, "长期记忆")
    if name == heartbeat_learning.EPISODE_TASK:
        return _ObservedActivity(TASK_CONSOLIDATION, "会话事件")
    if name == PROFILE_REFRESH_TASK:
        return _ObservedActivity(TASK_PROFILE_REFRESH, "人物画像")
    if name == MEMORY_TASK:
        return _ObservedActivity(TASK_REMINISCE, "记忆")
    if name == ASSOCIATION_TASK:
        return _ObservedActivity(TASK_ASSOCIATION, "联想")
    return _ObservedActivity(TASK_BACKGROUND)


_STRESS_REARM_FRACTION = 0.5


_HORMONE_NAMES = {"anger": "怒气", "joy": "愉悦", "hurt": "低落", "surprise": "惊讶"}


class VitalSignsReading(TypedDict):
    """当前生命节律读数，供操作台总览读取。"""

    daily_quota: int | None
    optional_ceiling: int | None
    month_remaining: int | None
    global_boredom: float | None
    global_boredom_high: bool
    last_boredom_relief: str | None
    flow_level: float | None
    flow_high: bool
    expression_pace: float | None


def vital_signs(self: Heartbeat) -> VitalSignsReading | None:
    """返回最新活动与会话心流读数。"""
    reading = self._reading
    if reading is None or self._config.roleplay_mode:
        return None
    inbox = self._platform_inbox
    key = inbox.active_conversation if inbox is not None else None
    stimulation = self._boredom_stimulation
    boredom = (
        self._body.read_boredom(stimulation.last_stimulation_at) if self._body else reading.boredom
    )
    active_keys = set(self._flow.active())
    if key is not None and self._flow.enabled:
        active_keys.add(key)
    latest = self._flow.latest
    active_flow, active_key = max(
        (
            (heartbeat_flow.expression(self, scope).flow.level, scope)
            for scope in active_keys
            if self._session_enabled(scope)
        ),
        key=lambda entry: (entry[0], entry[1] == latest),
        default=(0.0, None),
    )
    pace_key = active_key if self._flow.enabled else latest
    return VitalSignsReading(
        daily_quota=reading.energy.daily_quota,
        optional_ceiling=reading.energy.optional_ceiling,
        month_remaining=reading.energy.month_remaining,
        global_boredom=boredom.level if boredom.enabled else None,
        global_boredom_high=boredom.high,
        last_boredom_relief=stimulation.describe_last_relief(),
        flow_level=active_flow if self._flow.enabled else None,
        flow_high=bool(
            self._flow.enabled
            and self._flow.config
            and active_flow >= self._flow.config.flow_high_at
        ),
        expression_pace=self._conversation_pace(pace_key)
        if pace_key is not None and self._session_enabled(pace_key)
        else None,
    )


def describe_state(self: Heartbeat) -> str:
    """此刻的状态，几行中文，给终端的 /state 之类的观察命令用。"""
    empathy = self._empathy_focus.active_sync()
    read = (
        self._prepare_mood(
            None,
            viewer_is_user=True,
            outcomes=self._mood_outcomes(self._clock.now() - self._mood.lookback()),
            update_caution=False,
        )
        if self._mood is not None
        else None
    )
    mood = read(self._clock.now(), empathy) if read is not None else None
    return self._describe_state(empathy, _describe_agenda_counts(self), mood)


async def async_describe_state(self: Heartbeat) -> str:
    """为网页组装同一份状态说明；只把数据库读操作交给线程。"""
    empathy = await self._empathy_focus.active()
    agenda_line = await self._timeline.async_read(_describe_agenda_counts, self)
    read = await self._async_prepare_mood(None, viewer_is_user=True, update_caution=False)
    mood = read(self._clock.now(), empathy) if read is not None else None
    return self._describe_state(empathy, agenda_line, mood)


def _describe_state(
    self: Heartbeat, empathy: Sequence[HormoneTrigger], agenda_line: str, mood: MoodReading | None
) -> str:
    state = self._cognitive_state
    lines = [state.self_awareness_statement() if state else "还没有跳过第一拍。"]
    if state is not None:
        energy = (
            "精力 不限（没设月度上限）"
            if state.energy_level is None
            else f"精力 {state.energy_level:.0%}（{state.energy_state}档）"
        )
        lines.append(f"{energy}，信心 {state.confidence_note}")
    lines.extend(_describe_signals(self))
    if recall := self._conversation.recall.describe_recall():
        lines.append(recall)
    levels = self._hormone_levels(empathy)
    if levels is not None:
        lines.append(
            "激素："
            + "，".join(f"{_HORMONE_NAMES[kind]} {level:.2f}" for kind, level in levels.items())
        )
    if agenda_line:
        lines.append(agenda_line)
    if mood is not None:
        caution = "，谨慎中" if mood.cautious else ""
        lines.append(f"心情 {mood.valence:+.2f}{caution}")
    activity = _observe_thought(self)
    if activity.replying_count > 0:
        lines.append(f"正在想怎么回复 {activity.replying_count} 条消息。")
    lines.append(heartbeat_learning.describe_consolidation(self))
    lines.append(self._reflection.describe())
    if self._language is not None:
        lines.append(f"语言学习：{self.language_learning_status()['status']}。")
    if self._halt_status.halted:
        lines.append(f"急停中：{self._halt_status.reason}。收到的消息只记录，不回复。")
    waiting = len(self._unanswered) + len(self._pending)
    if waiting:
        lines.append(f"还有 {waiting} 条消息在排队。")
    if self._downtime is not None:
        lines.append(f"这次醒来：{self._downtime.describe(self._timezone)}")
    return "\n".join(lines)


def _describe_signals(self: Heartbeat) -> list[str]:
    """疲劳、压力、夜间的一行读数；关掉的信号注明已关闭。"""
    reading = self._reading
    if reading is None:
        return []
    parts: list[str] = []
    fatigue, stress = reading.fatigue, reading.stress
    if fatigue.enabled:
        parts.append(f"疲劳 {fatigue.level:.0%}" + ("（偏高）" if fatigue.high else ""))
    else:
        parts.append("疲劳已关闭")
    if stress.enabled:
        parts.append(f"压力 {stress.level:.0%}" + ("（偏高）" if stress.high else ""))
    if reading.sleep.enabled and reading.sleep.night:
        parts.append("夜间时段")
    signs = self.vital_signs()
    if signs is not None:
        boredom = signs["global_boredom"]
        parts.append("全局无聊值已关闭" if boredom is None else f"全局无聊值 {boredom:.0%}")
        flow = signs["flow_level"]
        parts.append(
            "会话心流已关闭"
            if flow is None
            else f"会话心流 {flow:.0%}" + ("（兴致高）" if signs["flow_high"] else "")
        )
        pace = signs["expression_pace"]
        if not self._flow.coupling_enabled:
            parts.append("表达节奏调节已关闭")
        elif pace is not None:
            parts.append(f"表达节奏 {pace:.2f} 倍")
        if relief := signs["last_boredom_relief"]:
            parts.append(f"最近解闷：{relief}")
    return ["，".join(parts)] if parts else []


async def _read_body(self: Heartbeat) -> None:
    """读身体信号。账本读不了时沿用上一次的读数，不编一个新的。"""
    body = self._body
    if body is None:
        return
    try:
        stimulation = self._boredom_stimulation
        if stimulation.enabled:
            previous = body.read_boredom(stimulation.last_stimulation_at)
            await stimulation.refresh(previous.level, ignored_action=self._boredom_drive.action)
        self._reading = await asyncio.to_thread(
            body.read,
            last_stimulation_at=stimulation.last_stimulation_at,
        )
        if self._config.roleplay_mode:
            self._reading = replace(self._reading, boredom=GlobalBoredomReading())
        await heartbeat_flow.refresh(self)
    except Exception:
        # 为什么不抛：这里只是观察自己，读不到不该让心跳停下；真正的安全检查在网关里。
        self._initiative.failed = True
        logger.exception("读不了身体信号，暂缓主动联系，状态摘要沿用上一次的读数")


async def _record_body_sample(self: Heartbeat) -> None:
    """按间隔把此刻的身体读数、焦点和收件箱条数记成一行样本（D64）。

    写失败只记日志、跳过这一行：样本丢一行只是曲线断一小段，不值得让心跳停下
    （和时间线不同，经历记不全才危险，见 D51）。失败后照样更新记样本的时刻，
    免得数据库出问题时每一拍都重试、刷屏日志。
    """
    reading = self._reading
    if self._samples is None or self._body is None or reading is None:
        return
    config = self._body.config
    if not config.sample_enabled:
        return
    now = self._clock.now()
    last = self._last_sample_at
    # 时钟往回调过时 elapsed 是负数：当作到点，免得曲线长时间不更新。
    if last is not None and 0 <= (now - last).total_seconds() < config.sample_interval_seconds:
        return
    self._last_sample_at = now
    focus = self._cognitive_state.attention_focus if self._cognitive_state else ""
    inbox_count = len(self._unanswered) + len(self._pending)
    try:
        await asyncio.to_thread(
            self._samples.append,
            sample_from_reading(now, reading, focus=focus, inbox_count=inbox_count),
        )
    except Exception:
        logger.exception("身体信号样本没写进去，跳过这一行")


async def _check_stress(self: Heartbeat) -> None:
    """压力刚变成偏高时做一次自检：记进时间线，并告诉用户（04 号文档第 5 节，D57）。"""
    reading = self._reading
    if reading is None or self._body is None:
        return
    stress = reading.stress
    rearm_below = self._body.config.stress_high_at * _STRESS_REARM_FRACTION
    if not stress.enabled or stress.level < rearm_below:
        self._stress_alarmed = False
        self._stress_lowering = False
    elif stress.high and self._body.config.stress_lowers_tier:
        self._stress_lowering = True
    if not self._body.config.stress_lowers_tier:
        self._stress_lowering = False
    if not stress.high or self._stress_alarmed:
        return
    self._stress_alarmed = True
    text = describe_self_check(reading)
    await self._timeline.async_append(
        event_type=EVENT_SELF_CHECK,
        content=text,
        actor_type=ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={
            "stress": stress.level,
            "failed_calls": stress.failed_calls,
            "sampled_calls": stress.sampled_calls,
        },
    )
    logger.warning("压力偏高（%.0f%%），已自检", stress.level * 100)
    if self._last_user_contact is not None:
        self._deliver(self._last_user_contact, text, MessageKind.NOTICE)


def _describe_agenda_counts(self: Heartbeat) -> str:
    """/state 里的一行：未完成和已到期的约定各几条。"""
    if self._agenda is None:
        return ""
    try:
        items = self._agenda.open_items()
    except sqlite3.Error:
        return "日程读不了"
    now = self._clock.now()
    due = sum(1 for item in items if item.is_due(now))
    return f"日程：未完成 {len(items)} 条，其中已到期 {due} 条"


def _hormone_levels(self: Heartbeat, empathic: Sequence[HormoneTrigger]) -> dict[str, float] | None:
    """此刻各激素的浓度，键是激素名；激素没开时是 None。"""
    hormones = self._hormones
    if hormones is None:
        return None
    now = self._clock.now()
    return {
        kind.value: hormones.level(kind, now, extra=empathic)
        for kind in HormoneKind
        if kind_enabled(kind, hormones.config)
    }


async def _surprised(self: Heartbeat) -> bool:
    """惊讶达到阈值了吗。"""
    hormones = self._hormones
    if hormones is None:
        return False
    level = hormones.level(
        HormoneKind.SURPRISE, self._clock.now(), extra=await self._empathy_focus.active()
    )
    return level >= hormones.config.surprise_at


async def _broadcast_cognitive_state(self: Heartbeat) -> None:
    """广播认知状态：每拍都算；自述变了才写进时间线（D34、D41 第 4 条）。"""
    activity = _observe_thought(self)
    context: dict[str, Any] = {
        "task_name": activity.task_name,
        "focus_target": activity.focus_target,
    }
    if activity.feedback_category is not None:
        context["feedback_category"] = activity.feedback_category
    obstacles: list[str] = []
    if self._halt_status.halted:
        obstacles.append("急停中")
    if self._maintenance_paused:
        obstacles.append("维护暂停")
    if self._reading is not None:
        if self._reading.fatigue.enabled and self._reading.fatigue.high:
            obstacles.append("疲劳偏高")
        if self._reading.stress.enabled and self._reading.stress.high:
            obstacles.append("压力偏高")
    if obstacles:
        context["obstacles"] = obstacles
    energy = self._reading.energy if self._reading is not None else None
    empathic = await self._empathy_focus.active()
    levels = self._hormone_levels(empathic)
    if activity.feedback_category is not None and self._feedback is not None:
        state = await asyncio.to_thread(self._observer.observe, context, energy, levels)
    else:
        state = self._observer.observe(context, energy, levels)
    self._cognitive_state = state
    if not self._config.broadcast_cognitive_state:
        return
    statement = state.self_awareness_statement()
    if statement == self._last_broadcast:
        return
    await self._timeline.async_append(
        event_type=EVENT_COGNITIVE_STATE,
        content=statement,
        actor_type=ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata=state.to_dict(),
    )
    self._last_broadcast = statement


def _update_live_pause(self: Heartbeat) -> None:
    """急停、维护暂停或关闭时不推送网页实时事件；恢复后不补发暂停期间的变更。"""
    if self._stop_requested or self._maintenance_paused or self._halt_status.halted:
        self.live_events.pause()
    else:
        self.live_events.resume()


def _publish_round_state(self: Heartbeat) -> None:
    """正在回复谁的状态变了就推一条；暂停时先不记，恢复后的下一拍补上当前状态。"""
    state = _round_state(self)
    if state == self._last_round_state or self.live_events.paused:
        return
    self._last_round_state = state
    active, web, conversation = state
    data: dict[str, object] = {"active": active}
    if active:
        data["web"] = web
        if conversation is not None:
            data["conversation"] = asdict(conversation)
    self.live_events.publish(LiveEvent(TOPIC_ROUND, data))


def _round_state(self: Heartbeat) -> tuple[bool, bool, ConversationKey | None]:
    """（是否正在回复，是否网页私聊，平台会话）；网页私聊的会话是 None。"""
    if self.is_replying_to(web_visibility=VisibilityScope.USER_ONLY):
        return (True, True, None)
    conversation = self._thought_conversation()
    if conversation is not None and self.is_replying_to(conversation=conversation):
        return (True, False, conversation)
    return (False, False, None)


def is_replying_to(
    self: Heartbeat,
    *,
    conversation: ConversationKey | None = None,
    web_visibility: VisibilityScope | None = None,
) -> bool:
    """只向指定平台原件会话或认证网页私聊报告正在进行的回复。"""
    thought = self._thought
    if (
        thought is None
        or not thought.replying_to
        or thought.task.done()
        or thought.task.cancelling()
        or thought.inbox_discard_reason is not None
        or self._stop_requested
        or self._halt_status.halted
    ):
        return False
    heard = thought.replying_to[-1]
    target = heard.perception
    if conversation is not None:
        inbox = self._platform_inbox
        return (
            target.visibility is not VisibilityScope.PRIVATE
            and _platform_key(heard) == conversation
            and (heard.residence is None or (inbox is not None and inbox.permits(heard.residence)))
        )
    return (
        target.channel == WEB_CHANNEL_NAME
        and target.sender_id == WEB_USER_ID
        and target.trust is TrustLevel.VERIFIED_USER
        and target.route is None
        and web_visibility is VisibilityScope.USER_ONLY
        and target.visibility is web_visibility
    )
