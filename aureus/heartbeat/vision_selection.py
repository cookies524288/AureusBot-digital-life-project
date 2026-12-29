"""Select permitted ordinary pictures and unresolved stickers for visual routes.

Bounded retention and delayed transforms adapted from MaiBot 1.4.8,
src/maisaka/visual/{message_limiter,deferred_images}.py (GPL-3.0).
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
from typing import Literal

from PIL import Image

from aureus.common import VisionConfig
from aureus.common.image_signatures import image_mime
from aureus.common.qq_names import qq_sender_label
from aureus.organs import VisionImage
from aureus.timeline import TimelineRecord, VisibilityScope

from .chat_history import record_route
from .dialogue_format import GIF_READING_HINT
from .emoji_recognition import prepare_emoji_image
from .events import EVENT_MESSAGE
from .inbox_media import AttachmentReader, InboxMedia, StickerReads
from .inbox_projection import reply_handle
from .inbox_queries import matches_attachment_snapshot
from .inbox_store import ConversationKey, InboxStore
from .perception import MediaReference, Perception, same_image_source
from .vision_image import (
    CHAT_THUMBNAIL_SIDE,
    VisionVariant,
    prepare_vision_variant,
)
from .vision_image import (
    prepare_vision_image as prepare_vision_image,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SelectedImage:
    """在本轮重新核验附件位置与源身份时使用；不会发给模型。"""

    image: VisionImage = field(repr=False)
    inbox_id: int
    position: int
    source: Perception = field(repr=False)
    attachment: MediaReference = field(repr=False)
    digest: str = field(repr=False)
    tier: Literal["high", "thumbnail"]
    width: int
    height: int
    rank: int
    is_gif: bool = False
    gif_thumbnail: VisionVariant | None = field(default=None, repr=False)

    @property
    def location(self) -> tuple[int, int]:
        """Identify the original position within this window."""
        return self.inbox_id, self.position


@dataclass
class StickerSelection:
    """One turn's original reads, shared only until the mixed visual selection is ready."""

    media: InboxMedia
    reads: StickerReads = field(default_factory=dict, repr=False)
    enriched: asyncio.Event = field(default_factory=asyncio.Event)
    ordinary_positions: set[tuple[int, int]] = field(default_factory=set)


type Location = tuple[int, int]


@dataclass(frozen=True)
class VisionSlot:
    """Original attachment address and transcript order within a verified window."""

    record_id: int
    inbox_id: int
    position: int
    kind: Literal["image", "sticker"]
    timestamp: datetime

    @property
    def location(self) -> Location:
        """Identify the original position within this window."""
        return self.inbox_id, self.position

    @property
    def order(self) -> tuple[datetime, int, int]:
        """Order records independently of the priority used for retention."""
        return self.timestamp, self.record_id, self.position


@dataclass(frozen=True)
class VisionSelectionLimits:
    """Total images and included high-detail positions for a single attempt."""

    max_images: int
    high_detail: int


@dataclass(frozen=True)
class VisionPriorities:
    """Positions already resolved from structured sources within this inventory."""

    target: frozenset[Location] = frozenset()
    references: frozenset[Location] = frozenset()
    explicit: frozenset[Location] = frozenset()


@dataclass(frozen=True)
class VisionSelection:
    """Retained originals in display order and verified duplicate links."""

    selected: tuple[SelectedImage, ...] = ()
    aliases: dict[Location, Location] = field(default_factory=dict)


@dataclass(repr=False)
class VisionInventory:
    """One fixed window. Every position belongs to the same full account and conversation."""

    config: VisionConfig
    store: InboxStore
    read: AttachmentReader
    permits: Callable[[ConversationKey], bool]
    key: ConversationKey
    stickers: StickerSelection | None = None
    slots: tuple[VisionSlot, ...] = ()
    sources: dict[int, Perception] = field(default_factory=dict)
    labels: dict[int, str] = field(default_factory=dict)
    current: set[int] = field(default_factory=set)
    variants: dict[Location, SelectedImage] = field(default_factory=dict)
    digests: dict[Location, str] = field(default_factory=dict)
    planner_locations: frozenset[Location] | None = None

    def record_planner_dispatch(self, locations: Collection[Location] | None) -> None:
        """Keep successful main Planner exposure separate from speculative selection."""
        self.planner_locations = None if locations is None else frozenset(locations)

    def _quote(self, current: Perception) -> tuple[int, int | None] | None:
        message_id = current.quoted_message_id
        if current.channel != "qq" or not message_id:
            return None
        matches = [
            (identifier, source)
            for identifier, source in self.sources.items()
            if source.route
            and source.route.message_id == message_id
            and ConversationKey.from_perception(source) == self.key
            and source.visibility is current.visibility
        ]
        if len(matches) != 1:
            return None
        [(identifier, original)] = matches
        replies = [part for part in current.components if part.kind == "reply"]
        if not replies:
            return identifier, None
        # OneBot identifies a message. Inbox resolves target_account_id to its author.
        if len(replies) != 1:
            return None
        [reply] = replies
        if reply.target_message_id != message_id or reply.target_account_id not in (
            None,
            original.sender_id,
        ):
            return None
        position = reply.attachment_index
        if position is not None and (type(position) is not int or position < 0):
            return None
        return identifier, position

    def priorities(
        self, *, target: Perception | None = None, final: bool = False
    ) -> VisionPriorities:
        """Bind only structured one-hop references and an already verified reply target."""
        targets = {
            identifier
            for identifier, source in self.sources.items()
            if target and same_image_source(source, target, allow_renames=True)
        }
        if len(targets) != 1:
            targets.clear()
        references: set[Location] = set()
        explicit: set[Location] = set()
        for identifier in targets if final else self.current:
            reference = self._quote(self.sources[identifier])
            if reference is None:
                continue
            owner, position = reference
            for slot in self.slots:
                if slot.inbox_id != owner:
                    continue
                if position is None:
                    references.add(slot.location)
                elif position == slot.position:
                    explicit.add(slot.location)
        return VisionPriorities(
            target=frozenset(slot.location for slot in self.slots if slot.inbox_id in targets),
            references=frozenset(references),
            explicit=frozenset(explicit),
        )

    def submission_visible(
        self,
        selected: Sequence[SelectedImage],
        aliases: Sequence[tuple[Location, Location]],
        media: InboxMedia,
    ) -> bool:
        """Recheck both sides of each displayed link without fetching any files."""
        if len(visible_images(self.store, self.key, selected, media)) != len(selected):
            return False
        if not aliases:
            return True
        owners = {item.location: item.digest for item in selected}
        for location, owner in aliases:
            source = self.sources[location[0]]
            digest = self.digests[location]
            if owners.get(owner) != digest or not _source_visible(
                self.store,
                self.key,
                location,
                source,
                source.attachments[location[1]],
                digest,
                media,
            ):
                return False
        return True

    def release(self) -> None:
        """Drop retained image bytes without invalidating the source map."""
        self.variants.clear()
        if self.stickers:
            self.stickers.reads.clear()


def rank_vision_slots(
    slots: Sequence[VisionSlot],
    *,
    target: Collection[Location] = frozenset(),
    references: Collection[Location] = frozenset(),
    explicit: Collection[Location] = frozenset(),
) -> tuple[VisionSlot, ...]:
    """Strongest reason wins. Break ties by descending timestamp, record and position."""

    def preference(slot: VisionSlot) -> tuple[int, tuple[datetime, int, int]]:
        location = slot.location
        if location in explicit:
            return 3, slot.order
        if location in references:
            return 2, slot.order
        return int(location in target), slot.order

    return tuple(sorted(slots, key=preference, reverse=True))


def _source_visible(
    store: InboxStore,
    key: ConversationKey,
    location: Location,
    source: Perception,
    attachment: MediaReference,
    digest: str,
    media: InboxMedia | None,
) -> bool:
    try:
        snapshot = store.get_visible_image(key, *location)
    except sqlite3.Error:
        logger.warning("视觉原件快照复核失败，已跳过")
        return False
    if not matches_attachment_snapshot(snapshot, source, attachment):
        return False
    return not attachment.is_emoji or (
        media is not None and media.sticker_visible(snapshot[2], digest)
    )


def visible_images(
    store: InboxStore,
    key: ConversationKey,
    selected: Sequence[SelectedImage],
    media: InboxMedia | None = None,
) -> tuple[VisionImage, ...]:
    """实际使用前再次核对原件，不能沿用已经撤回的图片。"""
    return tuple(
        item.image
        for item in selected
        if _source_visible(
            store, key, item.location, item.source, item.attachment, item.digest, media
        )
    )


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
    inventory: VisionInventory | None = None,
) -> tuple[SelectedImage, ...]:
    """Keep the pre-inline caller contract and its newest-first request order."""
    inventory = await collect_vision_inventory(
        config,
        store,
        read,
        permits,
        key,
        visibility,
        messages,
        sources,
        history,
        stickers=stickers,
        inventory=inventory,
    )
    total = config.max_images_per_request
    result = await prepare_vision_selection(
        inventory, VisionPriorities(), VisionSelectionLimits(total, total)
    )
    return tuple(reversed(result.selected))


async def collect_vision_inventory(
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
    inventory: VisionInventory | None = None,
) -> VisionInventory:
    """Enumerate the current batch and bounded read history without opening media."""
    if inventory is None:
        inventory = VisionInventory(config, store, read, permits, key, stickers)
    elif inventory.key != key or inventory.store is not store or inventory.sources:
        raise ValueError("An inventory must be new and belong to this conversation")
    if not config.enabled or not config.max_images_per_request or not permits(key):
        return inventory
    current_sources: dict[str, Perception | None] = {}
    for source in sources:
        if source.route and ConversationKey.from_perception(source) == key:
            message_id = source.route.message_id
            if current_sources.setdefault(message_id, source) != source:
                current_sources[message_id] = None
    current_ids = {
        row.metadata.get("inbox_message_id")
        for row in messages
        if reply_handle(row) >= 0 and not row.metadata.get("qq_social_notice")
    }
    records = sorted(
        (*history[-config.history_scan_limit :], *messages),
        key=lambda row: (row.timestamp, row.id),
        reverse=True,
    )
    slots: list[VisionSlot] = []
    for record in records:
        identifier = record.metadata.get("inbox_message_id")
        message_id = record.metadata.get("message_id")
        if (
            type(identifier) is not int
            or identifier in inventory.sources
            or not isinstance(message_id, str)
            or record.event_type != EVENT_MESSAGE
            or reply_handle(record) < 0
            or record.metadata.get("qq_social_notice")
            or record_route(record) != key
            or record.visibility is not visibility
        ):
            continue
        current = current_sources.get(message_id)
        if identifier in current_ids and current is None:
            continue
        if not permits(key):
            return inventory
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
            inventory.sources[identifier] = source
            inventory.labels[identifier] = _label(row.bot_sender_name, source, record)
            if identifier in current_ids:
                inventory.current.add(identifier)
            for position, attachment in enumerate(source.attachments):
                if attachment.kind != "image" or attachment.forward_sender:
                    continue
                if attachment.is_emoji and (stickers is None or source.channel != "qq"):
                    continue
                slots.append(
                    VisionSlot(
                        record.id,
                        identifier,
                        position,
                        "sticker" if attachment.is_emoji else "image",
                        record.timestamp,
                    )
                )
        except sqlite3.Error:
            logger.warning("Failed to read the visual source snapshot")
    inventory.slots = tuple(sorted(slots, key=lambda slot: slot.order))
    return inventory


async def prepare_vision_selection(
    inventory: VisionInventory,
    priorities: VisionPriorities,
    limits: VisionSelectionLimits,
    *,
    allowed: Collection[Location] | None = None,
    carryover: Collection[Location] | None = None,
) -> VisionSelection:
    """Admit by priority, then reconstruct the retained transcript in source order."""
    stickers = inventory.stickers
    if limits.max_images <= 0 or not inventory.slots or not inventory.permits(inventory.key):
        inventory.release()
        return VisionSelection()
    ranked = rank_vision_slots(
        inventory.slots,
        target=priorities.target,
        references=priorities.references,
        explicit=priorities.explicit,
    )
    if allowed is not None:
        ranked = tuple(slot for slot in ranked if slot.location in allowed)
    if carryover is not None:
        eligible = (
            priorities.target | priorities.references | priorities.explicit | frozenset(carryover)
        )
        ranked = tuple(slot for slot in ranked if slot.location in eligible)
    if stickers:
        # Preserve the ordinary-only exclusion for similar-caption embedding work.
        ordinary = [slot.location for slot in ranked if slot.kind == "image"]
        stickers.ordinary_positions.update(ordinary[: limits.max_images])
    owners: dict[str, Location] = {}
    aliases: dict[Location, Location] = {}
    selected: dict[Location, SelectedImage] = {}
    try:
        for slot in ranked:
            if not inventory.permits(inventory.key):
                return VisionSelection()
            if slot.kind == "sticker" and stickers:
                await stickers.enriched.wait()
            try:
                item = await _prepare_slot(
                    inventory, slot, len(selected), limits.high_detail, owners, aliases
                )
            except (
                sqlite3.Error,
                OSError,
                ValueError,
                SyntaxError,
                EOFError,
                Image.DecompressionBombError,
            ):
                logger.info("Unable to read or decode a visual source")
                continue
            if item is None:
                continue
            selected[slot.location] = item
            owners[item.digest] = slot.location
            if len(selected) == limits.max_images:
                break
        if not inventory.permits(inventory.key):
            return VisionSelection()
        result = tuple(selected[s.location] for s in inventory.slots if s.location in selected)
        inventory.variants = selected
        return VisionSelection(result, aliases)
    finally:
        if inventory.variants is not selected:
            inventory.release()
        if stickers:
            stickers.reads.clear()


async def _prepare_slot(
    inventory: VisionInventory,
    slot: VisionSlot,
    rank: int,
    high_detail: int,
    owners: dict[str, Location],
    aliases: dict[Location, Location],
) -> SelectedImage | None:
    source = inventory.sources[slot.inbox_id]
    attachment = source.attachments[slot.position]
    snapshot = await asyncio.to_thread(
        inventory.store.get_visible_image, inventory.key, *slot.location
    )
    if not matches_attachment_snapshot(snapshot, source, attachment) or not inventory.permits(
        inventory.key
    ):
        return None
    stickers = inventory.stickers if attachment.is_emoji else None
    note = snapshot[2]
    tier: Literal["high", "thumbnail"] = "high" if rank < high_detail else "thumbnail"
    previous = inventory.variants.get(slot.location)
    if stickers and slot.location in stickers.reads:
        original = stickers.reads.pop(slot.location)
    else:
        if (
            stickers
            and note
            and not previous
            and not await asyncio.to_thread(stickers.media.unresolved_sticker, note)
        ):
            return None
        read = stickers.media.read if stickers else inventory.read
        if not read or not inventory.permits(inventory.key):
            return None
        original = await read(snapshot[0], attachment)
    if not original or not inventory.permits(inventory.key):
        logger.info("Skipping unreadable visual source")
        return None
    data, mime = original
    if image_mime(data) != mime:
        raise ValueError("Invalid image MIME")
    digest = (await asyncio.to_thread(sha256, data)).hexdigest()
    if inventory.digests.get(slot.location, digest) != digest:
        return None
    if stickers:
        check = stickers.media.sticker_visible if previous else stickers.media.unresolved_sticker
        if not await asyncio.to_thread(check, note, digest):
            return None
    inventory.digests[slot.location] = digest
    if digest in owners:
        # A sticker must also meet its stricter decode limits before linking to a photo.
        if (
            stickers
            and not inventory.sources[owners[digest][0]].attachments[owners[digest][1]].is_emoji
        ):
            await asyncio.to_thread(prepare_emoji_image, data, mime, upscale_frames=False)
        aliases[slot.location] = owners[digest]
        return None
    if previous and previous.tier == tier:
        return replace(previous, rank=rank)
    config = inventory.config
    variant = await asyncio.to_thread(
        prepare_vision_variant,
        data,
        mime,
        tier,
        config.image_max_side,
        threshold_mb=config.image_compression_threshold_mb,
        sticker=attachment.is_emoji,
    )
    label = inventory.labels[slot.inbox_id]
    if stickers:
        label += " · 表情包"
    gif_thumbnail = None
    if mime == "image/gif":
        label += f" · {GIF_READING_HINT}"
        if tier == "high" and max(variant.width, variant.height) > CHAT_THUMBNAIL_SIDE:
            # Sample the animation before releasing it. The JPEG grid has lost frame timing.
            gif_thumbnail = await asyncio.to_thread(
                prepare_vision_variant,
                data,
                mime,
                "thumbnail",
                CHAT_THUMBNAIL_SIDE,
                sticker=attachment.is_emoji,
            )
    return SelectedImage(
        VisionImage(variant.data, variant.mime, slot.record_id, label),
        slot.inbox_id,
        slot.position,
        snapshot[0],
        attachment,
        digest,
        tier,
        variant.width,
        variant.height,
        rank,
        is_gif=mime == "image/gif",
        gif_thumbnail=gif_thumbnail,
    )
