"""One foreground round's verified local dictionary reads (D534–D535)."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, Self

from aureus.attention.experience import FocusChangedError
from aureus.heartbeat.chat_capabilities import format_meme_result
from aureus.heartbeat.chat_plugins import ChatPluginTools, MemeMatch
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import MessageRoute, same_image_source
from aureus.heartbeat.tool_result_store import ToolReceipt

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_context import ConversationContext
    from aureus.heartbeat.conversation_round import _Heard, _ReplyJob, _RoundRecall
    from aureus.heartbeat.session_notes import SessionSettingsStore

logger = logging.getLogger(__name__)
MEME_GUIDANCE = (
    "没有查询依据时，别说查过、词库没有或插件坏了。以本轮查询结果为准，"
    "词条仅供参考，结合语境自然接话，不必复述。没把握可以坦白说不知道。"
)
MEME_HEADING = "【梗百科·本轮查询】"
_MAX_TERMS = 2
_MAX_REFERENCE = 1200
_MAX_TOOL_TEXT = 4000
_OUTCOME = {"hit": "命中", "miss": "未命中", "failed": "查询失败"}


@dataclass(frozen=True)
class MemeQuery:
    """A trimmed, otherwise exact term for an existing incoming handle."""

    keyword: str
    target_record_id: int


@dataclass(frozen=True)
class MemeObservation:
    """An actual result, independent of the length of its Planner preview."""

    query: MemeQuery
    outcome: Literal["hit", "miss", "failed"]
    match: MemeMatch | None = None


class MemeReceipt(ToolReceipt):
    """Commit a staged result only after the loop's post-read permission check."""

    observation: MemeObservation
    accept: Callable[[], None]

    def __new__(cls, text: str, observation: MemeObservation, accept: Callable[[], None]) -> Self:
        """Keep the query and entry out of both activity summaries."""
        status = "failed" if observation.outcome == "failed" else "completed"
        result = super().__new__(cls, text, status, detail=_OUTCOME[observation.outcome])
        result.observation = observation
        result.accept = accept
        return result


def _quoted(value: str, limit: int) -> str:
    # JSON protects quotes and line breaks. Escape section, role and media delimiters too.
    parts: list[str] = []
    remaining = limit - 2
    for char in value:
        if char in "【】[]<>":
            char = f"\\u{ord(char):04x}"
        elif char in '"\\' or unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}:
            char = json.dumps(char)[1:-1]
        if len(char) > remaining:
            if not remaining:
                parts.pop()
            parts.append("…")
            break
        parts.append(char)
        remaining -= len(char)
    return '"' + "".join(parts) + '"'


def _row(item: MemeObservation, limit: int) -> str:
    result = _OUTCOME[item.outcome]
    line = f"{result}：查询={_quoted(item.query.keyword, _MAX_TOOL_TEXT)}"
    if item.outcome == "failed":
        return line + "，本次未能完成查询。"
    if item.match is None:
        return line + "，本次在当前可用的本地词库中未找到匹配词条。"
    entry = item.match.entry
    line += f"，词条={_quoted(entry.title, _MAX_TOOL_TEXT)}"
    room = limit - len(line) - len("，用法=，来源=")
    if room < 6:
        return ""
    source = _quoted(entry.source, max(3, room // 4))
    usage = _quoted(entry.usage, room - len(source))
    return f"{line}，用法={usage}，来源={source}"


def render_memes(observations: Sequence[MemeObservation]) -> tuple[str, ...]:
    """Bound the newest distinct terms, including Section's double line breaks."""
    available = _MAX_REFERENCE - len(MEME_HEADING)
    rows: list[str] = []
    recent = observations[:_MAX_TERMS]
    for index, item in enumerate(recent):
        share = available // (len(recent) - index) - 2
        row = _row(item, share) or _row(item, available - 2)
        if row and len(row) + 2 <= available:
            rows.append(row)
            available -= len(row) + 2
    return tuple(rows)


@dataclass(frozen=True)
class MemeSource:
    """Carry only revocable permission dependencies beyond a foreground round."""

    chat: ChatPluginTools
    session: str
    key: ConversationKey
    target: _Heard
    catalog: bool = False

    def require_current(
        self, context: ConversationContext, settings: SessionSettingsStore | None
    ) -> None:
        """Check the original, including text edits, in the same off-loop read."""
        source = self.target.perception
        route = source.route
        history = context.platform_history
        if (
            not route
            or ConversationKey.from_perception(source) != self.key
            or not self.chat.config.chat_meme_lookup_enabled
            or not history
            or not history.permits(self.key)
            or (settings and not settings.enabled(self.session))
            or not self.chat.permitted(source)
            or (self.catalog and not self.chat.meme_command_enabled())
        ):
            raise FocusChangedError("本轮梗百科查询权限已变化")
        original = self.chat.inbox.find_platform_message(self.key, route.message_id)
        if (
            not original
            or not same_image_source(original.perception, source, allow_renames=True)
            or not context.source_available(
                self.target, originals={(self.key, route.message_id): original}
            )
        ):
            raise FocusChangedError("本轮梗百科查询原件已变化")


type MemeCache = dict[tuple[MessageRoute, MemeQuery], MemeObservation]


async def read_meme(
    query: MemeQuery,
    *,
    chat: ChatPluginTools,
    context: ConversationContext,
    settings: SessionSettingsStore | None,
    job: _ReplyJob,
    recall: _RoundRecall,
    legacy: bool = False,
) -> MemeReceipt:
    """Stage one read for a verified target. A repeat still has to pass all grants."""
    target = job.reply_targets.get(query.target_record_id)
    if (
        not target
        or not target.perception.route
        or not job.history_route
        or target.perception.visibility is not job.history_visibility
    ):
        raise FocusChangedError("本轮梗百科查询目标已失效")
    key = target.perception.route, query
    observation = recall.memes.get(key)
    source = MemeSource(
        chat,
        job.session_scope,
        job.history_route,
        target,
        catalog=bool(observation and observation.match and observation.match.kind == "catalog"),
    )
    await asyncio.to_thread(source.require_current, context, settings)
    if observation is None:
        try:
            match = await chat.lookup_meme_entry(query.keyword)
        except TimeoutError:
            raise
        except (sqlite3.Error, OSError):
            logger.warning("本次本地梗百科查询失败", exc_info=True)
            observation = MemeObservation(query, "failed")
        else:
            observation = MemeObservation(query, "hit" if match else "miss", match)
            if match and match.kind == "catalog":
                source = replace(source, catalog=True)
        await asyncio.to_thread(source.require_current, context, settings)
    match = observation.match

    def accept() -> None:
        recall.memes.pop(key, None)
        recall.memes[key] = observation
        if source not in recall.meme_sources:
            recall.meme_sources = (*recall.meme_sources, source)

    text = (
        format_meme_result(match.entry if match else None)
        if legacy and observation.outcome != "failed"
        else _row(observation, _MAX_TOOL_TEXT)
    )
    return MemeReceipt(text, observation, accept)
