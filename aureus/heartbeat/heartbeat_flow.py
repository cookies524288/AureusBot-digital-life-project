"""将心流计算接到心跳已确认的互动与情绪读数。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from aureus.heartbeat.flow import ConversationAffect, ExpressionReading
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.social_observer import social_scope

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


def expression(self: Heartbeat, key: ConversationKey) -> ExpressionReading:
    """读取同一会话的表达调节及心流。"""
    if not (self._flow.enabled or self._flow.coupling_enabled):
        return ExpressionReading()
    levels = self._hormone_levels(()) or {}
    affect = ConversationAffect(
        valence=self._flow.mood_valence,
        joy=levels.get("joy", 0.0),
        surprise=levels.get("surprise", 0.0),
        hurt=levels.get("hurt", 0.0),
        anger=levels.get("anger", 0.0),
        weariness_high=self._weariness.reading(self._clock.now(), key).high,
        fatigue_high=self._reading is not None and self._reading.fatigue.high,
    )
    return ExpressionReading(self._flow.coupling_enabled, self._flow.reading(key, affect), affect)


def note_incoming(self: Heartbeat, target: Perception) -> None:
    """真实来信影响所属会话，平台通知与未验证发件人不计。"""
    if (
        not (self._flow.enabled or self._flow.coupling_enabled)
        or target.trust is TrustLevel.UNVERIFIED
        or (target.route is not None and target.route.message_id.startswith("poke:"))
        or any(part.kind == "reaction" for part in target.components)
    ):
        return
    key = social_scope(target)
    self._flow.observe(key, expression(self, key).affect, incoming=True)


async def refresh(self: Heartbeat) -> None:
    """使用已有长期心情，结算近期会话的新降温。"""
    latest = self._flow.latest
    if not (self._flow.enabled or self._flow.coupling_enabled) or latest is None:
        return
    mood = await self._async_read_mood(None, viewer_is_user=False)
    self._flow.mood_valence = mood.valence if mood is not None else 0.0
    self._flow.update_active_affect(expression(self, latest).affect)
