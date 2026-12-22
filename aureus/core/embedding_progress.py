"""组装运行中的嵌入覆盖统计；只读，不启动向量生成。"""

import asyncio
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Literal

from aureus.channels import CHANNEL_NAME, TERMINAL_USER_ID
from aureus.common import MemoryConfig
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.core.model_runtime import EmbeddingSpaces, ModelRuntime
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.memory import ExpressionVectorIndex, LanguageStore, MemoryIndex
from aureus.memory.emoji import EmojiStore
from aureus.memory.emoji_types import EmojiVectorAxis
from aureus.memory.expression_index import ExpressionSpaceCoverage

_LOCAL_EXPRESSION_SCOPES = frozenset(
    json.dumps(source, separators=(",", ":"))
    for source in ((WEB_CHANNEL_NAME, WEB_USER_ID), (CHANNEL_NAME, TERMINAL_USER_ID))
)

type ProgressKind = Literal[
    "expression",
    "images",
    "emoji_emotion",
    "emoji_content",
    "emoji_image",
    "emoji_sample",
    "knowledge",
    "memory_semantic",
    "memory_rerank",
]
type ProgressState = Literal[
    "disabled", "no_model", "unavailable", "on_demand", "empty", "missing", "partial", "complete"
]


@dataclass(frozen=True)
class IndexProgress:
    """可公开的统计，不含空间地址、模型名、资料或会话键。"""

    kind: ProgressKind
    state: ProgressState
    route: int | None = None
    established: int | None = None
    eligible: int | None = None


def _coverage(
    kind: ProgressKind, established: int, eligible: int, route: int | None = None
) -> IndexProgress:
    state: ProgressState
    if not eligible:
        state = "empty"
    elif not established:
        state = "missing"
    elif established < eligible:
        state = "partial"
    else:
        state = "complete"
    return IndexProgress(kind, state, route, established, eligible)


@dataclass(frozen=True)
class EmbeddingProgress:
    """读取核心已装配的真实索引、选择器和已应用路线。"""

    models: ModelRuntime
    expression_enabled: bool = False
    language: LanguageStore | None = None
    expression_index: ExpressionVectorIndex | None = None
    emoji_selector: EmojiSelector | None = None
    emoji_store: EmojiStore | None = None
    memory: MemoryIndex | None = None
    memory_config: MemoryConfig | None = None
    inbox: InboxStore | None = None
    images: InboxImageIndex | None = None
    allows_conversation: Callable[[ConversationKey], bool] | None = None

    async def read(self, organ: str) -> list[IndexProgress] | None:
        """返回可见计数；读取期间若配置切换，舍弃旧快照。"""
        spaces = self.models.embedding_spaces
        available = self.models.available_organs
        if organ == "image_embedding":
            result = await self._images(spaces.image)
            result.extend(await self._emoji(spaces, organ))
        else:
            result = [
                await self._expression(spaces.expression),
                *await self._knowledge(spaces, available),
                *await self._emoji(spaces, organ),
            ]
        return result if self.models.embedding_spaces is spaces else None

    async def _knowledge(
        self, spaces: EmbeddingSpaces, available: frozenset[str]
    ) -> list[IndexProgress]:
        config = self.memory_config
        enabled = config is not None and config.enabled
        recall = enabled and config is not None and config.recall_enabled
        vectors = enabled and config is not None and config.knowledge_vector_enabled
        route = spaces.text[0] if spaces.text and "text_embedding" in available else None
        index = IndexProgress("knowledge", "disabled")
        if vectors:
            if self.memory is None:
                index = IndexProgress("knowledge", "unavailable")
            elif route is None:
                index = IndexProgress("knowledge", "no_model")
            else:
                counts = await asyncio.to_thread(self.memory.knowledge_coverage, route[1])
                index = (
                    _coverage("knowledge", *counts, route[0])
                    if counts is not None
                    else IndexProgress("knowledge", "unavailable")
                )
        semantic: ProgressState = "disabled"
        if recall and vectors:
            semantic = index.state if index.state in {"unavailable", "no_model"} else "on_demand"
        # A semantic query can also rerank sparse and graph hits without a text space.
        rerank: ProgressState = "disabled"
        if recall and config is not None and config.rerank_enabled:
            if self.memory is None:
                rerank = "unavailable"
            else:
                rerank = "on_demand" if "reranker" in available else "no_model"
        return [
            index,
            IndexProgress("memory_semantic", semantic),
            IndexProgress("memory_rerank", rerank),
        ]

    async def _emoji(
        self, spaces: EmbeddingSpaces, organ: str | None = None
    ) -> list[IndexProgress]:
        if self.emoji_store is None:
            return []
        count, routes = await asyncio.to_thread(self._emoji_routes, self.emoji_store, spaces, organ)
        sample = self.emoji_selector.sample_count(count) if self.emoji_selector else None
        return [
            IndexProgress(
                "emoji_sample",
                "on_demand" if sample is not None else "disabled",
                established=sample,
                eligible=count,
            ),
            *routes,
        ]

    @staticmethod
    def _emoji_routes(
        store: EmojiStore, spaces: EmbeddingSpaces, organ: str | None
    ) -> tuple[int, list[IndexProgress]]:
        candidates = store.candidates()
        rows: list[IndexProgress] = []
        axes: tuple[tuple[ProgressKind, EmojiVectorAxis], ...] = (
            ("emoji_emotion", "emotion"),
            ("emoji_content", "content"),
            ("emoji_image", ""),
        )
        for kind, axis in axes:
            if organ and organ != ("text_embedding" if axis else "image_embedding"):
                continue
            eligible = {
                item.digest
                for item in candidates
                if item.digest and (not axis or item.vector_text(axis) is not None)
            }
            routes = spaces.text if axis else spaces.image
            if not routes:
                rows.append(IndexProgress(kind, "no_model", eligible=len(eligible)))
            for number, space in routes:
                persisted = store.vector_digests("tag" if axis else "image", axis, space)
                rows.append(_coverage(kind, len(eligible & persisted), len(eligible), number))
        return len(candidates), rows

    async def emoji_coverage(self) -> dict[str, object] | None:
        """Use the same route rows as the organ view, preserving legacy best-route totals."""
        spaces = self.models.embedding_spaces
        if self.emoji_store is None:
            return None
        sample, *routes = await self._emoji(spaces)
        if self.models.embedding_spaces is not spaces:
            return None

        def best(kind: ProgressKind) -> dict[str, int]:
            item = max(
                (row for row in routes if row.kind == kind), key=lambda row: row.established or 0
            )
            return {"established": item.established or 0, "eligible": item.eligible or 0}

        return {
            "candidate_count": sample.established
            if sample.established is not None
            else sample.eligible,
            "sample_count": sample.established,
            "sendable_count": sample.eligible,
            "routes": [asdict(item) for item in routes],
            "text_vectors": {"emotion": best("emoji_emotion"), "content": best("emoji_content")},
            "image_vectors": best("emoji_image"),
        }

    async def _expression(self, space: str | None) -> IndexProgress:
        if not self.expression_enabled:
            return IndexProgress("expression", "disabled")
        if space is None:
            return IndexProgress("expression", "no_model")
        if self.expression_index is None or self.language is None:
            return IndexProgress("expression", "unavailable")
        scopes = await self.expression_scopes()
        established, eligible = await asyncio.to_thread(
            self.expression_index.coverage, self.language, space, scopes
        )
        if not scopes <= await self.expression_scopes():
            return IndexProgress("expression", "unavailable")
        return _coverage("expression", established, eligible)

    async def expression_scopes(self) -> frozenset[str]:
        """已登录本机来源及当前可查看、可使用的 QQ 会话范围。"""
        routes = (
            await asyncio.to_thread(self.inbox.visible_conversation_keys)
            if self.inbox is not None and self.allows_conversation is not None
            else []
        )
        allows = self.allows_conversation
        return _LOCAL_EXPRESSION_SCOPES.union(
            route.language_scope_key() for route in routes if allows is not None and allows(route)
        )

    async def expression_spaces(
        self, scopes: frozenset[str], available: str | None
    ) -> list[ExpressionSpaceCoverage]:
        """只读学习页的空间和覆盖，不触发计算。"""
        if self.language is None or self.expression_index is None:
            return []
        return await asyncio.to_thread(
            self.expression_index.spaces, self.language, scopes, available
        )

    async def _images(self, spaces: tuple[tuple[int, str], ...]) -> list[IndexProgress]:
        if self.images is None or (allows := self.allows_conversation) is None:
            return [IndexProgress("images", "disabled")]
        if not spaces:
            return [IndexProgress("images", "no_model")]
        rows = await asyncio.to_thread(self.images.coverage_by_conversation)
        keys = {key for key, _, _ in rows}
        allowed = {key for key in keys if allows(key)}
        counts: Counter[str | None] = Counter()
        for key, space, count in rows:
            if key in allowed:
                counts[space] += count
        eligible = counts.total()
        return [_coverage("images", counts[space], eligible, number) for number, space in spaces]
