"""会话心流与表达参数的确定性计算（D342）。"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from aureus.common import BodyConfig, Clock
from aureus.heartbeat.inbox_store import ConversationKey

_QUICK_TURN = timedelta(minutes=3)
_SUPPRESSION = 0.25
_TURN_GAIN = 0.20
_PROMPT_AT = 0.4


@dataclass(frozen=True)
class FlowReading:
    """当前会话的兴致。"""

    level: float = 0.0
    high: bool = False
    label: str = "平常"

    def prompt_text(self) -> str:
        """只有足够明显的兴致才告诉器官。"""
        return "当前和对方聊得挺顺、兴致比较高。" if self.level >= _PROMPT_AT else ""


@dataclass(frozen=True)
class ConversationAffect:
    """同一时刻影响心流和表达的身体、情绪信号。"""

    valence: float = 0.0
    joy: float = 0.0
    # Signed projection for expression only. Attention uses the unsigned concentration.
    surprise: float = 0.0
    hurt: float = 0.0
    anger: float = 0.0
    fatigue_high: bool = False

    @property
    def positive(self) -> float:
        """取最明显的正向表达信号。"""
        return max(0.0, self.valence, self.joy, self.surprise)

    @property
    def negative(self) -> float:
        """取最明显的负向表达信号。"""
        return max(0.0, -self.valence, self.hurt, self.anger, -self.surprise)

    @property
    def cooling(self) -> bool:
        """当前负向情绪是否足以让心流降温。"""
        return max(self.hurt, self.anger) >= 0.45 or self.valence <= -0.35


@dataclass
class _Interaction:
    at: datetime
    incoming: bool
    level: float
    cooling: bool
    read_through: int = 0
    answered_through: int = 0


class ConversationFlowState:
    """只保留近期会话的来往，重启后重新计算。"""

    def __init__(self, clock: Clock, config: BodyConfig | None) -> None:
        self._clock = clock
        self.config = config
        self._interactions: dict[ConversationKey, _Interaction] = {}
        self.mood_valence = 0.0
        self.latest: ConversationKey | None = None

    @property
    def enabled(self) -> bool:
        """是否计算会话兴致。"""
        return self.config is not None and self.config.flow_enabled

    @property
    def coupling_enabled(self) -> bool:
        """是否动态调整外显参数。"""
        return self.config is not None and self.config.emotion_expression_coupling_enabled

    def reading(self, key: ConversationKey, affect: ConversationAffect) -> FlowReading:
        """按时钟衰减，当前负向情绪立即降温。"""
        previous = self._interactions.get(key)
        if not self.enabled or self.config is None or previous is None:
            return FlowReading()
        level = self._decay(previous, self._clock.now())
        if affect.cooling and not previous.cooling:
            level *= _SUPPRESSION
        high = level >= self.config.flow_high_at
        return FlowReading(level, high, "聊得正起劲" if high else "平常")

    def active(self) -> tuple[ConversationKey, ...]:
        """最近仍有连续往来机会的会话。"""
        if not self.enabled:
            return ()
        now = self._clock.now()
        return tuple(
            key for key, event in self._interactions.items() if now - event.at <= _QUICK_TURN
        )

    def observe(
        self,
        key: ConversationKey,
        affect: ConversationAffect,
        *,
        incoming: bool,
        group_message_id: int | None = None,
        directed: bool = False,
    ) -> None:
        """Group reads and receipts share the original inbox ID (D474)."""
        if not self.enabled or self.config is None:
            if self.coupling_enabled:
                self.latest = key
            return
        now = self._clock.now()
        horizon = now - timedelta(minutes=self.config.flow_half_life_minutes * 8)
        self._interactions = {
            scope: event for scope, event in self._interactions.items() if event.at >= horizon
        }
        previous = self._interactions.get(key)
        read = previous.read_through if previous else 0
        answered = previous.answered_through if previous else 0
        level = self._decay(previous, now) if previous else 0.0
        quick = previous is not None and now - previous.at <= _QUICK_TURN
        if key.kind == "group":
            if group_message_id is None:
                return
            if incoming:
                if group_message_id <= read:
                    return
                read = group_message_id
                # A directed read replaces ordinary evidence, never stacks with it.
                limit = min(_TURN_GAIN, self.config.flow_high_at / 2)
                increment = max(0.0, (limit if directed else limit / 2) - level)
            else:
                if not answered < group_message_id <= read:
                    return
                answered = group_message_id
                increment = _TURN_GAIN if quick else 0.0
        else:
            increment = (
                _TURN_GAIN if quick and (incoming or (previous and previous.incoming)) else 0.0
            )
            if incoming and previous is not None and not previous.incoming:
                increment += 0.24 * max(0.0, affect.valence, affect.joy)
        self.latest = key
        if affect.cooling:
            increment *= _SUPPRESSION
        if affect.cooling and (previous is None or not previous.cooling):
            level *= _SUPPRESSION
        self._interactions[key] = _Interaction(
            now,
            incoming,
            min(1.0, level + increment),
            affect.cooling,
            read,
            answered,
        )

    def update_affect(self, key: ConversationKey, affect: ConversationAffect) -> None:
        """将负向情绪的一次新变化结算到状态，读取不改写。"""
        event = self._interactions.get(key)
        if event is not None and event.cooling != affect.cooling:
            if affect.cooling:
                event.level *= _SUPPRESSION
            event.cooling = affect.cooling

    def update_active_affect(self, affect: ConversationAffect) -> None:
        """全局负向情绪转变同时作用于还保留的各会话。"""
        for key in self._interactions:
            self.update_affect(key, affect)

    def _decay(self, previous: _Interaction, now: datetime) -> float:
        assert self.config is not None
        minutes = max(0.0, (now - previous.at).total_seconds() / 60)
        return previous.level * 0.5 ** (minutes / self.config.flow_half_life_minutes)


@dataclass(frozen=True)
class ExpressionReading:
    """同一轮使用的表达调节，关闭时返回原参数。"""

    enabled: bool = False
    flow: FlowReading = FlowReading()
    affect: ConversationAffect = ConversationAffect()

    def pace(self, base: float) -> float:
        """沿用昼夜和厌倦产生的原始倍率。"""
        if not self.enabled:
            return max(0.75, min(1.8, base))
        # Fatigue restrains outward effort without rewriting the history of interest (D475).
        if self.affect.fatigue_high:
            return min(1.8, max(0.75, base + 0.22))
        return min(
            1.8,
            max(
                0.65,
                base
                - 0.22 * self.flow.level
                - 0.12 * self.affect.positive
                + 0.22 * self.affect.negative,
            ),
        )

    def emoji_threshold(self, base: float) -> float:
        """Keep the configured automatic follow-up threshold as a floor (D532)."""
        if not self.enabled:
            return base
        positive, negative = self._emoji_signals()
        return min(1.0, max(base, base - 0.06 * positive + 0.08 * negative))

    def emoji_cooldown(self, seconds: float) -> float:
        """按同一组信号调节冷却。"""
        if not self.enabled:
            return seconds
        positive, negative = self._emoji_signals()
        return seconds * (1 - 0.3 * positive + 0.5 * negative)

    def _emoji_signals(self) -> tuple[float, float]:
        return (
            max(self.flow.level, self.affect.positive),
            max(self.affect.negative, float(self.affect.fatigue_high)),
        )

    @property
    def skip_emoji(self) -> bool:
        """明显低落且疲劳时跳过可选表情追发。"""
        return self.enabled and self.affect.fatigue_high and self.affect.negative >= 0.8

    def max_segments(self, maximum: int) -> int:
        """高疲劳时只发一个气泡。"""
        if not self.enabled:
            return maximum
        if self.affect.fatigue_high:
            return 1
        return min(maximum, 2) if self.affect.cooling else maximum

    def interest_hint(self) -> str:
        """Keep both organs aware of interest even when effort is limited."""
        if self.enabled and self.affect.fatigue_high:
            if self.flow.high or self.flow.prompt_text():
                return "对话题仍有兴致，但精力有限。"
            return "当前精力有限。"
        return self.flow.prompt_text()

    def replyer_hint(self, maximum: int) -> str:
        """让回复器看到和最终分段一致的表达倾向。"""
        if not self.enabled:
            return ""
        if self.affect.fatigue_high:
            return "尽量简短一句说完。"
        limit = self.max_segments(maximum)
        if limit < maximum:
            return "简短些，最多分成两条。"
        if limit >= 3 and (self.flow.high or self.affect.positive >= 0.6):
            return "聊得兴起，可以自然拆成两三句短话发。"
        return ""
