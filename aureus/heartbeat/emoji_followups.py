"""正文与平台回执各自到达后，只把仍合适的一张晚到表情交给原出站队列。"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from aureus.common import Clock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.reply_outbox import EmojiReplyPart

type Selection = asyncio.Task[EmojiReplyPart | None]
type StartSelection = Callable[[], Selection | None]


@dataclass(frozen=True)
class FollowupPolicy:
    """回复后补图的时间与冷却门槛；概率由调用方抽取。"""

    enabled: bool
    probability: float
    quiet_seconds: float
    cooldown_seconds: float
    round_window_seconds: float
    had_emoji_window_seconds: float

    def consider(self, context: "FollowupContext") -> bool:
        """返回当前回执上下文是否通过确定性补发门槛。"""
        if not self.enabled or self.probability <= 0 or context.text_segments <= 0:
            return False
        if context.meant_emoji or context.had_emoji or context.now >= context.round_deadline:
            return False
        if context.now - context.last_outbound_at < timedelta(seconds=self.quiet_seconds):
            return False
        return context.last_emoji_at is None or context.now - context.last_emoji_at >= timedelta(
            seconds=self.cooldown_seconds
        )


@dataclass(frozen=True)
class FollowupContext:
    """一轮正文完成回执后用于决定是否抽取补图的材料。"""

    conversation: ConversationKey
    text_segments: int
    meant_emoji: bool
    had_emoji: bool
    last_emoji_at: datetime | None
    last_outbound_at: datetime
    round_deadline: datetime
    now: datetime


@dataclass(eq=False)
class StickerRound:
    """一次补图需要等齐的正文回执、合适期限和选图结果。"""

    record_id: int
    window_seconds: float
    permitted: Callable[[], bool]
    deliver: Callable[[EmojiReplyPart], None]
    start: StartSelection | None
    selection: Selection | None
    remaining: int
    quiet_remaining: Callable[[], float] | None = None
    started_at: datetime | None = None

    @property
    def deadline(self) -> datetime | None:
        """第一段交给通道时才开始计轮次时限。"""
        if self.started_at is None:
            return None
        return self.started_at + timedelta(seconds=self.window_seconds)


class StickerFollowups:
    """每个会话至多保留一张未送出的补图，不阻塞正文或下一轮。"""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.active: dict[ConversationKey, StickerRound] = {}
        self._selection_tasks: set[Selection] = set()

    def add(self, key: ConversationKey, item: StickerRound) -> Callable[[int | None, bool], None]:
        """登记新一轮并返回逐段回执处理器；任何一段失败都不补图。"""
        self.cancel(key)
        self.active[key] = item
        if item.selection is not None:
            self._watch(key, item)

        def settled(segment: int | None, success: bool) -> None:
            if segment is None or self.active.get(key) is not item:
                return
            if not success:
                self.cancel(key)
                return
            item.remaining -= 1
            asyncio.get_running_loop().call_soon(self._check, key, item)

        return settled

    def _watch(self, key: ConversationKey, item: StickerRound) -> None:
        assert item.selection is not None
        self._selection_tasks.add(item.selection)

        def settled(selection: Selection) -> None:
            self._selection_tasks.discard(selection)
            if not selection.cancelled():
                selection.exception()
            self._check(key, item)

        item.selection.add_done_callback(settled)

    def _check(self, key: ConversationKey, item: StickerRound) -> None:
        if self.active.get(key) is not item:
            return
        if (
            item.deadline is not None and self.clock.now() >= item.deadline
        ) or not item.permitted():
            self.cancel(key)
            return
        if item.remaining:
            return
        if item.quiet_remaining is not None and item.quiet_remaining() > 0:
            return
        if item.selection is None and item.start is not None:
            item.selection, item.start = item.start(), None
            if item.selection is not None:
                self._watch(key, item)
        if item.selection is not None and not item.selection.done():
            return
        self.active.pop(key)
        if (
            item.selection is not None
            and not item.selection.cancelled()
            and not item.selection.exception()
            and (emoji := item.selection.result()) is not None
        ):
            item.deliver(emoji)

    def seconds_until_due(self) -> float:
        """计入安静窗口和轮次期限，让心跳不必等下一次常规拍。"""
        now = self.clock.now()
        times = [
            max(0.0, (deadline - now).total_seconds())
            for item in self.active.values()
            if (deadline := item.deadline) is not None
        ]
        for item in self.active.values():
            if not item.remaining and item.quiet_remaining is not None:
                remaining = item.quiet_remaining()
                if remaining > 0:
                    times.append(remaining)
        return min(times, default=float("inf"))

    def note_started(self, key: ConversationKey, record_id: int) -> None:
        """只启动与待补图同一草稿的第一段；前一轮不启动后一轮的时钟。"""
        item = self.active.get(key)
        if item is not None and item.record_id == record_id and item.started_at is None:
            item.started_at = self.clock.now()

    def tick(self) -> None:
        """依项目时钟复查回执、选图和会话权限。"""
        for key, item in tuple(self.active.items()):
            self._check(key, item)

    def cancel(self, key: ConversationKey) -> None:
        """在插话或放弃会话时取消其尚未送出的表情。"""
        item = self.active.pop(key, None)
        if item is not None and item.selection is not None:
            item.selection.cancel()

    def clear(self) -> None:
        """停机或急停时取消所有会话尚未送出的表情。"""
        for key in tuple(self.active):
            self.cancel(key)

    async def wait(self) -> None:
        """关停时等待已取消的选图退出，随后才能释放数据库和器官。"""
        if self._selection_tasks:
            await asyncio.gather(*self._selection_tasks, return_exceptions=True)
