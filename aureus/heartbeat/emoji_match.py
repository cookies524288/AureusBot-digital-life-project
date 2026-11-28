"""入站 QQ 表情的库内图片向量匹配（D178）。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import hypot, isfinite, sumprod

from aureus.common import HeartbeatConfig
from aureus.memory import EmojiStore
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError

from .emoji_recognition import prepare_emoji_image

logger = logging.getLogger(__name__)
_MIN_NORM = 1e-12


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


def _normalize(vector: tuple[float, ...]) -> tuple[float, ...]:
    norm = hypot(*vector)
    if not isfinite(norm) or norm < _MIN_NORM:
        return ()
    return tuple(value / norm for value in vector)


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

    async def match(
        self,
        data: bytes,
        mime: str,
        preference: ModelPreference = ModelPreference.PREFERRED,
    ) -> EmojiMatch | None:
        """命中才返回；任何不可比情况返回 None 让调用方走原有 VLM。"""
        if not self._config.qq_emoji_inbound_match_enabled:
            return None
        try:
            _image_type, payload, _payload_mime = await asyncio.to_thread(
                prepare_emoji_image, data, mime
            )
        except (OSError, ValueError):
            return None
        candidates = await asyncio.to_thread(self._store.candidates)
        by_digest = {item.digest: item for item in candidates if item.digest}
        if not by_digest:
            return None
        best: EmojiMatch | None = None
        for _model_id, space in self._spaces():
            vectors = await asyncio.to_thread(self._store.read_vectors, "image", "", space)
            vectors = {digest: vector for digest, vector in vectors.items() if digest in by_digest}
            if not vectors:
                continue
            try:
                response = await self._call(
                    OrganRequest(
                        "image_embedding",
                        "",
                        purpose=CallPurpose.OPTIONAL,
                        model_preference=preference,
                        embedding_inputs=(payload,),
                        embedding_space=space,
                    )
                )
            except (CallRejectedError, OrganCallError, OSError):
                continue
            if response.metadata.get("embedding_space") != space or len(response.embeddings) != 1:
                continue
            needle = _normalize(response.embeddings[0])
            if not needle:
                continue
            scores = {
                digest: sumprod(needle, normalized)
                for digest, vector in vectors.items()
                if (normalized := _normalize(vector)) and len(normalized) == len(needle)
            }
            if not scores:
                continue
            ranked = sorted(scores, key=scores.__getitem__, reverse=True)
            top = scores[ranked[0]]
            second = scores[ranked[1]] if len(ranked) > 1 else None
            if top < self._config.qq_emoji_inbound_match_threshold:
                continue
            if second is not None and top - second < self._config.qq_emoji_inbound_match_margin:
                continue
            record = by_digest[ranked[0]]
            tags = record.grouped_tags
            candidate = EmojiMatch(
                ranked[0],
                record.description,
                (*tags.emotion, *tags.content),
                top,
                space,
                second,
            )
            if candidate.text and (best is None or candidate.score > best.score):
                best = candidate
        if best is not None:
            logger.debug(
                "入站表情库匹配命中 digest=%s score=%.3f runner_up=%s",
                best.digest[:12],
                best.score,
                "" if best.runner_up_score is None else f"{best.runner_up_score:.3f}",
            )
        return best
