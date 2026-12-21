"""Select permitted ordinary pictures and unresolved stickers for visual routes."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from hashlib import sha256

from PIL import Image

from aureus.common import VisionConfig
from aureus.common.qq_names import qq_sender_label
from aureus.organs import VisionImage
from aureus.timeline import TimelineRecord, VisibilityScope

from .chat_history import record_route
from .events import EVENT_MESSAGE
from .inbox_media import AttachmentReader, InboxMedia, StickerReads
from .inbox_queries import matches_attachment_snapshot
from .inbox_store import ConversationKey, InboxStore
from .perception import MediaReference, Perception, same_image_source
from .vision_image import prepare_sticker_thumbnail, prepare_vision_image

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SelectedImage:
    """在本轮重新核验附件位置与源身份时使用；不会发给模型。"""

    image: VisionImage
    inbox_id: int
    position: int
    source: Perception
    attachment: MediaReference
    digest: str


@dataclass
class StickerSelection:
    """One turn's original reads, shared only until the mixed visual selection is ready."""

    media: InboxMedia
    reads: StickerReads = field(default_factory=dict)
    enriched: asyncio.Event = field(default_factory=asyncio.Event)
    ordinary_positions: set[tuple[int, int]] = field(default_factory=set)


@dataclass(frozen=True)
class _Sticker:
    record_id: int
    inbox_id: int
    position: int
    source: Perception
    label: str


type _Candidate = SelectedImage | _Sticker


def visible_images(
    store: InboxStore,
    key: ConversationKey,
    selected: Sequence[SelectedImage],
    media: InboxMedia | None = None,
) -> tuple[VisionImage, ...]:
    """实际使用前再次核对原件，不能沿用已经撤回的图片。"""
    result = []
    for item in selected:
        try:
            snapshot = store.get_visible_image(key, item.inbox_id, item.position)
        except sqlite3.Error:
            logger.warning("视觉原件快照复核失败，已跳过")
            continue
        if not matches_attachment_snapshot(snapshot, item.source, item.attachment):
            continue
        if item.attachment.is_emoji and (
            media is None or not media.sticker_visible(snapshot[2], item.digest)
        ):
            continue
        result.append(item.image)
    return tuple(result)


def _label(sender_name: str, source: Perception, record: TimelineRecord) -> str:
    sender = qq_sender_label(sender_name, source.sender_group_card, name_limit=32)
    return f"{sender} / {record.timestamp.isoformat(timespec='minutes')} · 来信 m{record.id}"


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
    *,
    stickers: StickerSelection | None = None,
) -> tuple[SelectedImage, ...]:
    """Read ordinary images in parallel with enrichment, then resolve sticker candidates once."""
    if not config.enabled or not config.max_images_per_request or not permits(key):
        return ()
    candidates: list[_Candidate] | None = [] if stickers is not None else None
    ordinary = await _select_ordinary(
        config, store, read, permits, key, visibility, messages, sources, history, candidates
    )
    if stickers is None or candidates is None:
        return ordinary
    await stickers.enriched.wait()
    try:
        stickers.ordinary_positions.update((item.inbox_id, item.position) for item in ordinary)
        if len(candidates) == len(ordinary):
            return ordinary
        return await _select_mixed(
            config, store, stickers.media, permits, key, candidates, stickers.reads
        )
    finally:
        stickers.reads.clear()


async def _select_ordinary(
    config: VisionConfig,
    store: InboxStore,
    read: AttachmentReader,
    permits: Callable[[ConversationKey], bool],
    key: ConversationKey,
    visibility: VisibilityScope,
    messages: Sequence[TimelineRecord],
    sources: Sequence[Perception],
    history: Sequence[TimelineRecord],
    candidates: list[_Candidate] | None,
) -> tuple[SelectedImage, ...]:
    """Collect sticker positions alongside ordinary images in the same bounded window."""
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
    digests: set[str] = set()
    seen_messages: set[int] = set()
    for record in records:
        identifier = record.metadata.get("inbox_message_id")
        message_id = record.metadata.get("message_id")
        if (
            type(identifier) is not int
            or identifier in seen_messages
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
                    and (
                        current is None
                        or not same_image_source(source, current, allow_renames=True)
                    )
                )
            ):
                continue
            # A current message can also appear in the read history of the same round.
            seen_messages.add(identifier)
            for position, attachment in reversed(tuple(enumerate(source.attachments))):
                if attachment.kind != "image" or attachment.forward_sender:
                    continue
                if attachment.is_emoji:
                    if candidates is not None and source.channel == "qq":
                        label = _label(row.bot_sender_name, source, record)
                        candidates.append(_Sticker(record.id, identifier, position, source, label))
                    continue
                if not permits(key):
                    return ()
                snapshot = await asyncio.to_thread(
                    store.get_visible_image, key, identifier, position
                )
                if not matches_attachment_snapshot(snapshot, source, attachment):
                    continue
                try:
                    media = await read(snapshot[0], attachment)
                    if media is None:
                        logger.info("跳过未读取的视觉原件")
                        continue
                    data, mime = media
                    digest = (await asyncio.to_thread(sha256, data)).hexdigest()
                    if digest in digests:
                        continue
                    payload, kind = await asyncio.to_thread(
                        prepare_vision_image,
                        data,
                        mime,
                        config.image_max_side,
                        threshold_mb=config.image_compression_threshold_mb,
                    )
                except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
                    logger.info("跳过读取或解码失败的视觉原件")
                    continue
                digests.add(digest)
                label = _label(row.bot_sender_name, source, record)
                selected.append(
                    SelectedImage(
                        VisionImage(payload, kind, record.id, label),
                        identifier,
                        position,
                        snapshot[0],
                        attachment,
                        digest,
                    )
                )
                if candidates is not None:
                    candidates.append(selected[-1])
                if len(selected) == config.max_images_per_request:
                    return tuple(selected)
        except sqlite3.Error:
            logger.warning("读取视觉原件快照失败，跳过该记录")
    return tuple(selected)


async def _select_mixed(
    config: VisionConfig,
    store: InboxStore,
    media: InboxMedia,
    permits: Callable[[ConversationKey], bool],
    key: ConversationKey,
    candidates: Sequence[_Candidate],
    reads: StickerReads,
) -> tuple[SelectedImage, ...]:
    """Resolve stickers after enrichment, in the same newest-first order as ordinary images."""
    selected: list[SelectedImage] = []
    digests: set[str] = set()
    for item in candidates:
        if not permits(key):
            return ()
        if isinstance(item, SelectedImage):
            if item.digest in digests:
                continue
            image = item
        else:
            try:
                image = await _select_sticker(
                    item, store, media, key, config.image_max_side, reads, digests, permits
                )
            except (
                sqlite3.Error,
                OSError,
                ValueError,
                SyntaxError,
                EOFError,
                Image.DecompressionBombError,
            ):
                logger.info("跳过读取或解码失败的视觉表情原件")
                continue
            if image is None:
                continue
        selected.append(image)
        digests.add(image.digest)
        if len(selected) == config.max_images_per_request:
            break
    return tuple(selected) if permits(key) else ()


async def _select_sticker(
    item: _Sticker,
    store: InboxStore,
    media: InboxMedia,
    key: ConversationKey,
    side: int,
    reads: StickerReads,
    digests: set[str],
    permits: Callable[[ConversationKey], bool],
) -> SelectedImage | None:
    attachment = item.source.attachments[item.position]
    snapshot = await asyncio.to_thread(store.get_visible_image, key, item.inbox_id, item.position)
    if not matches_attachment_snapshot(snapshot, item.source, attachment):
        return None
    note = snapshot[2]
    location = item.inbox_id, item.position
    if location in reads:
        original = reads.pop(location)
    else:
        if note and not await asyncio.to_thread(media.unresolved_sticker, note):
            return None
        if not permits(key) or media.read is None:
            return None
        original = await media.read(snapshot[0], attachment)
    if not original or not permits(key):
        return None
    data, mime = original
    digest = (await asyncio.to_thread(sha256, data)).hexdigest()
    if digest in digests or not await asyncio.to_thread(media.unresolved_sticker, note, digest):
        return None
    payload, kind = await asyncio.to_thread(prepare_sticker_thumbnail, data, mime, side)
    return SelectedImage(
        VisionImage(payload, kind, item.record_id, f"{item.label} · 表情包"),
        item.inbox_id,
        item.position,
        snapshot[0],
        attachment,
        digest,
    )
