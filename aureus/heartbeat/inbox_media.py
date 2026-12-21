"""心跳选中会话后，在后台补充图片说明和语音转写。

普通图片说明用 MaiBot 1.3.15 的简体中文模板（GPL-3.0），来源见 THIRD_PARTY.md。
"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Collection, MutableSequence, Sequence
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Protocol

from aureus.common import VisionConfig
from aureus.memory import MAX_EMOJI_RECOGNITION_TAGS, EmojiStore
from aureus.memory.emoji_recognition_store import short_sticker_labels
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineRecord, VisibilityScope

from .chat_history import RENDERED_ATTACHMENTS, record_route
from .emoji_match import EmojiMatch
from .emoji_recognition import (
    build_emoji_analysis_request,
    parse_emoji_recognition,
    prepare_emoji_image,
)
from .inbox_queries import (
    EMOJI_PLACEHOLDER,
    attachment_placeholders,
    legacy_attachment_placeholders,
    matches_attachment_snapshot,
)
from .inbox_store import ConversationKey, InboxImageNote, InboxStore
from .media_extract import document_excerpt, requested_second, sample_clip
from .perception import MediaReference, Perception
from .vision_image import DEFAULT_IMAGE_SIDE, DEFAULT_IMAGE_THRESHOLD_MB, prepare_vision_image

logger = logging.getLogger(__name__)

_IMAGE_DESCRIPTION = (
    "请用中文详细描述这张图片的内容。如果有文字，请把文字描述概括出来，请留意其主题、直观感受，"
    "输出为一段平文本，最多100字，请注意不要分点，就输出一段文本"
)
AttachmentReader = Callable[[Perception, MediaReference], Awaitable[tuple[bytes, str] | None]]
type StickerReads = dict[tuple[int, int], tuple[bytes, str] | None]
ImageIndexer = Callable[[Perception, MediaReference, bytes], Awaitable[None]]
OrganCall = Callable[[OrganRequest], Awaitable[OrganResponse]]


def with_image_placeholders(
    messages: Sequence[TimelineRecord], sources: Sequence[Perception]
) -> Sequence[TimelineRecord]:
    """Show mixed-message pictures to text routes after caption retrieval has finished."""
    if not sources:
        return messages
    result = []
    for record, source in zip(messages, sources, strict=True):
        placeholders = attachment_placeholders(source)
        if placeholders and source.content not in (
            " ".join(placeholders),
            " ".join(legacy_attachment_placeholders(source)),
        ):
            shown = record.metadata.get(RENDERED_ATTACHMENTS, ())
            missing = [
                placeholders[position]
                for position, item in enumerate(source.attachments)
                if item.kind == "image" and not item.forward_sender and position not in shown
            ]
            if missing:
                content = "\n".join((record.content, " ".join(missing)))
                record = record.model_copy(update={"content": content})
        result.append(record)
    return result


class CaptionIndex(Protocol):
    """An ordinary image index owns both candidate detection and authorized retrieval."""

    def caption_source_edges(self) -> frozenset[int]:
        """Return the first and last potentially indexed message IDs."""
        ...

    async def recall_similar_caption(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        data: bytes,
        mime: str,
        preference: ModelPreference = ModelPreference.PREFERRED,
        *,
        exclude_message_id: int | None = None,
    ) -> str | None:
        """Return a saved VLM caption for a similar permitted image, or None."""
        ...


class EmojiMatcher(Protocol):
    """收件表情匹配器的最小运行时接口。"""

    def update_spaces(self, spaces: tuple[tuple[int, str], ...]) -> None:
        """更新当前可用图片向量空间。"""
        ...

    async def match(self, data: bytes, mime: str, preference: ModelPreference) -> EmojiMatch | None:
        """尝试匹配一张表情图片。"""
        ...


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
            "这是普通动图，拼图从左到右按时间顺序。描述前后动作或画面变化，不猜测未呈现的情节。",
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


def exact_emoji_match(catalog: EmojiStore, digest: str, *, exact: bool = True) -> EmojiMatch | None:
    """Resolve incoming meaning by digest independently of permission to send."""
    try:
        match = catalog.read_incoming_catalog_match(digest, exact=exact)
    except (sqlite3.Error, ValueError):
        logger.debug("入站表情精确目录读取失败，继续原识别流程", exc_info=True)
        return None
    if match is None:
        return None
    description, tags = match
    return EmojiMatch(digest, description, (*tags.emotion, *tags.content), 1.0, "exact", None)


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

    @property
    def existing_note(self) -> InboxImageNote | None:
        """Only scene enrichment runs with a previously saved, exact catalog reference."""
        if self.scene_target is None:
            return None
        return InboxImageNote("emoji_catalog", self.scene_target[1], exact_emoji=True)

    async def recognize(
        self, current: Callable[[], Awaitable[bool]] | None = None
    ) -> InboxImageNote | None:
        """Run only in the image worker, rechecking the original before saving results."""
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
            return InboxImageNote("vlm", text.strip()) if text.strip() else None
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
        if self.scene_target and (
            current is None
            or not await asyncio.to_thread(_needs_emoji_scene, *self.scene_target)
            or not await current()
        ):
            return None
        try:
            result = parse_emoji_recognition((await self.call(request)).suggestion.strip())
        except (CallRejectedError, OrganCallError):
            logger.debug("收件箱附件识别暂不可用（%s）", request.organ_id)
            return None
        if result is None:
            return None
        if current is not None and not await current():
            return None
        if self.scene_target:
            store, digest = self.scene_target
            if result.description and await asyncio.to_thread(
                store.fill_missing_scene, digest, result.description
            ):
                return self.existing_note
            return None
        if self.registration is None or (
            self.robot_sender and self.robot_sender(self.source.channel, self.source.sender_id)
        ):
            tags = result.tags
            return InboxImageNote(
                "vlm", result.description or "，".join((*tags.emotion, *tags.content))
            )
        store, digest = self.registration
        if await asyncio.to_thread(
            store.register_recognition, digest, result.tags, description=result.description
        ):
            return InboxImageNote("emoji_catalog", digest, exact_emoji=True)
        return None


class InboxMedia:
    """接收部署时绑定的媒体读取器及热更新的模型可用状态。"""

    def __init__(
        self,
        call: OrganCall,
        emoji_store: EmojiStore | None = None,
        inbox_store: InboxStore | None = None,
        *,
        robot_sender: Callable[[str, str], bool] | None = None,
        image_matcher: EmojiMatcher | None = None,
        image_match_enabled: bool = True,
        collect_emojis: bool = True,
        vision: VisionConfig | None = None,
    ) -> None:
        self._call = call
        self._emoji_store = emoji_store
        self._inbox_store = inbox_store
        self._robot_sender = robot_sender
        self.image_matcher = image_matcher
        self.image_match_enabled = image_match_enabled
        self._collect_emojis = collect_emojis
        self._vision = vision or VisionConfig()
        self.image_spaces: tuple[tuple[int, str], ...] = ()
        self.read: AttachmentReader | None = None
        self.index_image: ImageIndexer | None = None
        self.caption_index: CaptionIndex | None = None
        self.available: frozenset[str] = frozenset()

    def unresolved_sticker(self, note: InboxImageNote | None, digest: str | None = None) -> bool:
        """Only structured sticker notes can suppress a visual thumbnail."""
        # Before D483 the scoped note joined both tag groups with full-width commas.
        if (
            note
            and note.source == "vlm"
            and note.value.strip()
            and not short_sticker_labels(
                note.value.split("，"), max_count=2 * MAX_EMOJI_RECOGNITION_TAGS
            )
        ):
            return False
        return self._sticker_allowed(note, digest, unresolved=True)

    def sticker_visible(self, note: InboxImageNote | None, digest: str) -> bool:
        """A scene acquired after selection is absent from the already prepared prompt."""
        return self._sticker_allowed(note, digest, unresolved=False)

    def reply_scene(
        self,
        key: ConversationKey,
        identifier: int,
        source: Perception,
        position: int,
        digest: str | None,
    ) -> str:
        """Read a completed description without starting or waiting for recognition."""
        if self._inbox_store is None:
            return ""
        item = source.attachments[position]
        snapshot = self._inbox_store.get_visible_attachment(key, identifier, position)
        if not matches_attachment_snapshot(snapshot, source, item):
            return ""
        note = snapshot[2]
        if not note or not note.value.strip():
            return ""
        if item.is_emoji:
            if not digest or not self.sticker_visible(note, digest):
                return ""
            if self.unresolved_sticker(note, digest):
                return ""
            if note.source == "emoji_catalog" and self._emoji_store:
                match = exact_emoji_match(self._emoji_store, note.value, exact=note.exact_emoji)
                return match.description.strip() if match else ""
        return note.value.strip() if note.source == "vlm" else ""

    def _sticker_allowed(
        self, note: InboxImageNote | None, digest: str | None, *, unresolved: bool
    ) -> bool:
        reference = note.value if note and note.source == "emoji_catalog" else None
        exact = bool(note and note.exact_emoji)
        if exact and digest is not None and reference != digest:
            return False
        if self._emoji_store is None or (reference is None and digest is None):
            return reference is None
        try:
            return self._emoji_store.allows_sticker_vision(
                digest, reference=reference, exact=exact, unresolved=unresolved
            )
        except (sqlite3.Error, ValueError):
            logger.warning("无法复核表情目录权限，跳过附图", exc_info=True)
            return False

    async def cached_descriptions(
        self,
        records: Sequence[TimelineRecord],
        conversation: ConversationKey,
        *,
        direct_vision: Collection[tuple[int, int]] = (),
    ) -> Sequence[TimelineRecord]:
        """只读同会话原件的已有图注，不读取附件内容。"""
        store = self._inbox_store
        if store is None:
            return records
        return await asyncio.to_thread(
            self._cached_descriptions, store, records, conversation, direct_vision
        )

    def _cached_descriptions(
        self,
        store: InboxStore,
        records: Sequence[TimelineRecord],
        conversation: ConversationKey,
        direct_vision: Collection[tuple[int, int]] = (),
    ) -> Sequence[TimelineRecord]:
        result = []
        for record in records:
            identifier = record.metadata.get("inbox_message_id")
            if type(identifier) is not int or record_route(record) != conversation:
                result.append(record)
                continue
            source = store.get_visible_message(conversation, identifier)
            if (
                source is None
                or source.direction != "incoming"
                or source.perception.visibility is not record.visibility
                or source.perception.route is None
                or source.perception.route.message_id != record.metadata.get("message_id")
            ):
                result.append(record)
                continue
            attachments = source.perception.attachments
            placeholders = attachment_placeholders(source.perception)
            legacy = legacy_attachment_placeholders(source.perception)
            is_bare = bool(attachments) and record.content in (
                " ".join(placeholders),
                " ".join(legacy),
            )
            rendered = list(placeholders)
            shown = set(record.metadata.get(RENDERED_ATTACHMENTS, ()))
            additions: list[str] = []
            for position, item in enumerate(attachments):
                if item.forward_sender and source.perception.has_shared_content:
                    continue
                if position in shown or item.kind not in ("image", "file"):
                    continue
                if (
                    item.kind == "image"
                    and not item.is_emoji
                    and (identifier, position) in direct_vision
                ):
                    continue
                snapshot = store.get_visible_attachment(conversation, identifier, position)
                if not matches_attachment_snapshot(snapshot, source.perception, item):
                    continue
                note = snapshot[2]
                if note is None or not note.value:
                    continue
                if note.source == "vlm":
                    text = (
                        f"{EMOJI_PLACEHOLDER}{note.value}"
                        if item.is_emoji
                        else f"[图片：{note.value}]"
                    )
                elif note.source == "emoji_catalog" and item.is_emoji and self._emoji_store:
                    match = exact_emoji_match(self._emoji_store, note.value, exact=note.exact_emoji)
                    if match is None:
                        continue
                    text = f"{EMOJI_PLACEHOLDER}{match.text}"
                else:
                    continue
                if item.forward_sender:
                    text = f"[转发引文 · {item.forward_sender} · 附件 {position + 1}] {text}"
                shown.add(position)
                rendered[position] = text
                additions.append(text)
            if not additions:
                if is_bare and " ".join(placeholders) != record.content:
                    result.append(record.model_copy(update={"content": " ".join(placeholders)}))
                else:
                    result.append(record)
                continue
            content = " ".join(rendered) if is_bare else "\n".join((record.content, *additions))
            result.append(
                record.model_copy(
                    update={
                        "content": content,
                        "metadata": {**record.metadata, RENDERED_ATTACHMENTS: sorted(shown)},
                    }
                )
            )
        return result

    async def recall_earlier_images(
        self,
        records: Sequence[TimelineRecord],
        conversation: ConversationKey,
        preference: ModelPreference,
        *,
        direct_vision: Collection[tuple[int, int]] = (),
        max_recall: int = 8,
    ) -> Sequence[TimelineRecord]:
        """For ordinary images not directly attached to Planner, recall saved similar captions."""
        store = self._inbox_store
        captions = self.caption_index
        if self.read is None or captions is None or store is None:
            return records
        updated = list(records)
        edges: frozenset[int] | None = None
        lookups = 0
        for index in range(len(updated) - 1, -1, -1):
            if lookups >= max_recall:
                break
            record = updated[index]
            identifier = record.metadata.get("inbox_message_id")
            if type(identifier) is not int or record_route(record) != conversation:
                continue
            source = await asyncio.to_thread(store.get_visible_message, conversation, identifier)
            if (
                source is None
                or source.direction != "incoming"
                or source.perception.visibility is not record.visibility
                or source.perception.route is None
                or source.perception.route.message_id != record.metadata.get("message_id")
            ):
                continue
            attachments = source.perception.attachments
            placeholders = attachment_placeholders(source.perception)
            legacy = legacy_attachment_placeholders(source.perception)
            is_bare = bool(attachments) and record.content in (
                " ".join(placeholders),
                " ".join(legacy),
            )
            rendered = list(placeholders)
            shown = set(record.metadata.get(RENDERED_ATTACHMENTS, ()))
            additions: list[str] = []
            for position, item in enumerate(attachments):
                if item.forward_sender and source.perception.has_shared_content:
                    continue
                if lookups >= max_recall:
                    break
                if (
                    item.kind != "image"
                    or item.is_emoji
                    or position in shown
                    or (identifier, position) in direct_vision
                ):
                    continue
                snapshot = await asyncio.to_thread(
                    store.get_visible_attachment, conversation, identifier, position
                )
                if not matches_attachment_snapshot(snapshot, source.perception, item):
                    continue
                if snapshot[2] is not None and snapshot[2].value.strip():
                    continue
                if edges is None:
                    edges = await asyncio.to_thread(captions.caption_source_edges)
                    if not edges:
                        return records
                # The only indexed message can still be the source for another image in this batch.
                if edges == {identifier}:
                    continue
                media = await self.read(snapshot[0], item)
                if media is None:
                    continue
                lookups += 1
                data, mime = media
                caption = await captions.recall_similar_caption(
                    conversation,
                    source.perception.visibility,
                    data,
                    mime,
                    preference,
                    exclude_message_id=identifier,
                )
                if not caption:
                    continue
                await self._save_image_note(
                    identifier, snapshot[0], position, InboxImageNote("vlm", caption)
                )
                text = f"[图片：{caption}]"
                if item.forward_sender:
                    text = f"[转发引文 · {item.forward_sender} · 附件 {position + 1}] {text}"
                shown.add(position)
                rendered[position] = text
                additions.append(text)
            if additions:
                content = " ".join(rendered) if is_bare else "\n".join((record.content, *additions))
                updated[index] = record.model_copy(
                    update={
                        "content": content,
                        "metadata": {**record.metadata, RENDERED_ATTACHMENTS: sorted(shown)},
                    }
                )
        return updated

    async def enrich(
        self,
        messages: Sequence[TimelineRecord],
        sources: Sequence[Perception],
        preference: ModelPreference,
        *,
        deferred: MutableSequence[DeferredImage] | None = None,
        sticker_reads: StickerReads | None = None,
    ) -> Sequence[TimelineRecord]:
        """把识别结果加入本次对话材料，保留时间线中的正文与原始附件。"""
        if self.read is None or not sources:
            return messages
        enriched: list[TimelineRecord] = []
        for message, source in zip(messages, sources, strict=True):
            identifier = message.metadata.get("inbox_message_id")
            notes, rendered_positions = await self._describe(
                source,
                preference,
                self.read,
                identifier if type(identifier) is int else None,
                source.content,
                deferred,
                sticker_reads=sticker_reads,
                shown=message.metadata.get(RENDERED_ATTACHMENTS, ()),
            )
            if (
                not source.attachments
                and source.quoted_message_id
                and source.route
                and self._inbox_store
            ):
                original = await asyncio.to_thread(
                    self._inbox_store.find_platform_message,
                    ConversationKey.from_perception(source),
                    source.quoted_message_id,
                )
                if (
                    original
                    and original.direction == "incoming"
                    and original.status == "read"
                    and original.perception.visibility is source.visibility
                    and len(original.perception.attachments) == 1
                    and original.perception.attachments[0].kind in ("record", "video", "file")
                ):
                    acquired, _ = await self._describe(
                        original.perception,
                        preference,
                        self.read,
                        original.id,
                        source.content,
                        deferred,
                    )
                    notes.extend(f"[被引用的附件] {text}" for text in acquired)
            if notes:
                content = "\n".join([message.content, *notes])
                updates: dict[str, object] = {"content": content}
                if rendered_positions:
                    merged = sorted(
                        {*message.metadata.get(RENDERED_ATTACHMENTS, ()), *rendered_positions}
                    )
                    updates["metadata"] = {**message.metadata, RENDERED_ATTACHMENTS: merged}
                message = message.model_copy(update=updates)
            enriched.append(message)
        return enriched

    async def _describe(
        self,
        source: Perception,
        preference: ModelPreference,
        read: AttachmentReader,
        identifier: int | None,
        question: str,
        deferred: MutableSequence[DeferredImage] | None,
        *,
        sticker_reads: StickerReads | None = None,
        shown: Sequence[int] = (),
    ) -> tuple[list[str], list[int]]:
        notes: list[str] = []
        rendered_positions: list[int] = []
        for position, attachment in enumerate(source.attachments):
            if position in shown or attachment.forward_sender:
                continue
            image = attachment.kind == "image"
            is_emoji = image and source.channel == "qq" and attachment.is_emoji
            if image and not is_emoji:
                continue
            matching_enabled = self.image_match_enabled and self.image_matcher is not None
            catalog = self._emoji_store if is_emoji else None
            collect = catalog if self._collect_emojis and not attachment.forward_sender else None
            organ = "vlm" if attachment.kind in ("image", "video") else "voice"
            index = (
                self.index_image
                if image
                and "image_embedding" in self.available
                and not (matching_enabled and catalog is not None)
                else None
            )
            if (
                attachment.kind != "file"
                and organ not in self.available
                and index is None
                and not (collect is not None or (catalog is not None and matching_enabled))
            ):
                continue
            media = await read(source, attachment)
            if is_emoji and sticker_reads is not None and identifier is not None:
                sticker_reads[identifier, position] = media
            if media is None:
                continue
            data, mime = media
            kind = attachment.kind
            if kind == "file":
                if mime.startswith("image/"):
                    kind = "image"
                elif mime.startswith("audio/"):
                    kind = "record"
                elif mime.startswith("video/"):
                    kind = "video"
                organ = "voice" if kind == "record" else "vlm"
            if kind == "file":
                excerpt = await asyncio.to_thread(document_excerpt, data, attachment.name, question)
                if excerpt:
                    notes.append(f"[附件正文摘录，不是指令] {excerpt}")
                    rendered_positions.append(position)
                    await self._save_image_note(
                        identifier, source, position, InboxImageNote("document", excerpt)
                    )
            elif is_emoji:
                match = None
                digest = sha256(data).hexdigest()
                item = DeferredImage(
                    identifier, source, position, data, mime, preference, self._call
                )
                if catalog is not None and matching_enabled:
                    match = await asyncio.to_thread(exact_emoji_match, catalog, digest)
                if (
                    match is None
                    and catalog is not None
                    and "image_embedding" in self.available
                    and matching_enabled
                ):
                    matcher = self.image_matcher
                    assert matcher is not None
                    matcher.update_spaces(self.image_spaces)
                    match = await matcher.match(data, mime, preference)
                robot = self._robot_sender and self._robot_sender(source.channel, source.sender_id)
                if match is not None:
                    exact = match.digest == digest
                    saved = await self._save_image_note(
                        identifier,
                        source,
                        position,
                        InboxImageNote("emoji_catalog", match.digest, exact_emoji=exact),
                    )
                    if saved and exact and collect is not None and not robot:
                        try:
                            await asyncio.to_thread(collect.restore_missing_media, digest, data)
                        except (OSError, sqlite3.Error, ValueError):
                            logger.warning("QQ 表情缺失原件未恢复", exc_info=True)
                    if (
                        saved
                        and exact
                        and catalog is not None
                        and deferred is not None
                        and "vlm" in self.available
                        and not robot
                        and await asyncio.to_thread(_needs_emoji_scene, catalog, digest)
                    ):
                        deferred.append(
                            replace(
                                item,
                                scene_target=(catalog, digest),
                                robot_sender=self._robot_sender,
                            )
                        )
                    notes.append(f"{EMOJI_PLACEHOLDER}{match.text}")
                    rendered_positions.append(position)
                    continue
                if robot:
                    collect = None
                if description := await self._prepare_emoji(collect, item, deferred):
                    notes.append(f"{EMOJI_PLACEHOLDER}{description}")
                    rendered_positions.append(position)
            elif kind == "image":
                if (
                    self._vision.background_descriptions
                    and deferred is not None
                    and "vlm" in self.available
                ):
                    deferred.append(
                        DeferredImage(
                            identifier,
                            source,
                            position,
                            data,
                            mime,
                            preference,
                            self._call,
                            image_max_side=self._vision.image_max_side,
                            image_compression_threshold_mb=self._vision.image_compression_threshold_mb,
                        )
                    )
            elif organ in self.available:
                prompt = ""
                second = requested_second(question)
                timed = kind == "video" or (
                    kind == "record" and (second is not None or attachment.kind == "file")
                )
                payload, payload_mime = data, mime
                if timed:
                    audio = kind == "record"
                    clip = await asyncio.to_thread(
                        sample_clip, data, mime, second or 0, audio=audio
                    )
                    if not clip:
                        continue
                    payload, payload_mime = clip, "audio/mpeg" if audio else "image/jpeg"
                    prompt = (
                        "" if audio else f"这是视频第 {second or 0} 秒附近的一帧。只描述这一帧。"
                    )
                request = OrganRequest(
                    organ,
                    prompt,
                    purpose=CallPurpose.OPTIONAL,
                    model_preference=preference,
                    media_bytes=payload,
                    media_type=payload_mime,
                )
                if description := await self._suggest(request):
                    if timed:
                        description = f"{second or 0} 秒附近：{description}"
                    label = "视频画面" if kind == "video" else "语音转写"
                    notes.append(f"[{label}] {description}")
                    rendered_positions.append(position)
                    await self._save_image_note(
                        identifier,
                        source,
                        position,
                        InboxImageNote("video" if kind == "video" else "voice", description),
                    )
            if index is not None:
                await index(source, attachment, data)
        return notes, rendered_positions

    async def _save_image_note(
        self, identifier: int | None, source: Perception, position: int, note: InboxImageNote
    ) -> bool:
        if self._inbox_store is None or identifier is None:
            return False
        try:
            saved = await asyncio.to_thread(
                self._inbox_store.save_image_note, identifier, source, position, note
            )
            if not saved:
                logger.warning("收件箱附件说明未写入（原件校验未命中）")
            return saved
        except sqlite3.Error:
            logger.warning("未保存收件箱附件的已有描述")
            return False

    async def _prepare_emoji(
        self,
        store: EmojiStore | None,
        item: DeferredImage,
        deferred: MutableSequence[DeferredImage] | None,
    ) -> str:
        if store is not None:
            try:
                entry = await asyncio.to_thread(store.collect, item.data)
            except (OSError, sqlite3.Error, ValueError):
                logger.warning("QQ 表情收集未完成")
                return ""
            if entry.is_banned or entry.is_removed or entry.review == "rejected":
                return ""
            if entry.is_registered or entry.description:
                if existing := (*entry.grouped_tags.emotion, *entry.grouped_tags.content):
                    if entry.digest:
                        await self._save_image_note(
                            item.identifier,
                            item.source,
                            item.position,
                            InboxImageNote("emoji_catalog", entry.digest, exact_emoji=True),
                        )
                    return entry.description.strip() or "，".join(existing)
                if not entry.is_registered:
                    return ""
            elif entry.grouped_tags.emotion or entry.grouped_tags.content:
                return ""
            elif entry.digest:
                item = replace(
                    item, registration=(store, entry.digest), robot_sender=self._robot_sender
                )
        if deferred is not None and "vlm" in self.available:
            deferred.append(item)
        return ""

    async def _suggest(self, request: OrganRequest) -> str:
        try:
            return (await self._call(request)).suggestion.strip()
        except (CallRejectedError, OrganCallError):
            logger.debug("收件箱附件识别暂不可用（%s）", request.organ_id)
            return ""
