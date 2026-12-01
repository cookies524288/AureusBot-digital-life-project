"""群聊驻留无聊值的纯计算和临时会话状态（D250）。"""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from aureus.common import HeartbeatConfig
from aureus.heartbeat.inbox_store import ConversationKey

TIME_WEIGHT = 0.5
COLD_WEIGHT = 0.5


@dataclass(frozen=True)
class BoredomReading:
    """单次会话无聊值计算结果。"""

    enabled: bool
    level: float
    high: bool
    stay_seconds: float
    time_score: float
    cold_count: int
    sample_count: int
    cold_ratio: float

    def prompt_text(self) -> str:
        """格式化 Planner 可见的内部状态与可选软建议。"""
        if not self.enabled:
            return ""
        text = (
            f"会话无聊值：{self.level:.2f}（驻留 {self.stay_seconds:.0f} 秒，"
            f"时间项 {self.time_score:.2f}；最近已交付回复冷落 "
            f"{self.cold_count}/{self.sample_count}，"
            f"冷落项 {self.cold_ratio:.2f}）。"
        )
        if self.high:
            text += "本轮结束后可以考虑 stay_in_conversation=false。"
        return text


def compute_boredom(
    stay_seconds: float,
    cold_samples: Sequence[bool],
    config: HeartbeatConfig,
) -> BoredomReading:
    """按停留时间和最近已交付回复计算群聊无聊值。"""
    if not config.conversation_boredom_enabled:
        return BoredomReading(False, 0.0, False, 0.0, 0.0, 0, 0, 0.0)
    stay = max(0.0, stay_seconds)
    time_score = min(1.0, stay / config.conversation_boredom_window_seconds)
    samples = tuple(cold_samples[-config.conversation_boredom_reply_window :])
    sample_count = len(samples)
    cold_count = sum(samples)
    cold_ratio = (
        cold_count / sample_count
        if sample_count >= config.conversation_boredom_min_samples
        else 0.0
    )
    level = TIME_WEIGHT * time_score + COLD_WEIGHT * cold_ratio
    return BoredomReading(
        enabled=True,
        level=level,
        high=level >= config.conversation_boredom_high_at,
        stay_seconds=stay,
        time_score=time_score,
        cold_count=cold_count,
        sample_count=sample_count,
        cold_ratio=cold_ratio,
    )


class ConversationBoredomTracker:
    """只追踪当前驻留会话，不持久化历史样本。"""

    def __init__(self, config: HeartbeatConfig) -> None:
        self._config = config
        self._conversation: ConversationKey | None = None
        self._started_at: datetime | None = None
        self._cold_samples: deque[bool] = deque(maxlen=config.conversation_boredom_reply_window)

    @property
    def conversation(self) -> ConversationKey | None:
        """当前被跟踪的会话。"""
        return self._conversation

    def enter(self, conversation: ConversationKey, started_at: datetime) -> None:
        """开始追踪一次驻留，并清空上一会话样本。"""
        self._conversation = conversation
        self._started_at = started_at
        self._cold_samples.clear()

    def leave(self) -> None:
        """结束驻留并清除所有临时状态。"""
        self._conversation = None
        self._started_at = None
        self._cold_samples.clear()

    def record_reply(self, addressed_to_me: Literal["yes", "no", "uncertain"] | None) -> None:
        """记录一条已交付回复的 Planner 对象判断。"""
        if (
            self._conversation is None
            or self._conversation.kind != "group"
            or addressed_to_me is None
            or not self._config.conversation_boredom_enabled
        ):
            return
        self._cold_samples.append(addressed_to_me != "yes")

    def note_direct_contact(self) -> None:
        """将最近一条冷落回复改为已互动，不增加样本。"""
        if (
            self._conversation is not None
            and self._conversation.kind == "group"
            and self._cold_samples
            and self._cold_samples[-1]
        ):
            self._cold_samples[-1] = False

    def reading(self, now: datetime) -> BoredomReading:
        """按假时钟提供的当前时间生成读数。"""
        if (
            self._conversation is None
            or self._conversation.kind != "group"
            or self._started_at is None
        ):
            return BoredomReading(False, 0.0, False, 0.0, 0.0, 0, 0, 0.0)
        stay_seconds = max(0.0, (now - self._started_at).total_seconds())
        return compute_boredom(stay_seconds, tuple(self._cold_samples), self._config)

    def prompt_text(self, now: datetime) -> str:
        """返回当前状态的 Planner 文本；未启用或非群聊时为空。"""
        return self.reading(now).prompt_text()
