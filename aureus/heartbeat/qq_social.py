"""QQ 随机动作按会话保存短期回执和成功冷却（D171）。"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from aureus.common import HeartbeatConfig
from aureus.heartbeat.inbox_store import ConversationKey


@dataclass
class SocialReceipts:
    """安静窗口使用实际收到的回执；两种随机冷却各自独立。"""

    outbound_at: datetime | None = None
    emoji_at: datetime | None = None
    image_cooldown_at: datetime | None = None
    reaction_cooldown_at: datetime | None = None
    incoming_at: datetime | None = None
    latest_incoming: int = 0

    def image_ready(self, now: datetime, seconds: float) -> bool:
        """随机补图与斗图共用一次成功时间。"""
        return self.image_cooldown_at is None or now - self.image_cooldown_at >= timedelta(
            seconds=seconds
        )

    def reaction_ready(self, now: datetime, seconds: float) -> bool:
        """原生贴表情的随机冷却不影响图片动作。"""
        return self.reaction_cooldown_at is None or now - self.reaction_cooldown_at >= timedelta(
            seconds=seconds
        )


class QQSocialReceipts:
    """为咨询和计时保留会话的短期回执，不把随机决定写进历史。"""

    def __init__(self, config: HeartbeatConfig) -> None:
        self._items: dict[ConversationKey, SocialReceipts] = {}
        self._config = config

    @property
    def _max_age(self) -> timedelta:
        """补图、斗图和贴表情各自的窗口都可能随保存而改变。"""
        config = self._config
        return timedelta(
            seconds=max(
                config.qq_emoji_followup_round_window_seconds,
                config.qq_emoji_followup_seconds,
                config.qq_emoji_followup_quiet_seconds,
                config.qq_emoji_had_emoji_window_seconds,
                config.qq_emoji_followup_cooldown_seconds,
                config.effective_qq_emoji_duel_cooldown_seconds,
                config.qq_emoji_duel_window_seconds,
                config.qq_reaction_cooldown_seconds,
            )
        )

    def get(self, key: ConversationKey) -> SocialReceipts:
        """返回当前会话的时间状态，不因读取而创建记录。"""
        return self._items.get(key) or SocialReceipts()

    def note(self, key: ConversationKey, now: datetime, *, emoji: bool, action: str = "") -> None:
        """只由平台成功回执提交；明确安排的动作不占用随机冷却。"""
        state = self._items.setdefault(key, SocialReceipts())
        state.outbound_at = now
        if emoji:
            state.emoji_at = now
        if action in {"followup", "duel"}:
            state.image_cooldown_at = now
        elif action == "reaction":
            state.reaction_cooldown_at = now

    def note_incoming(self, key: ConversationKey, identifier: int, now: datetime) -> None:
        """送前护栏用已经入库的消息编号复核这一轮是否被新来信打断。"""
        state = self._items.setdefault(key, SocialReceipts())
        state.incoming_at = now
        state.latest_incoming = max(identifier, state.latest_incoming)

    def prune(self, now: datetime) -> None:
        """清掉所有时间窗口均已过期的会话。"""
        cutoff = now - self._max_age
        for key, state in tuple(self._items.items()):
            last_activity = max(
                timestamp
                for timestamp in (state.outbound_at, state.incoming_at)
                if timestamp is not None
            )
            if last_activity < cutoff:
                del self._items[key]

    def prune_unreferenced(
        self, now: datetime, active: set[ConversationKey], known: set[ConversationKey]
    ) -> None:
        """心跳登记活跃路由并移除已不需要保留的近期时间状态。"""
        cutoff = now - self._max_age
        self._items = {
            key: state
            for key, state in self._items.items()
            if key in active
            or key in known
            or any(
                timestamp is not None and timestamp >= cutoff
                for timestamp in (state.outbound_at, state.incoming_at)
            )
        }
