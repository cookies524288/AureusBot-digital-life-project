"""Shared, background-only image vector builds for incoming and outgoing QQ stickers."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from aureus.common import Clock, HeartbeatConfig
from aureus.memory import EmojiRecord, EmojiStore
from aureus.organs import CallPurpose, ModelPreference, OrganRequest, OrganResponse

from .emoji_match import primary_image_space
from .emoji_recognition import prepare_emoji_image
from .emoji_vectors import normalized as _normalized

logger = logging.getLogger(__name__)


class EmojiImageCache:
    """Index registered images without granting permission to select outgoing stickers."""

    def __init__(
        self,
        store: EmojiStore,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        clock: Clock,
        config: HeartbeatConfig,
    ) -> None:
        self._store, self._call, self._clock, self._config = store, call, clock, config

    def supports_images(self, spaces: tuple[tuple[int, str], ...]) -> bool:
        """Incoming matching requires one distinct space. Outgoing ranking handles several."""
        if (
            self._config.qq_emoji_selection_enabled
            and self._config.qq_emoji_image_similarity_enabled
        ):
            return bool(spaces)
        return (
            self._config.qq_emoji_inbound_match_enabled and primary_image_space(spaces) is not None
        )

    async def prebuild_image_cache(
        self, spaces: tuple[tuple[int, str], ...], limit: int
    ) -> tuple[bool, bool]:
        """Match query preparation and defer unreadable or oversized items individually (D151)."""
        spaces = tuple(route for route in spaces if route[1])
        if not self.supports_images(spaces):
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
