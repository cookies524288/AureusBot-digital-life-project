"""Standalone chat commands, independent of Planner and its tools (D433)."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from aureus.common.sqlite import WriteGateTimeoutError
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat.chat_plugins import ChatPluginTools
from aureus.heartbeat.delivery_options import MessageDeliveryOptions
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageKind, Perception, TrustLevel, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)

type CommandResult = tuple[str, frozenset[int]]


@dataclass(frozen=True)
class ChatCommand:
    """Keep exact spelling, help text and execution together."""

    description: str
    run: Callable[[Heartbeat, Perception, int | None], Awaitable[CommandResult]]
    argument: str = ""
    qq_plugin_enabled: Callable[[ChatPluginTools], bool] | None = None


async def _help(host: Heartbeat, source: Perception, before_id: int | None) -> CommandResult:
    return "可用指令：\n" + command_help(), frozenset()


async def _meme(host: Heartbeat, source: Perception, before_id: int | None) -> CommandResult:
    chat = host._conversation.chat_plugins
    assert chat is not None
    parts = source.content.strip().split(maxsplit=1)
    answer = await chat.meme_result(parts[1]) if len(parts) == 2 else "用法：/梗 词语"
    return answer, frozenset()


async def _clear(
    host: Heartbeat, source: Perception, before_id: int | None, *, hard: bool
) -> CommandResult:
    cleared = await clear_working_memory(host, source, before_id=before_id, hard=hard)
    history = f"本会话最近 {len(cleared)} 条聊天记录"
    summary = "并清除中期滚动摘要" if hard else "保留中期滚动摘要"
    return (
        f"已清除共享短期记忆中的对话、空间浏览和行动结果，以及{history}，{summary}。近期活动和长期记忆保留。",
        cleared,
    )


COMMANDS = {
    "/help": ChatCommand("显示指令列表", _help),
    "/clear_soft": ChatCommand(
        "清除共享短期记忆中的经历和本会话近期聊天上下文，保留中期滚动摘要和近期活动",
        partial(_clear, hard=False),
    ),
    "/clear_hard": ChatCommand(
        "清除共享短期记忆中的经历、本会话近期聊天上下文和中期滚动摘要，保留近期活动",
        partial(_clear, hard=True),
    ),
    "/梗": ChatCommand(
        "查询梗百科（仅 QQ 维护员，需开启查询通用梗和上游词库）",
        _meme,
        "词语",
        ChatPluginTools.meme_command_enabled,
    ),
}


def command_help() -> str:
    """Render the same list for chat and the terminal."""
    return "\n".join(
        f"  {name}{' ' + command.argument if command.argument else ''}  {command.description}"
        for name, command in COMMANDS.items()
    )


def match_command_text(text: str) -> ChatCommand | None:
    """Only commands declaring an argument may have text after the command name."""
    parts = text.split(maxsplit=1)
    command = COMMANDS.get(parts[0]) if parts else None
    return command if command and (len(parts) == 1 or command.argument) else None


def match_command(source: Perception) -> ChatCommand | None:
    """Only the sender's standalone text can invoke a command."""
    if (
        source.attachments
        or source.quoted_message_id
        or any(item.kind != "text" for item in source.components)
    ):
        return None
    return match_command_text(source.content)


def accept_qq_command(host: Heartbeat, source: Perception) -> bool:
    """Sample the foreground before archiving or waking the heartbeat."""
    route = source.route
    inbox = host._platform_inbox
    if (
        source.channel != "qq"
        or source.trust is TrustLevel.UNVERIFIED
        or route is None
        or route.temporary_group_id is not None
        or inbox is None
        or not host.allows_emoji_delivery()
        or not host._is_qq_owner(source.sender_id)
    ):
        return False
    key = ConversationKey.from_perception(source)
    if not inbox.allows(key):
        return False
    if key.kind == "private":
        return key.recipient_id == source.sender_id
    current = host._navigation.current
    viewing = current.key if current is not None else inbox.active_conversation
    return key.kind == "group" and key == viewing


def local_maintainer(source: Perception) -> bool:
    """Only authenticated local channels may submit commands without an inbox original."""
    return (
        source.channel in (WEB_CHANNEL_NAME, "terminal")
        and source.sender_id == WEB_USER_ID
        and source.route is None
        and source.visibility is VisibilityScope.USER_ONLY
        and source.trust is TrustLevel.VERIFIED_USER
    )


async def execute_command(
    host: Heartbeat, command: ChatCommand, source: Perception, message: InboxMessage | None
) -> frozenset[int]:
    """Run in intake order and return cleared QQ IDs to skip in the remainder of this batch."""
    inbox = host._platform_inbox
    route = source.route

    def allowed() -> bool:
        if not host.allows_emoji_delivery() or source.channel not in host._sinks:
            return False
        if message is None:
            return command.qq_plugin_enabled is None and local_maintainer(source)
        if (
            source.channel != "qq"
            or inbox is None
            or route is None
            or route.temporary_group_id is not None
            or message.direction != "archived"
            or message.conversation != ConversationKey.from_perception(source)
            or not inbox.allows(message.conversation)
            or not host._is_qq_owner(source.sender_id)
        ):
            return False
        if route.kind == "private":
            return (
                route.recipient_id == source.sender_id
                and source.trust is TrustLevel.VERIFIED_USER
                and source.visibility is VisibilityScope.USER_ONLY
            )
        return (
            route.kind == "group"
            and source.trust is TrustLevel.VERIFIED_CONTACT
            and source.visibility is VisibilityScope.GROUP
        )

    async def original_current() -> bool:
        assert inbox is not None and message is not None and route is not None
        if command.qq_plugin_enabled is not None:
            chat = host._conversation.chat_plugins
            if chat is None or not await asyncio.to_thread(command.qq_plugin_enabled, chat):
                return False
        original = await asyncio.to_thread(
            inbox.store.find_platform_message,
            message.conversation,
            route.message_id,
            archived_command=True,
        )
        return (
            original is not None
            and original.direction == "archived"
            and original.id == message.id
            and original.perception == source
        )

    try:
        if message is not None and (not allowed() or not await original_current()):
            return frozenset()
        if not allowed():
            return frozenset()
        answer, cleared = await command.run(host, source, message.id if message else None)
    except (sqlite3.Error, WriteGateTimeoutError):
        logger.exception("维护员指令处理失败")
        return frozenset()
    if allowed():
        host._deliver(
            source,
            answer,
            MessageKind.REPLY,
            options=MessageDeliveryOptions(
                can_deliver=allowed, check_qq_source=original_current if message else None
            ),
        )
    return cleared if message is not None else frozenset()


async def answer_qq_plugin(host: Heartbeat, command: ChatCommand, message: InboxMessage) -> None:
    """Keep asynchronous plugin I/O on the channel's callback, outside the beat lock."""
    await execute_command(host, command, message.perception, message)
