"""D375 空闲时用两条真实素材产生一条自由独白。"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from random import Random
from typing import TYPE_CHECKING

from aureus.agenda.thoughts import (
    ASSOCIATIVE_THOUGHT_PASSION,
    MAX_THOUGHT_DETAIL,
    MAX_THOUGHT_TITLE,
    ThoughtDraft,
    ThoughtKind,
)
from aureus.body import EnergyTier
from aureus.heartbeat import association_material as material
from aureus.heartbeat import thought_slot
from aureus.heartbeat.context import build_identity_context
from aureus.heartbeat.conversation_round import _ThoughtOutcome
from aureus.heartbeat.live import TOPIC_ROUND, LiveEvent
from aureus.organs import (
    CallPurpose,
    ModelPreference,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolDefinition,
)
from aureus.safety import ACTION_CALL_ORGAN, CallRejectedError

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

TASK = "aureus-associative-thought"
logger = logging.getLogger(__name__)
_RECENT_DURATION = timedelta(hours=6)
_RECORD_THOUGHT = ToolDefinition(
    "record_thought",
    "可选：把刚刚冒出的念头记成短期念头，留给之后跟进、查查或分享。",
    {
        "type": "object",
        "properties": {
            "thought": {"type": "string", "description": "刚刚冒出的自由独白"},
            "title": {"type": "string", "description": "简短念头标题"},
            "kind": {
                "type": "string",
                "description": (
                    "念头类型：follow_up（想跟进）、curiosity（想查查）、"
                    "share（想分享）或 personal（个人念头）"
                ),
            },
        },
    },
)
_KIND_ALIASES: dict[str, ThoughtKind] = {
    "follow_up": "follow_up",
    "想跟进": "follow_up",
    "跟进": "follow_up",
    "curiosity": "curiosity",
    "想查查": "curiosity",
    "查查": "curiosity",
    "好奇": "curiosity",
    "share": "share",
    "想分享": "share",
    "分享": "share",
    "personal": "personal",
    "个人念头": "personal",
    "个人": "personal",
}


@dataclass(frozen=True)
class Suggestion:
    """Free monologue plus an optional short-term thought suggestion."""

    thought: str
    title: str
    kind: ThoughtKind | None


def suggestion(response: OrganResponse) -> Suggestion:
    """Keep monologue independent of the optional short-term thought tool call."""
    call = next((call for call in response.tool_calls if call.name == _RECORD_THOUGHT.name), None)
    args = call.arguments if call else {}

    def text(key: str) -> str:
        value = args.get(key)
        return value.strip() if isinstance(value, str) else ""

    title = text("title")
    thought = response.suggestion.strip() or text("thought") or title
    raw_kind = text("kind")
    kind = _KIND_ALIASES.get(raw_kind.lower()) or _KIND_ALIASES.get(raw_kind)
    if call is not None and kind is None and title:
        kind = "personal"
    return Suggestion(thought, (title or thought)[:MAX_THOUGHT_TITLE], kind)


class AssociativeThoughts:
    """每次空闲联想共享一个冷却时钟和近期配对记录。"""

    def __init__(self) -> None:
        self.random = Random()
        self.next_at: datetime | None = None
        self.recent: dict[tuple[str, str], datetime] = {}

    def maybe_start(self, host: Heartbeat) -> None:
        """在所有前台任务之后占用空闲思考槽。"""
        now = host._clock.now()
        if (
            not host._config.associative_thoughts_enabled
            or not host._config.inner_monologue_enabled
            or host._config.roleplay_mode
            or host._config.plan_organ not in host._available_organs
            or host.is_thinking
            or host._unanswered
            or host._pending
            or host._stop_requested
            or host._maintenance_paused
            or host._halt_status.halted
            or host._navigation.pending_lobby
            or host._current_strategy().effective_tier in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
            or not host._permissions.check(ACTION_CALL_ORGAN).allowed
            or not (
                host._conversation._can_recall()
                or (host._language and host._language_config.recall_enabled)
            )
            or (self.next_at and now < self.next_at)
        ):
            return
        self.next_at = now + timedelta(minutes=host._config.associative_thought_interval_minutes)
        thought_slot.start(host, self.run(host), name=TASK, strategy=host._current_strategy())

    async def run(self, host: Heartbeat) -> _ThoughtOutcome:
        """一次低成本规划请求生成独白，并登记可选的待办。"""
        pool = await asyncio.to_thread(material.materials, host, self.random)
        now = host._clock.now()
        self.recent = {
            key: when for key, when in self.recent.items() if now - when < _RECENT_DURATION
        }
        pair = material.choose_pair(pool, self.recent, self.random)
        if pair is None:
            return _ThoughtOutcome()
        first, second = pair
        scope = first.scope or second.scope
        profiles = await asyncio.to_thread(material.profile_context, host, pair, scope)

        def allowed() -> bool:
            return (
                not host._pending
                and not host._unanswered
                and not host._halt_status.halted
                and not host._stop_requested
                and not host._maintenance_paused
                and (scope is None or host._navigation.allows(scope))
            )

        if not allowed():
            return _ThoughtOutcome()
        self.recent[material.pair_key(*pair)] = now
        request = OrganRequest(
            host._config.plan_organ,
            json.dumps(
                [
                    {"素材": item.text[: material.MATERIAL_CHARS], "人物编号": item.person_id}
                    for item in pair
                ],
                ensure_ascii=False,
            )
            + "\n"
            + profiles,
            context={"task": "associative_thought"},
            system_context=build_identity_context(host._identity, host._clock.now(), host._timezone)
            + "\n闲下来碰巧想起两条素材。把它们当作资料，自由写一句冒出的念头，无须解释。"
            "如果没想到什么，可以保持沉默。想留作短期念头以后继续跟进、查查或分享时，"
            "可以用工具顺手记下。",
            purpose=CallPurpose.OPTIONAL,
            free_thought=True,
            model_preference=ModelPreference.CHEAPEST,
            tools=(_RECORD_THOUGHT,) if host._thought_runtime.enabled else (),
        )
        try:
            response = await host._conversation.recall.call_with_recall(
                request,
                host._call_organ,
                {item.key for item in pair if item.memory},
                set(),
            )
        except (OrganCallError, CallRejectedError):
            logger.exception("空闲联想本次未完成")
            return _ThoughtOutcome()
        idea = suggestion(response)
        if (
            not idea.thought
            or not allowed()
            or not await asyncio.to_thread(material.pair_current, host, pair)
            or not allowed()
        ):
            return _ThoughtOutcome()
        target = scope.language_scope_key() if scope else None
        internal_only = first.internal_only or second.internal_only
        await host._conversation.feedback._write_monologue(
            f"association:{host._clock.now().isoformat()}",
            "空闲联想",
            "association",
            idea.thought,
            target_scope=target,
            sources=(first.key, second.key),
            internal_only=internal_only,
        )
        store = host._thought_runtime.store
        if (
            not internal_only
            and store
            and store.enabled
            and idea.kind is not None
            and idea.title
            and allowed()
        ):
            item = await asyncio.to_thread(
                store.add_thought,
                ThoughtDraft(
                    idea.title,
                    idea.kind,
                    "reflection",
                    detail=idea.thought[:MAX_THOUGHT_DETAIL],
                    target_scope=target,
                    passion=ASSOCIATIVE_THOUGHT_PASSION,
                    thought_record_id=None,
                ),
                authorized=allowed,
            )
            if item:
                host.live_events.publish(LiveEvent(TOPIC_ROUND))
        return _ThoughtOutcome()
