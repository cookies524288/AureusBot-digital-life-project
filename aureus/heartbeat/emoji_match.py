"""入站 QQ 表情的库内图片向量匹配（D178）。"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import sumprod

from aureus.common import HeartbeatConfig
from aureus.memory import EmojiStore
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError

from .emoji_recognition import prepare_emoji_image
from .emoji_vectors import normalized

logger = logging.getLogger(__name__)


def primary_image_space(spaces: tuple[tuple[int, str], ...]) -> str | None:
    """选择模型运行时路线中的首个图片空间作为唯一主空间。"""
    for _route_number, space in spaces:
        if space:
            return space
    return None


@dataclass(frozen=True)
class EmojiMatch:
    """一次高置信度命中及其可展示的旧目录资料。"""

    digest: str
    description: str
    tags: tuple[str, ...]
    score: float
    space: str
    runner_up_score: float | None

    @property
    def text(self) -> str:
        """优先使用人工描述，没有描述时退回标签。"""
        return self.description.strip() or "，".join(self.tags)


class EmojiImageMatcher:
    """只读比较已登记可发送表情，不创建目录记录或调用 VLM。"""

    def __init__(
        self,
        store: EmojiStore,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        config: HeartbeatConfig,
        spaces: Callable[[], tuple[tuple[int, str], ...]],
    ) -> None:
        self._store, self._call, self._config, self._spaces = store, call, config, spaces
        self.last_embedding_called = False

    def update_spaces(self, spaces: tuple[tuple[int, str], ...]) -> None:
        """同步当前热加载的图片嵌入空间。"""
        self._spaces = lambda: spaces

    async def match(
        self,
        data: bytes,
        mime: str,
        preference: ModelPreference = ModelPreference.PREFERRED,
    ) -> EmojiMatch | None:
        """命中才返回；任何不可比情况返回 None 让调用方走原有 VLM。"""
        if not self._config.qq_emoji_inbound_match_enabled:
            return None
        self.last_embedding_called = False
        space = primary_image_space(self._spaces())
        if space is None:
            return None
        try:
            return await self._match(data, mime, preference, space)
        except (OSError, ValueError, sqlite3.Error, CallRejectedError, OrganCallError):
            logger.debug("入站表情库匹配未命中")
            return None

    async def _match(
        self, data: bytes, mime: str, preference: ModelPreference, space: str
    ) -> EmojiMatch | None:
        candidates = await asyncio.to_thread(self._store.candidates)
        by_digest = {item.digest: item for item in candidates if item.digest}
        if not by_digest:
            return None
        vectors = await asyncio.to_thread(self._store.read_vectors, "image", "", space)
        vectors = {digest: vector for digest, vector in vectors.items() if digest in by_digest}
        if not vectors:
            return None
        if len({len(vector) for vector in vectors.values() if vector}) != 1:
            return None
        _, payload, _ = await asyncio.to_thread(prepare_emoji_image, data, mime)
        self.last_embedding_called = True
        response = await self._call(
            OrganRequest(
                "image_embedding", "", purpose=CallPurpose.OPTIONAL,
                model_preference=preference, embedding_inputs=(payload,), embedding_space=space,
            )
        )
        if response.metadata.get("embedding_space") != space or len(response.embeddings) != 1:
            return None
        needle = normalized(response.embeddings[0])
        if not needle:
            return None
        scores = {
            digest: sumprod(needle, unit)
            for digest, vector in vectors.items()
            if len(unit := normalized(vector)) == len(needle)
        }
        if not scores:
            return None
        ranked = sorted(scores, key=scores.__getitem__, reverse=True)
        top = scores[ranked[0]]
        second = scores[ranked[1]] if len(ranked) > 1 else None
        if top < self._config.qq_emoji_inbound_match_threshold:
            return None
        if second is not None and top - second < self._config.qq_emoji_inbound_match_margin:
            return None
        record = by_digest[ranked[0]]
        tags = record.grouped_tags
        match = EmojiMatch(
            ranked[0],
            record.description,
            (*tags.emotion, *tags.content),
            top,
            space,
            second,
        )
        if not match.text:
            return None
        logger.debug("入站表情库匹配命中 digest=%s score=%.3f", match.digest[:12], top)
        return match
