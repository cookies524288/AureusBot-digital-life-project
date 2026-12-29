"""Context-free inference and independently authorized sticker effects (D522).

Ordinary image description prompt from MaiBot 1.3.15 (GPL-3.0). See THIRD_PARTY.md.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from aureus.memory import EmojiStore
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError

from .emoji_recognition import (
    EmojiRecognition,
    build_emoji_analysis_request,
    parse_emoji_recognition,
    prepare_emoji_image,
)
from .inbox_store import InboxImageNote
from .perception import Perception
from .vision_image import DEFAULT_IMAGE_SIDE, DEFAULT_IMAGE_THRESHOLD_MB, prepare_vision_image

logger = logging.getLogger(__name__)

type Current = Callable[[], Awaitable[bool]]
type CatalogMutations = dict[tuple[EmojiStore, str], bool]

_IMAGE_DESCRIPTION = (
    "请用中文详细描述这张图片的内容。如果有文字，请把文字描述概括出来，请留意其主题、直观感受，"
    "输出为一段平文本，最多100字，请注意不要分点，就输出一段文本"
)
OrganCall = Callable[[OrganRequest], Awaitable[OrganResponse]]


def build_image_description_request(
    preference: ModelPreference = ModelPreference.PREFERRED,
    *,
    data: bytes | None = None,
    mime: str | None = None,
) -> OrganRequest:
    """组装普通图片描述请求；预览不提供媒体字节和类型。"""
    return OrganRequest(
        "vlm",
        _IMAGE_DESCRIPTION,
        purpose=CallPurpose.OPTIONAL,
        model_preference=preference,
        media_bytes=data,
        media_type=mime,
    )


async def describe_ordinary_image(
    call: OrganCall,
    data: bytes,
    mime: str,
    preference: ModelPreference = ModelPreference.PREFERRED,
    *,
    image_max_side: int = DEFAULT_IMAGE_SIDE,
    image_compression_threshold_mb: float = DEFAULT_IMAGE_THRESHOLD_MB,
    current: Callable[[], Awaitable[bool]] | None = None,
) -> str:
    """Bound static VLM inputs independently of direct Planner vision (D366)."""
    if mime == "image/gif":
        _, payload, payload_mime = await asyncio.to_thread(prepare_emoji_image, data, mime)
        request = OrganRequest(
            "vlm",
            "这是普通动图，各格来自同一段 GIF，"
            "逐行从左到右、从上到下阅读，忽略末尾灰色空格。描述前后变化，不猜测未呈现的情节。",
            purpose=CallPurpose.OPTIONAL,
            model_preference=preference,
            media_bytes=payload,
            media_type=payload_mime,
        )
    else:
        payload, payload_mime = await asyncio.to_thread(
            prepare_vision_image,
            data,
            mime,
            image_max_side,
            threshold_mb=image_compression_threshold_mb,
        )
        request = build_image_description_request(preference, data=payload, mime=payload_mime)
    if current is not None and not await current():
        return ""
    return (await call(request)).suggestion


def _needs_emoji_scene(catalog: EmojiStore, digest: str) -> bool:
    """Optional enrichment must leave a usable exact match intact on a read error."""
    try:
        return catalog.needs_scene(digest)
    except (sqlite3.Error, ValueError):
        logger.warning("表情画面补充资格读取失败", exc_info=True)
        return False


@dataclass(frozen=True)
class DeferredImage:
    """An incoming sticker or image file already read for the current turn (D399)."""

    identifier: int | None
    source: Perception
    position: int
    data: bytes
    mime: str
    preference: ModelPreference
    call: OrganCall
    registration: tuple[EmojiStore, str] | None = None
    robot_sender: Callable[[str, str], bool] | None = None
    image_max_side: int = DEFAULT_IMAGE_SIDE
    image_compression_threshold_mb: float = DEFAULT_IMAGE_THRESHOLD_MB
    scene_target: tuple[EmojiStore, str] | None = None
    source_digest: str | None = None
    sticker_catalog: EmojiStore | None = None

    @property
    def existing_note(self) -> InboxImageNote | None:
        """Only scene enrichment runs with a previously saved, exact catalog reference."""
        if self.scene_target is None:
            return None
        return InboxImageNote("emoji_catalog", self.scene_target[1], exact_emoji=True)

    def _robot(self) -> bool:
        return bool(
            self.robot_sender and self.robot_sender(self.source.channel, self.source.sender_id)
        )

    async def eligible(self) -> bool:
        """Recheck the subscriber's catalog and robot eligibility before spending a call."""
        if self.scene_target:
            return not self._robot() and await asyncio.to_thread(
                _needs_emoji_scene, *self.scene_target
            )
        if self.registration:
            catalog, digest = self.registration
            return await asyncio.to_thread(
                catalog.allows_sticker_vision,
                digest,
                reference=digest,
                exact=True,
                unresolved=False,
            )
        if self.sticker_catalog and self.source_digest:
            return await asyncio.to_thread(
                self.sticker_catalog.allows_sticker_vision,
                self.source_digest,
                reference=None,
                exact=False,
                unresolved=False,
            )
        return True

    async def infer(self, current: Current | None = None) -> EmojiRecognition | str | None:
        """Prepare context-free model input. The worker owns the shared admission check."""
        if not self.source.attachments[self.position].is_emoji:
            text = await describe_ordinary_image(
                self.call,
                self.data,
                self.mime,
                self.preference,
                image_max_side=self.image_max_side,
                image_compression_threshold_mb=self.image_compression_threshold_mb,
                current=current,
            )
            return text.strip() or None
        try:
            image_type, payload, payload_mime = await asyncio.to_thread(
                prepare_emoji_image, self.data, self.mime
            )
        except ValueError:
            logger.warning("QQ 表情不能安全识别，保留原件")
            return None
        request = build_emoji_analysis_request(
            image_type, self.preference, data=payload, mime=payload_mime
        )
        if current is not None and not await current():
            return None
        try:
            return parse_emoji_recognition((await self.call(request)).suggestion.strip())
        except (CallRejectedError, OrganCallError):
            logger.debug("收件箱附件识别暂不可用（%s）", request.organ_id)
            return None

    async def apply(
        self, result: EmojiRecognition | str, current: Current, mutations: CatalogMutations
    ) -> InboxImageNote | None:
        """A shared result grants no permission to register, restore or disclose an asset."""
        if not await current():
            return None
        attachment = self.source.attachments[self.position]
        if isinstance(result, str):
            return InboxImageNote("vlm_direct" if attachment.kind == "image" else "vlm", result)
        target = self.scene_target or self.registration
        robot = self._robot()
        if self.scene_target and robot:
            return None
        if not target or robot:
            if not await self.eligible() or not await current():
                return None
            tags = result.tags
            return InboxImageNote(
                "vlm", result.description or "，".join((*tags.emotion, *tags.content))
            )
        catalog, digest = target
        if target not in mutations:
            if self.scene_target:
                mutations[target] = bool(result.description) and await asyncio.to_thread(
                    catalog.fill_missing_scene, digest, result.description
                )
            else:
                mutations[target] = await asyncio.to_thread(
                    catalog.register_recognition,
                    digest,
                    result.tags,
                    description=result.description,
                )
        if (
            mutations[target]
            and await asyncio.to_thread(
                catalog.allows_sticker_vision,
                digest,
                reference=digest,
                exact=True,
                unresolved=False,
            )
            and await current()
            and not self._robot()
        ):
            return InboxImageNote("emoji_catalog", digest, exact_emoji=True)
        return None

    async def recognize(self, current: Current | None = None) -> InboxImageNote | None:
        """Run one unshared item for direct callers, retaining the old scene guard."""

        async def permitted() -> bool:
            return current is None or await current()

        if (self.scene_target and current is None) or not await self.eligible():
            return None
        result = await self.infer(permitted)
        return None if result is None else await self.apply(result, permitted, {})


class DeferredImages(list[DeferredImage]):
    """A per-turn bound with explicit accounting for rejected payloads."""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit
        self.declined_count = 0

    def append(self, item: DeferredImage, /) -> None:
        """Keep FIFO admission and expose rejected positions to trace accounting."""
        if len(self) < self.limit:
            super().append(item)
        else:
            self.declined_count += 1
