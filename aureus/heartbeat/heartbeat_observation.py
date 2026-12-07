"""认知状态、身体信号及网页广播（D312）。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from aureus.body import sample_from_reading
from aureus.body.signals import SOCIAL_BATTERY_WINDOW_HOURS, GlobalBoredomReading
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat import (
    language_runner,
)
from aureus.heartbeat.events import (
    EVENT_COGNITIVE_STATE,
    EVENT_REPLY_DELIVERED,
    EVENT_SELF_CHECK,
)
from aureus.heartbeat.heartbeat_routing import _platform_key
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.live import (
    TOPIC_ROUND,
    LiveEvent,
)
from aureus.heartbeat.perception import (
    MessageKind,
    TrustLevel,
)
from aureus.heartbeat.self_check import describe_self_check
from aureus.hormones import (
    HormoneKind,
    HormoneTrigger,
    kind_enabled,
)
from aureus.mood import MoodReading
from aureus.timeline import (
    ActorType,
    TimelineQuery,
    VisibilityScope,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)

TASK_REPLYING = "回复用户"


TASK_IDLE = "待机"


_STRESS_REARM_FRACTION = 0.5


_HORMONE_NAMES = {"anger": "怒气", "joy": "愉悦", "hurt": "低落", "surprise": "惊讶"}


class VitalSignsReading(TypedDict):
    """当前生命节律读数，供操作台总览读取。"""

    social_battery: float | None
    social_battery_low: bool
    circadian_vitality: float | None
    circadian_label: str | None
    social_need: float | None
    social_need_high: bool
    active_weariness: float | None
    active_weariness_high: bool
    active_weariness_scope: str | None
    global_boredom: NotRequired[float | None]
    global_boredom_high: NotRequired[bool]
    last_boredom_relief: NotRequired[str | None]


def vital_signs(self: Heartbeat) -> VitalSignsReading | None:
    """返回最新身体读数和当前平台会话的即时厌倦值。"""
    reading = self._reading
    if reading is None or self._config.roleplay_mode:
        return None
    inbox = self._platform_inbox
    key = inbox.active_conversation if inbox is not None else None
    weariness = self._weariness.reading(self._clock.now(), key) if key is not None else None
    active = weariness if weariness is not None and weariness.enabled else None
    stimulation = self._boredom_stimulation
    boredom = (
        self._body.read_boredom(stimulation.last_stimulation_at) if self._body else reading.boredom
    )
    return VitalSignsReading(
        social_battery=reading.social_battery.level if reading.social_battery.enabled else None,
        social_battery_low=reading.social_battery.low,
        circadian_vitality=reading.circadian.vitality if reading.circadian.enabled else None,
        circadian_label=reading.circadian.label if reading.circadian.enabled else None,
        social_need=reading.social_need.level if reading.social_need.enabled else None,
        social_need_high=reading.social_need.high,
        active_weariness=active.level if active is not None else None,
        active_weariness_high=active.high if active is not None else False,
        active_weariness_scope=active.scope_kind if active is not None else None,
        global_boredom=boredom.level if boredom.enabled else None,
        global_boredom_high=boredom.high,
        last_boredom_relief=stimulation.describe_last_relief(),
    )


def describe_state(self: Heartbeat) -> str:
    """此刻的状态，几行中文，给终端的 /state 之类的观察命令用。"""
    empathy = self._empathy_focus.active_sync()
    read = (
        self._prepare_mood(
            None,
            viewer_is_user=True,
            outcomes=self._mood_outcomes(self._clock.now() - self._mood.lookback()),
        )
        if self._mood is not None
        else None
    )
    mood = read(self._clock.now(), empathy) if read is not None else None
    return self._describe_state(empathy, self._describe_agenda_counts(), mood)


async def async_describe_state(self: Heartbeat) -> str:
    """为网页组装同一份状态说明；只把数据库读操作交给线程。"""
    empathy = await self._empathy_focus.active()
    agenda_line = await self._timeline.async_read(self._describe_agenda_counts)
    read = await self._async_prepare_mood(None, viewer_is_user=True)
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
    lines.extend(self._describe_signals())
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
    if self._thought is not None and self._thought.task.get_name() != language_runner.TASK_NAME:
        lines.append(f"正在想怎么回复 {len(self._thought.replying_to)} 条消息。")
    if self._language is not None:
        lines.append(
            f"语言学习：{self._language_last_status}；{self._language_pending()} 条待处理。"
        )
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
    if stress.enabled:
        parts.append(f"压力 {stress.level:.0%}" + ("（偏高）" if stress.high else ""))
    if reading.sleep.enabled and reading.sleep.night:
        parts.append("夜间时段")
    need = reading.social_need
    if need.enabled:
        elapsed = (
            "还没有有效对话"
            if need.hours_since is None
            else f"距有效对话 {need.hours_since:.1f} 小时"
        )
        parts.append(f"社交需求 {need.level:.0%}（{elapsed}）")
    if reading.social_battery.enabled:
        suffix = "（偏低）" if reading.social_battery.low else ""
        parts.append(f"社交电量 {reading.social_battery.level:.0%}{suffix}")
    if reading.circadian.enabled:
        parts.append(f"昼夜活力 {reading.circadian.vitality:.0%}（{reading.circadian.label}）")
    if reading.boredom.enabled:
        boredom = reading.boredom
        parts.append(f"全局无聊值 {boredom.level:.0%}（闲置 {boredom.idle_minutes:.0f} 分钟）")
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
        deliveries = ()
        if body.config.social_battery_enabled and not self._config.roleplay_mode:
            records = await self._timeline.async_query(
                TimelineQuery(
                    event_type=EVENT_REPLY_DELIVERED,
                    since_time=self._clock.now() - timedelta(hours=SOCIAL_BATTERY_WINDOW_HOURS),
                    limit=-1,
                )
            )
            by_reply = {}
            for record in records:
                if record.metadata.get("social_action") or record.metadata.get("chat_play"):
                    continue
                reply_id = record.metadata.get("reply_id", record.id)
                by_reply.setdefault(
                    reply_id, (record.timestamp, record.metadata.get("message_type") == "group")
                )
            deliveries = tuple(by_reply.values())
        self._reading = await asyncio.to_thread(
            body.read,
            self._last_conversation_at,
            social_deliveries=deliveries,
            last_stimulation_at=stimulation.last_stimulation_at,
        )
        if self._config.roleplay_mode:
            self._reading = replace(self._reading, boredom=GlobalBoredomReading())
    except Exception:
        # 为什么不抛：这里只是观察自己，读不到不该让心跳停下；真正的安全检查在网关里。
        logger.exception("读不了身体信号，沿用上一次的读数")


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
    context: dict[str, Any] = {"task_name": TASK_IDLE}
    if self._thought is not None:
        context = {"task_name": TASK_REPLYING, "focus_target": self._identity.user.name}
    energy = self._reading.energy if self._reading is not None else None
    empathic = await self._empathy_focus.active()
    levels = self._hormone_levels(empathic)

    if self._feedback is not None:
        try:
            context["feedback_category"] = await asyncio.to_thread(
                self._feedback.latest_outcome_category
            )
        except sqlite3.Error:
            logger.exception("最近的反馈类别读不了")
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
    state = self._round_state()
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
            and (
                heard.residence is None
                or (inbox is not None and inbox.permits(heard.residence))
            )
        )
    return (
        target.channel == WEB_CHANNEL_NAME
        and target.sender_id == WEB_USER_ID
        and target.trust is TrustLevel.VERIFIED_USER
        and target.route is None
        and web_visibility is VisibilityScope.USER_ONLY
        and target.visibility is web_visibility
    )
