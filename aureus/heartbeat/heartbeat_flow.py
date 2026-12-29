"""将心流计算接到心跳已确认的互动与情绪读数。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from aureus.heartbeat.flow import ConversationAffect, ExpressionReading
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.social_observer import social_scope

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _Heard
    from aureus.heartbeat.main_loop import Heartbeat


def expression(self: Heartbeat, key: ConversationKey) -> ExpressionReading:
    """读取同一会话的表达调节及心流。"""
    if not (self._flow.enabled or self._flow.coupling_enabled):
        return ExpressionReading()
    levels = self._hormone_levels(()) or {}
    affect = ConversationAffect(
        valence=self._flow.mood_valence,
        joy=levels.get("joy", 0.0),
        surprise=self._hormones.surprise_for_expression(self._clock.now())
        if self._hormones
        else 0.0,
        hurt=levels.get("hurt", 0.0),
        anger=levels.get("anger", 0.0),
        fatigue_high=self._reading is not None and self._reading.fatigue.high,
    )
    return ExpressionReading(self._flow.coupling_enabled, self._flow.reading(key, affect), affect)


def _eligible(self: Heartbeat, target: Perception) -> bool:
    return (
        (self._flow.enabled or self._flow.coupling_enabled)
        and target.trust is not TrustLevel.UNVERIFIED
        and not (target.route is not None and target.route.message_id.startswith("poke:"))
        and not any(part.kind in ("reaction", "poke") for part in target.components)
    )


def note_incoming(self: Heartbeat, target: Perception) -> None:
    """Only private conversations gain interest at arrival."""
    if (target.route and target.route.kind == "group") or not _eligible(self, target):
        return
    key = social_scope(target)
    self._flow.observe(key, expression(self, key).affect, incoming=True)


def note_group_read(
    self: Heartbeat, message: InboxMessage, heard: _Heard, *, directed: bool
) -> None:
    """Credit the original unread snapshot, excluding stale context and notices."""
    key = message.conversation
    stale_after = self._config.inbox_stale_message_seconds
    if (
        key.kind != "group"
        or message.direction != "incoming"
        or message.status != "unread"
        or not _eligible(self, message.perception)
        or (
            stale_after > 0
            and (self._clock.now() - heard.record.timestamp).total_seconds() > stale_after
        )
    ):
        return
    self._flow.observe(
        key,
        expression(self, key).affect,
        incoming=True,
        group_message_id=message.id,
        directed=directed,
    )


def note_group_reply(self: Heartbeat, key: ConversationKey, heard: _Heard) -> None:
    """Only a confirmed response to a real group message can earn a turn."""
    message_id = heard.record.metadata.get("inbox_message_id")
    if key.kind == "group" and type(message_id) is int and _eligible(self, heard.perception):
        self._flow.observe(
            key, expression(self, key).affect, incoming=False, group_message_id=message_id
        )


async def refresh(self: Heartbeat) -> None:
    """使用已有长期心情，结算近期会话的新降温。"""
    latest = self._flow.latest
    if not (self._flow.enabled or self._flow.coupling_enabled) or latest is None:
        return
    mood = await self._async_read_mood(None, viewer_is_user=False)
    self._flow.mood_valence = mood.valence if mood is not None else 0.0
    self._flow.update_active_affect(expression(self, latest).affect)
