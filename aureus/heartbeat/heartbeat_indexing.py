"""后台索引轮转、预算与取消处理（D312）。"""

from __future__ import annotations

import logging
from asyncio import sleep
from functools import partial
from typing import TYPE_CHECKING

from aureus.heartbeat import (
    language_runner,
)
from aureus.heartbeat.background_tasks import IndexBatch, IndexKind, IndexSupervisor
from aureus.heartbeat.live import (
    RESOURCE_EMOJI,
    RESOURCE_EXPRESSION,
    RESOURCE_IMAGES,
    TOPIC_RESOURCES,
    LiveEvent,
)
from aureus.organs import (
    OrganCallError,
)
from aureus.safety import (
    BudgetExceededError,
    EnergyDepletedError,
    RunawayBlockedError,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


# 后台索引构建（D125）：连续这么多轮没有任何进展就暂停到下一轮，避免对着坏数据空转。
_INDEX_BUILD_MAX_STALLED_ROUNDS = 3


# 网关因预算或精力拒绝后至少等这么久再试；心跳本身每拍也会重新检查。
_INDEXING_REJECTED_PAUSE_SECONDS = 300.0


_INDEX_EXPRESSION: IndexKind = "expression"
# Tag and image batches share one resource but take separate turns.
_INDEX_EMOJI: IndexKind = "emoji_cache"
_INDEX_EMOJI_IMAGES: IndexKind = "emoji_images"
_INDEX_IMAGES: IndexKind = "images"
_INDEX_KNOWLEDGE: IndexKind = "knowledge"


# 索引种类对应网页上的资源名；每建成一批就让对应页面的缓存失效（3.43）。
_RESOURCE_BY_INDEX = {
    _INDEX_EXPRESSION: RESOURCE_EXPRESSION,
    _INDEX_EMOJI: RESOURCE_EMOJI,
    _INDEX_EMOJI_IMAGES: RESOURCE_EMOJI,
    _INDEX_IMAGES: RESOURCE_IMAGES,
}


def start_image_work(self: Heartbeat) -> None:
    """Local acquisition requires neither an embedding provider nor auto-indexing."""
    worker = self.image_memory
    history = self.image_history
    if (
        not worker
        or not (worker.due() or (history and history.due()))
        or self._stop_requested
        or self._maintenance_paused
        or self._halt_status.halted
    ):
        return

    async def build() -> None:
        processed = await worker.run_slice() if worker.due() else 0
        if history and history.due():
            processed += await history.run_slice()
        if processed:
            self.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_IMAGES}))

    self._image_lifecycle.start(build)


def _can_label_emoji(self: Heartbeat) -> bool:
    """只在视觉路线可用、当前无聊天工作时用安全网关整理旧表情。"""
    return "vlm" in self._available_organs and not (
        self._stop_requested
        or self._maintenance_paused
        or self._halt_status.halted
        or self._pending
        or self._unanswered
        or self._thought is not None
    )


def _can_maintain_language(self: Heartbeat) -> bool:
    """只在没有聊天工作或停机状态时整理习得语言。"""
    return not (
        self._stop_requested
        or self._maintenance_paused
        or self._halt_status.halted
        or self._pending
        or self._unanswered
        or self._thought is not None
    )


def _cancel_language_maintenance(self: Heartbeat) -> None:
    if self._language_maintenance is not None:
        self._language_maintenance.cancel()


def _cancel_emoji_label(self: Heartbeat) -> None:
    if self._emoji_maintenance is not None:
        self._emoji_maintenance.cancel_label()


def _expression_scopes(self: Heartbeat) -> frozenset[str]:
    """提供表达来源的展示范围，不限制运行索引或回复使用。"""
    scopes: set[str] = set()
    if self._language is not None:
        pool = self._language.expression_pool()
        present = {scope for entry in pool for scope in entry.scope_keys}
        present.update(entry.learning_source for entry in pool if entry.learning_source)
        present.update(entry.restricted_scope for entry in pool if entry.restricted_scope)
        # 这里只挑两段的本机范围键；平台范围键由下面当前可见的会话给出。
        scopes.update(
            scope
            for scope in present
            if language_runner.allows_learning_scope(scope, lambda _conversation: False)
        )
    inbox = self._platform_inbox
    if inbox is not None:
        scopes.update(
            key.language_scope_key()
            for key in inbox.store.visible_conversation_keys()
            if inbox.allows(key)
        )
    return frozenset(scopes)


def _index_builders(self: Heartbeat) -> list[tuple[IndexKind, IndexBatch]]:
    """当前可自动构建的索引种类；每种返回（是否还有缺项，本批是否处理过）。"""
    builders: list[tuple[IndexKind, IndexBatch]] = []
    recall = self._conversation.expression_recall
    if recall is not None and recall.space is not None:
        builders.append((_INDEX_EXPRESSION, partial(_build_expression_batch, self)))
    selector = self._conversation.emoji_selector
    if selector is not None and self._conversation.has_text_embedding and self._text_spaces:
        builders.append(
            (
                _INDEX_EMOJI,
                partial(selector.prebuild_cache, self._text_spaces, self._indexing.batch_size),
            )
        )
    cache = self._conversation.emoji_image_cache
    if (
        cache is not None
        and "image_embedding" in self._available_organs
        and cache.supports_images(self._image_spaces)
    ):
        builders.append(
            (
                _INDEX_EMOJI_IMAGES,
                partial(cache.prebuild_image_cache, self._image_spaces, self._indexing.batch_size),
            )
        )
    if _image_backfill_available(self):
        builders.append((_INDEX_IMAGES, partial(_build_image_batch, self)))
    if self._conversation.knowledge_space and self._memory.config.knowledge_vector_enabled:
        builders.append(
            (
                _INDEX_KNOWLEDGE,
                partial(self._conversation.build_knowledge_batch, self._indexing.batch_size),
            )
        )
    return builders


def _image_backfill_available(self: Heartbeat) -> bool:
    return (
        self._inbox_image_index is not None
        and self._inbox_image_index.enabled
        and self._conversation.inbox_media.read is not None
        and self._platform_inbox is not None
    )


async def _build_expression_batch(self: Heartbeat) -> tuple[bool, bool]:
    recall = self._conversation.expression_recall
    if recall is None or recall.space is None:
        return False, False
    return await recall.build_authorized_batch(self._indexing.batch_size)


async def _build_image_batch(self: Heartbeat) -> tuple[bool, bool]:
    images = self._inbox_image_index
    inbox = self._platform_inbox
    read = self._conversation.inbox_media.read
    if images is None or inbox is None or read is None or not images.enabled:
        return False, False
    return await images.backfill_batch(inbox.store, read, inbox.allows, self._indexing.batch_size)


async def _build_indexes(self: Heartbeat) -> None:
    """按批轮转补齐各索引；每批之后让出，条件不满足或全部完成时退出。

    返回的「是否还有缺项」为假时该种索引本轮完成。只有可重跑索引的模型失败进入监督；
    权限、账本与数据库错误原样交回心跳。
    """
    completed: set[IndexKind] = set()
    supervisor = IndexSupervisor()
    stalled = 0
    cursor = 0
    try:
        while self._indexing_allowed():
            builders = self._index_builders()
            if not builders:
                break
            progressed = False
            for offset in range(len(builders)):
                index = (cursor + offset) % len(builders)
                kind, build = builders[index]
                if kind in completed:
                    continue
                more, did = await supervisor.run_batch(kind, build)
                if did:
                    resource = _RESOURCE_BY_INDEX.get(kind)
                    if resource is not None:
                        self.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": resource}))
                if not more:
                    completed.add(kind)
                if did:
                    progressed = True
                    cursor = index + 1
                    break
            if all(kind in completed for kind, _build in builders):
                break
            if progressed:
                stalled = 0
            else:
                stalled += 1
                if stalled >= _INDEX_BUILD_MAX_STALLED_ROUNDS:
                    logger.warning("索引构建连续 %s 轮没有进展，暂停到下一轮", stalled)
                    break
            # A final productive batch also consumes its slot before the next kind.
            await sleep(self._indexing.interval_seconds)
    except (BudgetExceededError, EnergyDepletedError, RunawayBlockedError) as error:
        self._index_lifecycle.defer(
            max(self._indexing.interval_seconds, _INDEXING_REJECTED_PAUSE_SECONDS)
        )
        logger.info("索引构建暂停，条件恢复后继续：%s", error)
    except OrganCallError as error:
        if not error.skipped_by_circuit:
            raise
        self._index_lifecycle.defer(self._indexing.interval_seconds)
        logger.info("索引因模型熔断暂停：%s", error)
    else:
        self._index_lifecycle.defer(self._indexing.interval_seconds)


def _indexing_allowed(self: Heartbeat) -> bool:
    """急停、关闭、维护暂停或总开关关闭时不再继续。"""
    return (
        self._indexing.auto_build_enabled
        and not self._stop_requested
        and not self._maintenance_paused
        and not self._halt_status.halted
    )
