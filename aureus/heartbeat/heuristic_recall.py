"""启发式召回的会话级异步预取缓存（D176）。"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from aureus.common import Clock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.recall import heuristic_keywords
from aureus.memory import MemoryHit
from aureus.timeline import TimelineRecord

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PersonProfileSummary:
    """当前会话中已认识人物的简略画像。"""

    person_id: int
    name: str
    text: str


@dataclass(frozen=True)
class HeuristicRecallPayload:
    """检索器返回的记忆与人物资料，不包含提示词格式化结果。"""

    memories: tuple[MemoryHit, ...] = ()
    profiles: tuple[PersonProfileSummary, ...] = ()


@dataclass(frozen=True)
class HeuristicRecallResult:
    """按会话和本批消息 ID 标记的预取结果。"""

    words: tuple[str, ...]
    memories: tuple[MemoryHit, ...]
    profiles: tuple[PersonProfileSummary, ...]
    message_ids: tuple[int, ...]
    created_at: datetime


type RecallLoader = Callable[
    [tuple[str, ...], tuple[TimelineRecord, ...]], Awaitable[HeuristicRecallPayload]
]


@dataclass
class _PendingPrefetch:
    message_ids: tuple[int, ...]
    task: asyncio.Task[HeuristicRecallResult | None]


class HeuristicRecallPrefetch:
    """每个会话只保留最新消息批次的一个预取任务或结果。"""

    def __init__(self, clock: Clock, *, max_conversations: int = 4) -> None:
        if max_conversations < 1:
            raise ValueError("max_conversations 必须至少为 1")
        self._clock = clock
        self._max_conversations = max_conversations
        self._pending: OrderedDict[ConversationKey, _PendingPrefetch] = OrderedDict()

    def start(
        self,
        conversation: ConversationKey,
        messages: Sequence[TimelineRecord],
        loader: RecallLoader,
    ) -> None:
        """有回忆提示时立即预取；同批重复通知复用在途任务或结果。"""
        latest: dict[int, TimelineRecord] = {}
        for message in messages:
            latest[message.id] = message
        batch = tuple(latest[key] for key in sorted(latest))
        if not batch:
            self.cancel(conversation)
            return
        words = heuristic_keywords(batch)
        if not words:
            self.cancel(conversation)
            return

        current = self._pending.get(conversation)
        message_ids = tuple(message.id for message in batch)
        if current is not None and current.message_ids == message_ids:
            self._pending.move_to_end(conversation)
            return
        self.cancel(conversation)
        task = asyncio.create_task(self._load(words, batch, message_ids, loader))
        self._pending[conversation] = _PendingPrefetch(message_ids, task)
        while len(self._pending) > self._max_conversations:
            _, evicted = self._pending.popitem(last=False)
            evicted.task.cancel()
            logger.debug("淘汰会话启发式预取缓存")

    def take_ready(
        self, conversation: ConversationKey, message_ids: Sequence[int]
    ) -> HeuristicRecallResult | None:
        """仅在同一消息 ID 批次已完成时取走结果；不会等待检索。"""
        pending = self._pending.get(conversation)
        if pending is None or pending.message_ids != tuple(message_ids) or not pending.task.done():
            return None
        self._pending.pop(conversation)
        if pending.task.cancelled():
            return None
        return pending.task.result()

    def cancel(self, conversation: ConversationKey) -> None:
        """使当前会话的结果失效并取消仍在等待的任务。"""
        pending = self._pending.pop(conversation, None)
        if pending is not None:
            pending.task.cancel()

    def cancel_all(self) -> None:
        """关闭或急停时使所有未消费结果失效。"""
        for pending in self._pending.values():
            pending.task.cancel()
        self._pending.clear()

    async def _load(
        self,
        words: tuple[str, ...],
        messages: tuple[TimelineRecord, ...],
        message_ids: tuple[int, ...],
        loader: RecallLoader,
    ) -> HeuristicRecallResult | None:
        try:
            payload = await loader(words, messages)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("启发式召回预取失败，原因类型：%s", type(error).__name__)
            return None
        return HeuristicRecallResult(
            words,
            payload.memories,
            payload.profiles,
            message_ids,
            self._clock.now(),
        )
