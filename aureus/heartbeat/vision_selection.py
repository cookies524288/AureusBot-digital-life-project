"""从本轮当前会话的可见原件选择普通图，仅为视觉调用准备缩略图。"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from PIL import Image

from aureus.common import VisionConfig
from aureus.common.qq_names import qq_sender_label
from aureus.organs import VisionImage
from aureus.timeline import TimelineRecord, VisibilityScope

from .chat_history import record_route
from .emoji_recognition import prepare_emoji_image, verify_static_image
from .events import EVENT_MESSAGE
from .inbox_media import AttachmentReader
from .inbox_store import ConversationKey, InboxStore
from .perception import MediaReference, Perception

logger = logging.getLogger(__name__)
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_IMAGE_PIXELS = 16_000_000


def prepare_vision_image(data: bytes, mime: str, side: int) -> tuple[bytes, str]:
    """Keep the GIF frame budget, but allow ordinary screenshots to reach resizing."""
    if mime == "image/gif":
        _, data, mime = prepare_emoji_image(data, mime, upscale_frames=False)
    else:
        if not data or len(data) > _MAX_IMAGE_BYTES:
            raise ValueError("图片原件为空或超过大小限制。")
        verify_static_image(data, mime, _MAX_IMAGE_PIXELS)
    with Image.open(BytesIO(data)) as original:
        transparent = "A" in original.getbands() or "transparency" in original.info
        with original.convert("RGBA" if transparent else "RGB") as image:
            image.thumbnail((side, side), Image.Resampling.LANCZOS)
            image.info.clear()
            png = transparent or mime == "image/png"
            with BytesIO() as output:
                image.save(output, format="PNG" if png else "JPEG")
                return output.getvalue(), "image/png" if png else "image/jpeg"


@dataclass(frozen=True)
class SelectedImage:
    """在本轮重新核验附件位置与源身份时使用；不会发给模型。"""

    image: VisionImage
    inbox_id: int
    position: int
    source: Perception
    attachment: MediaReference


def _same_image_source(stored: Perception, expected: Perception) -> bool:
    """Resolving a forward can replace the preview and append attributed attachments."""
    if (
        stored.visibility is not expected.visibility
        or stored.route != expected.route
        or stored.sender_id != expected.sender_id
    ):
        return False
    if stored.content == expected.content and stored.attachments == expected.attachments:
        return True
    count = len(expected.attachments)
    if (
        stored.attachments[:count] != expected.attachments
        or any(not item.forward_sender for item in stored.attachments[count:])
        or len(stored.components) != len(expected.components)
    ):
        return False
    resolved = False
    for before, after in zip(expected.components, stored.components, strict=True):
        if before == after:
            continue
        if (
            before.kind != "forward"
            or before.text != "[合并转发] …"
            or not before.forward_id
            or after.kind != before.kind
            or after.position != before.position
            or after.forward_id != before.forward_id
        ):
            return False
        resolved = True
    return resolved


def visible_images(
    store: InboxStore, key: ConversationKey, selected: Sequence[SelectedImage]
) -> tuple[VisionImage, ...]:
    """实际使用前再次核对原件，不能沿用已经撤回的图片。"""
    result = []
    for item in selected:
        try:
            snapshot = store.get_visible_image(key, item.inbox_id, item.position)
        except sqlite3.Error:
            logger.warning("视觉原件快照复核失败，已跳过")
            continue
        if snapshot is not None and (
            snapshot[0].route,
            snapshot[0].sender_id,
            snapshot[0].visibility,
            snapshot[1],
        ) == (item.source.route, item.source.sender_id, item.source.visibility, item.attachment):
            result.append(item.image)
    return tuple(result)


async def select_vision_images(
    config: VisionConfig,
    store: InboxStore,
    read: AttachmentReader,
    permits: Callable[[ConversationKey], bool],
    key: ConversationKey,
    visibility: VisibilityScope,
    messages: Sequence[TimelineRecord],
    sources: Sequence[Perception],
    history: Sequence[TimelineRecord],
) -> tuple[SelectedImage, ...]:
    """最新优先；只在本轮给出的窗口内复核原件，不自行从其它范围补图。"""
    if not config.enabled or not config.max_images_per_request or not permits(key):
        return ()
    current_sources = {
        source.route.message_id: source
        for source in sources
        if source.route and ConversationKey.from_perception(source) == key
    }
    current_ids = {row.metadata.get("inbox_message_id") for row in messages}
    records = sorted(
        (*history[-config.history_scan_limit :], *messages),
        key=lambda row: (row.timestamp, row.id),
        reverse=True,
    )
    selected: list[SelectedImage] = []
    digests: set[bytes] = set()
    for record in records:
        identifier = record.metadata.get("inbox_message_id")
        message_id = record.metadata.get("message_id")
        if (
            type(identifier) is not int
            or not isinstance(message_id, str)
            or record.event_type != EVENT_MESSAGE
            or record_route(record) != key
            or record.visibility is not visibility
        ):
            continue
        current = current_sources.get(message_id)
        if identifier in current_ids and (current is None or not current.attachments):
            continue
        if not permits(key):
            return ()
        try:
            row = await asyncio.to_thread(store.get_visible_message, key, identifier)
            if (
                row is None
                or row.direction != "incoming"
                or (identifier not in current_ids and row.status != "read")
            ):
                continue
            source = row.perception
            if (
                source.visibility is not visibility
                or source.route is None
                or source.route.message_id != message_id
                or source.sender_id != record.actor_id
                or (
                    identifier in current_ids
                    and (current is None or not _same_image_source(source, current))
                )
            ):
                continue
            for position, attachment in reversed(tuple(enumerate(source.attachments))):
                if attachment.kind != "image" or attachment.is_emoji or attachment.forward_sender:
                    continue
                if not permits(key):
                    return ()
                snapshot = await asyncio.to_thread(
                    store.get_visible_image, key, identifier, position
                )
                if snapshot is None or snapshot[:2] != (source, attachment):
                    continue
                try:
                    media = await read(source, attachment)
                    if media is None:
                        logger.info("跳过未读取的视觉原件")
                        continue
                    data, mime = media
                    digest = (await asyncio.to_thread(sha256, data)).digest()
                    if digest in digests:
                        continue
                    payload, kind = await asyncio.to_thread(
                        prepare_vision_image, data, mime, config.image_max_side
                    )
                except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
                    logger.info("跳过读取或解码失败的视觉原件")
                    continue
                digests.add(digest)
                sender = qq_sender_label(
                    row.bot_sender_name, source.sender_group_card, name_limit=32
                )
                label = (
                    f"{sender} / {record.timestamp.isoformat(timespec='minutes')}"
                    f" · 来信 m{record.id}"
                )
                selected.append(
                    SelectedImage(
                        VisionImage(payload, kind, record.id, label),
                        identifier,
                        position,
                        source,
                        attachment,
                    )
                )
                if len(selected) == config.max_images_per_request:
                    return tuple(selected)
        except sqlite3.Error:
            logger.warning("读取视觉原件快照失败，跳过该记录")
    return tuple(selected)
