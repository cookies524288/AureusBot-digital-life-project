"""大厅 Planner 的可缓存身份、工作记忆与动态提示。"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from aureus.heartbeat.context import build_identity_context
from aureus.heartbeat.reply_strategy import ReplyStrategy
from aureus.timeline import ActorType, TimelineQuery

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


async def lobby_context(host: Heartbeat, now: datetime) -> tuple[str, str, int | None]:
    """沿用普通会话的身份、Focus 记忆与动态状态来源构造大厅上下文。"""
    identity = host._identity
    stable = build_identity_context(identity, now, host._timezone)
    memories = []
    revision = await host._conversation.context.working_revision()
    if host._config.focus_working_memory_enabled and host._config.working_memory_enabled:
        layer2, layer3 = await host._focus_memory.context(host._config.focus_activity_retain)
        if layer2:
            memories.append(layer2)
        if layer3:
            memories.append(layer3)
    elif host._config.working_memory_enabled:
        summaries = await host.working_memory_summaries()
        memories.extend(summaries.values())
    if not memories:
        revision = None
    focus_timeline_active = (
        host._config.focus_working_memory_enabled and host._config.working_memory_enabled
    )
    monologues = (
        await host._timeline.async_query(
            TimelineQuery(
                event_type="inner_monologue", actor_type=ActorType.ME, latest=True, limit=3
            )
        )
        if host._config.inner_monologue_enabled and not focus_timeline_active
        else ()
    )
    monologues = [row for row in monologues if not row.metadata.get("internal_only")]
    if monologues:
        memories.append(
            "【最近的内心独白（仅用于保持自身行为一致，请勿向当前会话泄露其他会话的隐私）】\n"
            + "\n".join(row.content for row in monologues)
        )
    return stable, "\n\n".join(memories), revision


async def lobby_state(host: Heartbeat, now: datetime, strategy: ReplyStrategy) -> list[str]:
    """读取当前身体、激素与心情提示。"""
    soft_hints = [
        host._conversation.context._body_state_for_context(strategy, host._body, host._reading)
    ]
    if host._hormones is not None:
        effects = host._hormones.effects(
            now, person_id=None, viewer_is_user=True, extra=await host._empathy_focus.active()
        )
        soft_hints.append(effects.context_text(plan_first=True))
    mood = await host._async_read_mood(None, viewer_is_user=True)
    if mood is not None:
        soft_hints.append(mood.summary)
    if host._reading is not None:
        reading = host._reading
        if reading.boredom.high:
            soft_hints.append("你现在有点无聊，想找点事儿干，也可以继续发呆。")
    return soft_hints
