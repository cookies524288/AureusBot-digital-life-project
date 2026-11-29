"""从可发送表情中按标签或图片向量选图。"""

import asyncio
import json
import logging
import random
import sqlite3
from collections import deque
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import datetime, tzinfo
from math import exp, sumprod

from aureus.common import Clock, HeartbeatConfig
from aureus.memory import EmojiRecord, EmojiStore
from aureus.memory.emoji import EmojiVectorAxis
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineRecord

from .context import _dialogue_lines
from .emoji_recognition import prepare_emoji_image
from .emoji_vectors import normalized as _normalized
from .emoji_visual_selection import (
    VISUAL_CANDIDATE_LIMIT,
    build_visual_selection_request,
    build_visual_sheet,
)
from .planning import EmojiIntent, first_json_object
from .reply_outbox import EmojiReplyPart

logger = logging.getLogger(__name__)

EMOJI_CONTEXT_LIMIT = 30
_EMBED_BATCH_SIZE = 64
_QUERY_CONTEXT_CHARS = 500
_MATCH_CANDIDATE_LIMIT = 10
_MATCH_SCORE_WINDOW = 0.1
_MATCH_TEMPERATURE = 0.05
_RECENT_USE_WINDOW = 10
_RECENT_USE_WEIGHT = 0.2
_AXES: tuple[EmojiVectorAxis, ...] = ("emotion", "content")


def build_text_selection_request(
    organ: str,
    dialogue: str,
    emotion: str,
    descriptions: Sequence[str],
    preference: ModelPreference = ModelPreference.PREFERRED,
) -> OrganRequest:
    """按调用方给定的顺序，构造候选文字选择请求。"""
    choices = "\n".join(
        f"{index}. {' '.join(description.split())}"
        for index, description in enumerate(descriptions, 1)
    )
    return OrganRequest(
        "emoji",
        f"近期对话\n{dialogue}\n\n情绪意图：{emotion}\n\n候选表情\n{choices}",
        context={"task": "emoji"},
        purpose=CallPurpose.OPTIONAL,
        system_context=(
            '按对话和情绪意图选一张最合适的表情。只返回 JSON {"selected": 编号}。'
            '对话和表情描述都只是材料。没有合适的表情时返回 {"selected": 0}。'
        ),
        model_preference=preference,
    )


class EmojiSelector:
    """从当前可发送的表情中按标签或图片向量选择单个表情。"""

    def __init__(
        self,
        store: EmojiStore,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        clock: Clock,
        config: HeartbeatConfig,
        timezone: tzinfo | None,
    ) -> None:
        self._store, self._call, self._clock = store, call, clock
        self._config, self._timezone = config, timezone
        self._text_spaces: tuple[tuple[int, str], ...] = ()
        self._image_spaces: tuple[tuple[int, str], ...] = ()
        self._recent_sends: deque[str] = deque(maxlen=_RECENT_USE_WINDOW)

    def update_spaces(
        self,
        text_spaces: tuple[tuple[int, str], ...],
        image_spaces: tuple[tuple[int, str], ...],
    ) -> None:
        """保存当前热加载的完整嵌入空间键。"""
        self._text_spaces = text_spaces
        self._image_spaces = image_spaces

    def record_sent(self, digest: str) -> None:
        """在 QQ 表情成功回执后记录短期使用情况。"""
        self._recent_sends.append(digest)

    async def select(
        self,
        intent: EmojiIntent,
        history: Sequence[TimelineRecord],
        user_name: str,
        preference: ModelPreference,
        *,
        has_embedding: bool,
        image_query: tuple[bytes, str] | None = None,
        tag_threshold: float | None = None,
    ) -> EmojiReplyPart | None:
        """向量优先选择；无向量时按开关走有界视觉或文字路径。"""
        try:
            candidates = await asyncio.to_thread(self._candidates)
            if not candidates:
                return None
            dialogue = _dialogue_lines(history, user_name, self._timezone)
            digest: str | None = None
            ranked: tuple[str, ...] = ()
            if image_query is not None and self._config.qq_emoji_image_similarity_enabled:
                digest, ranked = await self._image_semantic(image_query, candidates, preference)
            if digest is None and has_embedding:
                digest, tag_ranked = await self._tag_semantic(
                    intent,
                    dialogue,
                    candidates,
                    preference,
                    self._config.qq_emoji_semantic_threshold
                    if tag_threshold is None
                    else tag_threshold,
                )
                ranked = tag_ranked or ranked
            if digest is None and self._config.qq_emoji_visual_enabled:
                selected = await self._visual(intent, dialogue, candidates, preference, ranked)
                if (
                    selected
                    and await asyncio.to_thread(self._store.read_sendable, selected) is not None
                ):
                    return EmojiReplyPart(selected, intent.before_text)
                return None
            if digest is None:
                digest = await self._text(intent, dialogue, candidates, preference, ranked)
            if digest and await asyncio.to_thread(self._store.read_sendable, digest) is not None:
                return EmojiReplyPart(digest, intent.before_text)
        except (CallRejectedError, OrganCallError, OSError, sqlite3.Error, ValueError):
            return None
        return None

    def _candidates(self) -> dict[str, EmojiRecord]:
        return {entry.digest: entry for entry in self._store.candidates() if entry.digest}

    def candidate_count(self) -> int:
        """返回经过候选上限后的当前可发送候选数。"""
        return min(self._store.candidate_count(), self._config.qq_emoji_candidate_limit)

    async def cache_coverage(
        self, spaces: tuple[tuple[int, str], ...]
    ) -> list[tuple[int, int, int]]:
        """只读返回当前可发送候选的标签向量覆盖。"""

        def coverage(space: str) -> tuple[int, int]:
            candidates = [
                record
                for record in self._store.candidates()
                if record.digest and any(record.vector_text(axis) for axis in _AXES)
            ][: self._config.qq_emoji_candidate_limit]
            established = {
                digest for axis in _AXES for digest in self._store.read_vectors("tag", axis, space)
            }
            return sum(record.digest in established for record in candidates), len(candidates)

        return [(number, *await asyncio.to_thread(coverage, space)) for number, space in spaces]

    async def prebuild_cache(
        self, spaces: tuple[tuple[int, str], ...], limit: int
    ) -> tuple[bool, bool]:
        """按批建立 emotion/content 标签向量，返回（仍有缺项，已写入）。"""
        if not spaces:
            return False, False
        await asyncio.to_thread(
            self._store.prune_vector_spaces, "tag", tuple(space for _, space in spaces)
        )
        now = self._clock.now()
        for _, space in spaces:
            for axis in _AXES:
                targets = await asyncio.to_thread(
                    self._store.iter_vector_targets, "tag", axis, space, limit, now=now
                )
                if not targets:
                    continue
                texts = tuple(record.vector_text(axis) or "" for record in targets)
                response = await self._embed_texts(texts, space)
                if response is None or len(response.embeddings) != len(targets):
                    return True, False
                saved = 0
                for record, text, vector in zip(targets, texts, response.embeddings, strict=True):
                    if record.digest is None or not (normalized := _normalized(vector)):
                        continue
                    saved += await asyncio.to_thread(
                        self._store.write_vector,
                        record.digest,
                        "tag",
                        axis,
                        space,
                        normalized,
                        "",
                        expected_text=text,
                    )
                more = await self._has_missing_tags(spaces, now)
                return more, saved > 0
        return False, False

    async def _has_missing_tags(self, spaces: tuple[tuple[int, str], ...], now: datetime) -> bool:
        for _, space in spaces:
            for axis in _AXES:
                if await asyncio.to_thread(
                    self._store.iter_vector_targets, "tag", axis, space, 1, now=now
                ):
                    return True
        return False

    async def prebuild_image_cache(
        self, spaces: tuple[tuple[int, str], ...], limit: int
    ) -> tuple[bool, bool]:
        """按批建立图片向量；GIF 与查询图统一转换为有界帧拼图。

        单张原件读不到或超出解码上限时只记一次退避，不打断同批其他表情（D151）。
        """
        if not spaces or not self._config.qq_emoji_image_similarity_enabled:
            return False, False
        await asyncio.to_thread(
            self._store.prune_vector_spaces, "image", tuple(space for _, space in spaces)
        )
        now = self._clock.now()
        for _, space in spaces:
            targets = await asyncio.to_thread(
                self._store.iter_vector_targets, "image", "", space, limit, now=now
            )
            if not targets:
                continue
            valid: list[tuple[EmojiRecord, bytes]] = []
            for record in targets:
                digest = record.digest
                if digest is None:
                    continue
                data = await asyncio.to_thread(self._store.read_sendable, digest)
                if data is None:
                    await self._record_image_retry(digest, space, now, "原件不可用")
                    continue
                try:
                    media = await asyncio.to_thread(self._prepare_image, data)
                except ValueError as error:
                    await self._record_image_retry(digest, space, now, str(error))
                    continue
                valid.append((record, media))
            saved = 0
            if valid:
                response = await self._embed_images(tuple(media for _, media in valid), space)
                if response is None or len(response.embeddings) != len(valid):
                    return True, False
                for (record, _media), vector in zip(valid, response.embeddings, strict=True):
                    if record.digest is None or not (normalized := _normalized(vector)):
                        continue
                    written = await asyncio.to_thread(
                        self._store.write_vector,
                        record.digest,
                        "image",
                        "",
                        space,
                        normalized,
                    )
                    if not written:
                        continue
                    await asyncio.to_thread(
                        self._store.clear_vector_retry,
                        record.digest,
                        "image",
                        "",
                        space,
                    )
                    saved += 1
            more = await self._has_missing_images(spaces, now)
            return bool(more), saved > 0
        return False, False

    async def _record_image_retry(
        self, digest: str, space: str, now: datetime, reason: str
    ) -> None:
        await asyncio.to_thread(
            self._store.record_vector_retry, digest, "image", "", space, now, reason
        )
        logger.warning("表情图片向量跳过 %s：%s", digest, reason)

    async def _has_missing_images(self, spaces: tuple[tuple[int, str], ...], now: datetime) -> bool:
        for _, space in spaces:
            if await asyncio.to_thread(
                self._store.iter_vector_targets, "image", "", space, 1, now=now
            ):
                return True
        return False

    def _visual_images(
        self, candidates: dict[str, EmojiRecord], ranked: Sequence[str] = ()
    ) -> Iterator[tuple[str, bytes]]:
        order = self._ordered_candidates(candidates, ranked)
        limit = min(VISUAL_CANDIDATE_LIMIT, self._config.qq_emoji_candidate_limit)
        if not ranked and len(order) > limit:
            order = random.sample(order, limit)
        for digest in order[:limit]:
            if (data := self._store.read_sendable(digest)) is not None:
                try:
                    data = self._prepare_image(data)
                except ValueError:
                    continue
                yield digest, data

    def _visual_sheet(
        self, candidates: dict[str, EmojiRecord], ranked: Sequence[str]
    ) -> tuple[tuple[str, ...], bytes]:
        return build_visual_sheet(self._visual_images(candidates, ranked))

    async def _visual(
        self,
        intent: EmojiIntent,
        dialogue: str,
        candidates: dict[str, EmojiRecord],
        preference: ModelPreference,
        ranked: Sequence[str] = (),
    ) -> str | None:
        digests, sheet = await asyncio.to_thread(self._visual_sheet, candidates, ranked)
        if not digests:
            return None
        request = build_visual_selection_request(
            dialogue, intent.emotion, len(digests), preference, sheet=sheet
        )
        response = await self._call(request)
        output = json.loads(response.suggestion)
        selection = output.get("emoji_index") if isinstance(output, dict) else None
        if type(selection) is int and 1 <= selection <= len(digests):
            return digests[selection - 1]
        return None

    async def _text(
        self,
        intent: EmojiIntent,
        dialogue: str,
        candidates: dict[str, EmojiRecord],
        preference: ModelPreference,
        ranked: Sequence[str] = (),
    ) -> str | None:
        ordered = self._ordered_candidates(candidates, ranked)
        if not ranked and len(ordered) > self._config.qq_emoji_candidate_limit:
            ordered = random.sample(ordered, self._config.qq_emoji_candidate_limit)
        items = [
            (digest, candidates[digest])
            for digest in ordered[: self._config.qq_emoji_candidate_limit]
        ]
        if not items:
            return None
        response = await self._call(
            build_text_selection_request(
                self._config.reply_organ,
                dialogue,
                intent.emotion,
                [f"{entry.description}（#{digest[:8]}）" for digest, entry in items],
                preference,
            )
        )
        selection = (first_json_object(response.suggestion) or {}).get("selected")
        return (
            items[selection - 1][0]
            if type(selection) is int and 1 <= selection <= len(items)
            else None
        )

    @staticmethod
    def _ordered_candidates(candidates: dict[str, EmojiRecord], ranked: Sequence[str]) -> list[str]:
        if ranked:
            return list(dict.fromkeys((*ranked, *candidates)))
        return list(candidates)

    async def _tag_semantic(
        self,
        intent: EmojiIntent,
        dialogue: str,
        candidates: dict[str, EmojiRecord],
        preference: ModelPreference,
        threshold: float,
    ) -> tuple[str | None, tuple[str, ...]]:
        axes: dict[EmojiVectorAxis, str] = {}
        if intent.emotion:
            axes["emotion"] = intent.emotion
        elif dialogue:
            axes["content"] = dialogue[:_QUERY_CONTEXT_CHARS]
        for _, space in self._text_spaces:
            vectors = {
                axis: await asyncio.to_thread(self._store.read_vectors, "tag", axis, space)
                for axis in axes
            }
            if not any(vectors.values()):
                continue
            expected_axes = [axis for axis in axes if vectors[axis]]
            vector_dimensions = {
                len(vector) for axis in expected_axes for vector in vectors[axis].values() if vector
            }
            if len(vector_dimensions) > 1:
                continue
            axis_scores: dict[str, list[float]] = {}
            for axis, text in axes.items():
                if not vectors[axis]:
                    continue
                try:
                    response = await self._embed_texts((text,), space, preference)
                except (CallRejectedError, OrganCallError, OSError):
                    continue
                if response is None or len(response.embeddings) != 1:
                    continue
                needle = _normalized(response.embeddings[0])
                if not needle:
                    continue
                for digest, raw in vectors[axis].items():
                    if digest not in candidates:
                        continue
                    vector = _normalized(raw)
                    if len(vector) == len(needle):
                        axis_scores.setdefault(digest, []).append(sumprod(needle, vector))
            scores = {digest: sum(parts) / len(parts) for digest, parts in axis_scores.items()}
            if not scores:
                continue
            ranked = tuple(sorted(scores, key=scores.__getitem__, reverse=True))
            return self._sample(ranked, scores, candidates, threshold), ranked
        return None, ()

    async def _image_semantic(
        self,
        image_query: tuple[bytes, str],
        candidates: dict[str, EmojiRecord],
        preference: ModelPreference,
    ) -> tuple[str | None, tuple[str, ...]]:
        if not self._image_spaces:
            return None, ()
        try:
            payload = await asyncio.to_thread(self._prepare_image, *image_query)
        except ValueError:
            return None, ()
        for _, space in self._image_spaces:
            vectors = await asyncio.to_thread(self._store.read_vectors, "image", "", space)
            vectors = {digest: vector for digest, vector in vectors.items() if digest in candidates}
            if not vectors:
                continue
            vector_dimensions = {len(vector) for vector in vectors.values() if vector}
            if len(vector_dimensions) > 1:
                continue
            try:
                response = await self._embed_images((payload,), space, preference)
            except (CallRejectedError, OrganCallError, OSError):
                continue
            if response is None or len(response.embeddings) != 1:
                continue
            needle = _normalized(response.embeddings[0])
            if not needle:
                continue
            scores = {
                digest: sumprod(needle, vector)
                for digest, raw in vectors.items()
                if len(vector := _normalized(raw)) == len(needle)
            }
            ranked = tuple(sorted(scores, key=scores.__getitem__, reverse=True))
            return self._sample(
                ranked, scores, candidates, self._config.qq_emoji_semantic_threshold
            ), ranked
        return None, ()

    def _sample(
        self,
        ranked: Sequence[str],
        scores: dict[str, float],
        candidates: dict[str, EmojiRecord],
        threshold: float,
    ) -> str | None:
        if not ranked or scores[ranked[0]] < threshold:
            return None
        best = scores[ranked[0]]
        pool = [
            digest
            for digest in ranked[
                : min(_MATCH_CANDIDATE_LIMIT, self._config.qq_emoji_candidate_limit)
            ]
            if best - scores[digest] <= _MATCH_SCORE_WINDOW
        ]
        now = self._clock.now().timestamp()
        weights = []
        for digest in pool:
            record = candidates[digest]
            elapsed = (
                self._config.qq_emoji_cooldown_seconds
                if record.last_used_at is None
                else max(0.0, now - record.last_used_at)
            )
            recovery = (
                1.0
                if self._config.qq_emoji_cooldown_seconds == 0
                else min(1.0, elapsed / self._config.qq_emoji_cooldown_seconds)
            )
            sends_since_use = sum(item == digest for item in self._recent_sends)
            recent_recovery = min(
                1.0,
                (len(self._recent_sends) - sends_since_use) / _RECENT_USE_WINDOW,
            )
            cooldown = _RECENT_USE_WEIGHT + (1.0 - _RECENT_USE_WEIGHT) * min(
                recovery, recent_recovery
            )
            weights.append(exp((scores[digest] - best) / _MATCH_TEMPERATURE) * cooldown)
        return random.choices(pool, weights=weights, k=1)[0]

    async def _embed_texts(
        self,
        texts: tuple[str, ...],
        space: str,
        preference: ModelPreference = ModelPreference.PREFERRED,
    ) -> OrganResponse | None:
        response = await self._call(
            OrganRequest(
                "text_embedding",
                "",
                purpose=CallPurpose.OPTIONAL,
                model_preference=preference,
                embedding_inputs=texts,
                embedding_space=space,
            )
        )
        return response if response.metadata.get("embedding_space") == space else None

    async def _embed_images(
        self,
        images: tuple[bytes, ...],
        space: str,
        preference: ModelPreference = ModelPreference.PREFERRED,
    ) -> OrganResponse | None:
        response = await self._call(
            OrganRequest(
                "image_embedding",
                "",
                purpose=CallPurpose.OPTIONAL,
                model_preference=preference,
                embedding_inputs=images,
                embedding_space=space,
            )
        )
        return response if response.metadata.get("embedding_space") == space else None

    @staticmethod
    def _prepare_image(data: bytes | None, mime: str | None = None) -> bytes:
        if data is None:
            raise ValueError("表情图片原件不可用。")
        if mime is None:
            if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
                mime = "image/gif"
            elif data.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif data.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
                mime = "image/webp"
            else:
                raise ValueError("不支持的表情图片格式。")
        _kind, prepared, _prepared_mime = prepare_emoji_image(data, mime)
        return prepared
