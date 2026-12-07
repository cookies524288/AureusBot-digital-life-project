"""会话厌倦值的计算与近期已交付对话记录（D338）。"""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from aureus.common import HeartbeatConfig
from aureus.heartbeat.inbox_store import ConversationKey

_STAY_WEIGHT = 0.4
_COLD_WEIGHT = 0.4
_DENSITY_WEIGHT = 0.2

ScopeKind = Literal["group", "private"]
AddressedToMe = Literal["yes", "no", "uncertain"]


@dataclass(frozen=True)
class WearinessReading:
    """单个会话在此刻的互动饱和度。"""

    enabled: bool
    scope_kind: ScopeKind
    level: float = 0.0
    high: bool = False
    stay_seconds: float = 0.0
    recent_turns: int = 0
    cold_ratio: float | None = None
    cold_count: int = 0
    sample_count: int = 0

    def prompt_text(self) -> str:
        """把当前饱和度与高值时的建议交给规划器。"""
        if not self.enabled:
            return ""
        percent = f"{self.level:.0%}"
        if self.scope_kind == "group":
            text = f"当前群聊厌倦值：{percent}（冷落 {self.cold_count}/{self.sample_count}）"
            hint = "。本轮结束后可以考虑转移话题或设置 stay_in_conversation=false 离开休息。"
        else:
            text = f"当前私聊互动饱和度（厌倦值）：{percent}"
            hint = "。你们已经连续聊了挺久，可以自然换个轻松方向或先歇会儿，不必强撑长篇大论。"
        return f"{text}（偏高）{hint}" if self.high else f"{text}。"


def compute_weariness(
    config: HeartbeatConfig,
    scope_kind: ScopeKind,
    *,
    stay_seconds: float = 0.0,
    turn_ages_seconds: Sequence[float] = (),
    cold_samples: Sequence[bool] = (),
) -> WearinessReading:
    """按群聊驻留、冷落和连聊密度，或私聊衰减轮次计算厌倦。"""
    if not config.conversation_weariness_enabled or config.roleplay_mode:
        return WearinessReading(False, scope_kind)
    window = config.conversation_weariness_private_window_seconds
    ages = [max(0.0, age) for age in turn_ages_seconds if age <= window]
    recent_turns = len(ages)
    full_turns = config.conversation_weariness_private_full_turns
    stay = max(0.0, stay_seconds)
    if scope_kind == "private":
        half_life = config.conversation_weariness_private_half_life_seconds
        level = min(1.0, sum(2 ** (-age / half_life) for age in ages) / full_turns)
        return WearinessReading(
            True,
            scope_kind,
            level,
            level >= config.conversation_weariness_high_at,
            stay_seconds=stay,
            recent_turns=recent_turns,
        )
    samples = cold_samples[-config.conversation_weariness_reply_window :]
    cold_count = sum(samples)
    cold_ratio = (
        cold_count / len(samples)
        if len(samples) >= config.conversation_weariness_min_samples
        else 0.0
    )
    level = min(
        1.0,
        _STAY_WEIGHT * min(1.0, stay / config.conversation_weariness_window_seconds)
        + _COLD_WEIGHT * cold_ratio
        + _DENSITY_WEIGHT * min(1.0, recent_turns / full_turns),
    )
    return WearinessReading(
        True,
        scope_kind,
        level,
        level >= config.conversation_weariness_high_at,
        stay_seconds=stay,
        recent_turns=recent_turns,
        cold_ratio=cold_ratio,
        cold_count=cold_count,
        sample_count=len(samples),
    )


class ConversationWearinessTracker:
    """保留当前群驻留冷落样本和各会话短窗口内的有效轮次。"""

    def __init__(self, config: HeartbeatConfig) -> None:
        self._config = config
        self._conversation: ConversationKey | None = None
        self._started_at: datetime | None = None
        self._cold_samples: deque[bool] = deque(maxlen=config.conversation_weariness_reply_window)
        self._turns: deque[tuple[datetime, ConversationKey]] = deque()

    @property
    def conversation(self) -> ConversationKey | None:
        """当前驻留会话。"""
        return self._conversation

    @property
    def enabled(self) -> bool:
        """纯聊天模式和关闭开关时均不追踪。"""
        return self._config.conversation_weariness_enabled and not self._config.roleplay_mode

    def enter(self, conversation: ConversationKey, started_at: datetime) -> None:
        """启用本次群驻留的时间和冷落样本。"""
        if self.enabled:
            self._conversation = conversation
            self._started_at = started_at
            self._cold_samples.clear()

    def leave(self) -> None:
        """结束驻留，留下短窗口里的连聊记录。"""
        self._conversation = None
        self._started_at = None
        self._cold_samples.clear()

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self._config.conversation_weariness_private_window_seconds)
        while self._turns and self._turns[0][0] < cutoff:
            self._turns.popleft()

    def record_reply(
        self,
        conversation: ConversationKey,
        now: datetime,
        *,
        cold_sample: AddressedToMe | None = None,
    ) -> None:
        """已成功交付一轮；同一群驻留才更新规划器判断的冷落样本。"""
        if not self.enabled:
            return
        self._prune(now)
        self._turns.append((now, conversation))
        if (
            conversation == self._conversation
            and conversation.kind == "group"
            and cold_sample is not None
        ):
            self._cold_samples.append(cold_sample != "yes")

    def note_direct_contact(self) -> None:
        """有人接话后将最近一条冷落样本改为已互动。"""
        if self._cold_samples and self._cold_samples[-1]:
            self._cold_samples[-1] = False

    def reading(
        self, now: datetime, conversation: ConversationKey | None = None
    ) -> WearinessReading:
        """读指定会话的厌倦，未指定时读取当前驻留。"""
        conversation = conversation or self._conversation
        if conversation is None:
            return WearinessReading(False, "private")
        scope_kind = "group" if conversation.kind == "group" else "private"
        active = conversation == self._conversation
        if scope_kind == "group" and not active:
            return WearinessReading(False, scope_kind)
        self._prune(now)
        ages = [(now - at).total_seconds() for at, key in self._turns if key == conversation]
        stay = (now - self._started_at).total_seconds() if active and self._started_at else 0.0
        return compute_weariness(
            self._config,
            scope_kind,
            stay_seconds=stay,
            turn_ages_seconds=ages,
            cold_samples=tuple(self._cold_samples) if active else (),
        )

    def prompt_text(self, now: datetime, conversation: ConversationKey | None = None) -> str:
        """返回规划器可见的厌倦提示。"""
        return self.reading(now, conversation).prompt_text()
