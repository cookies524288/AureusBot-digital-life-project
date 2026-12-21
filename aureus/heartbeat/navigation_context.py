"""大厅 Planner 的可缓存身份、工作记忆与动态提示。"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from aureus.heartbeat.context import build_identity_context
from aureus.heartbeat.reply_strategy import ReplyStrategy

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


async def lobby_context(host: Heartbeat, now: datetime) -> tuple[str, str, int | None]:
    """沿用普通会话的身份、Focus 记忆与动态状态来源构造大厅上下文。"""
    identity = host._identity
    stable = build_identity_context(identity, now, host._timezone)
    memories = []
    revision = await host._conversation.context.working_revision()
    # Private reflection belongs to an authorized conversation, never the shared lobby.
    layer2, layer3 = await host._focus_memory.context(
        host._config.focus_activity_retain, reflection_text=""
    )
    if layer2:
        memories.append(layer2)
    if layer3:
        memories.append(layer3)
    if not memories:
        revision = None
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
