"""大厅 Planner 的可缓存身份、工作记忆与动态提示。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from aureus.heartbeat.context import build_identity_context
from aureus.heartbeat.reply_strategy import ReplyStrategy

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


async def lobby_context(
    host: Heartbeat, now: datetime, *, reflection: tuple[int | None, str] | None = None
) -> tuple[str, str, int | None]:
    """沿用普通会话的身份、Focus 记忆与动态状态来源构造大厅上下文。"""
    identity = host._identity
    stable = build_identity_context(identity, now, host._timezone)
    revision = await host._conversation.context.working_revision()
    if reflection is None:
        reflection = await host._reflection.snapshot()
    layer2, layer3 = await host._focus_memory.context(
        host._config.focus_activity_retain, reflection_text=reflection[1]
    )
    memories = layer3.with_prefix(layer2, separator="\n\n", timezone=host._timezone)
    return stable, memories, revision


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


def display_name(name: str) -> str:
    """Keep external names on one line without introducing extra path levels."""
    return " ".join(name.splitlines()).replace("\\", "＼")


def directory_body(entries: list[dict[str, object]], notices: Sequence[str]) -> str:
    """Render precisely the filtered directory and its notices for this visit."""
    rows = [
        f"{display_name(str(entry['display_name']))} [{entry['kind']}] "
        f"({entry['recipient_id']}) 未读 {entry['unread_count']}"
        + (
            f" · 临时群 temporary_group_id={entry['temporary_group_id']}"
            if entry.get("temporary_group_id")
            else ""
        )
        + (
            f" · 会话亲和度 {entry['conversation_affinity']}"
            if "conversation_affinity" in entry
            else ""
        )
        + (
            f" · 最近消息：{display_name(str(entry['last_message_preview']))}"
            if entry.get("last_message_preview")
            else ""
        )
        for entry in entries
    ]
    rows.extend(notices)
    return "\n".join(rows) if rows else "当前没有可用会话。"
