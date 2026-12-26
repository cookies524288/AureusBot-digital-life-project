"""大厅 Planner 的可缓存身份、工作记忆与动态提示。"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from aureus.heartbeat.context import build_identity_context
from aureus.heartbeat.focus_media import request_focus
from aureus.heartbeat.reply_strategy import ReplyStrategy

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.media_context import MediaContext


async def lobby_context(
    host: Heartbeat,
    now: datetime,
    *,
    reflection: tuple[int | None, str] | None = None,
    media: MediaContext | None = None,
) -> tuple[str, str, int | None]:
    """沿用普通会话的身份、Focus 记忆与动态状态来源构造大厅上下文。"""
    navigation = host._navigation
    stable = build_identity_context(host.identity, now, navigation.timezone)
    revision = await navigation.conversation.context.working_revision()
    if reflection is None:
        reflection = await host._reflection.snapshot()
    layer2, layer3 = await request_focus(
        navigation.focus_memory, host._config.focus_activity_retain, reflection[1], media
    )
    memories = layer3.with_prefix(layer2, separator="\n\n", timezone=navigation.timezone)
    return stable, memories, revision


async def lobby_state(host: Heartbeat, now: datetime, strategy: ReplyStrategy) -> list[str]:
    """读取当前身体、激素与心情提示。"""
    navigation = host._navigation
    context = navigation.conversation.context
    soft_hints = [context._body_state_for_context(strategy, host._body, host._reading)]
    if host._hormones is not None:
        effects = host._hormones.effects(
            now, person_id=None, viewer_is_user=True, extra=await navigation.empathy_focus.active()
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
