"""Bind retained originals to complete dialogue runs before fitting and dispatch.

Request-local partition adapted from MaiBot 1.4.8 (GPL-3.0),
src/chat/replyer/reply_prompt.py, _prepare_reply_visual_history.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, replace
from string import Template

from aureus.organs.interface import OrganRequest, VisionLayout

from .dialogue_format import render_dialogue_media
from .vision_image import CHAT_THUMBNAIL_SIDE, prepare_vision_variant
from .vision_selection import Location, SelectedImage, VisionSelection


@dataclass(frozen=True, slots=True, repr=False)
class _InlineLayout(VisionLayout):
    selected: tuple[SelectedImage, ...]
    aliases: tuple[tuple[Location, Location], ...]
    suppressed: frozenset[Location]
    thumbnails: tuple[SelectedImage, ...]


def submitted_selection(request: OrganRequest) -> tuple[SelectedImage, ...]:
    """Keep the verified source witnesses in the order actually sent."""
    layout = request.vision_layout
    return layout.selected if isinstance(layout, _InlineLayout) else ()


def submitted_locations(request: OrganRequest) -> tuple[Location, ...]:
    """Only complete retained anchors participate in the next handoff."""
    return tuple(item.location for item in submitted_selection(request))


def submitted_aliases(request: OrganRequest) -> tuple[tuple[Location, Location], ...]:
    """Only links still rendered after fitting require a separate source check."""
    layout = request.vision_layout
    return layout.aliases if isinstance(layout, _InlineLayout) else ()


def suppressed_locations(request: OrganRequest) -> frozenset[Location]:
    """Ignore captions replaced in every occurrence of this request."""
    layout = request.vision_layout
    return layout.suppressed if isinstance(layout, _InlineLayout) else frozenset()


def without_vision(request: OrganRequest) -> OrganRequest:
    """Restore the unmodified text projection for a text-only route."""
    return replace(request, vision_images=(), vision_layout=None)


def _paint(
    request: OrganRequest,
    selected: tuple[SelectedImage, ...],
    aliases: tuple[tuple[Location, Location], ...],
    thumbnails: tuple[SelectedImage, ...],
    overrides: Mapping[str, Template] | None,
) -> OrganRequest:
    messages = (*request.preceding_messages, ("user", request.prompt))
    owners = {item.location: item for item in selected}
    if len(owners) != len(selected):
        raise ValueError("Duplicate visual position")
    dialogue = render_dialogue_media(
        messages,
        overrides or {},
        owners.keys(),
        dict(aliases),
        gifs={item.location for item in selected if item.is_gif},
    )
    retained: list[SelectedImage] = []
    for anchor in dialogue.placements:
        item = owners[anchor.location]
        if item.image.record_id != anchor.record_id or item.attachment.is_emoji != (
            anchor.kind == "sticker"
        ):
            raise ValueError("Visual anchor and source differ")
        image = replace(
            item.image,
            source_label=anchor.label,
            location=item.location,
            tier=item.tier,
            width=item.width,
            height=item.height,
        )
        retained.append(replace(item, image=image))
    live = {item.location for item in retained}
    images = tuple(item.image for item in retained)
    layout = _InlineLayout(
        dialogue.texts,
        tuple((anchor.message_index, anchor.offset) for anchor in dialogue.placements),
        images,
        messages,
        overrides,
        tuple(retained),
        dialogue.aliases,
        dialogue.suppressed,
        tuple(item for item in thumbnails if item.location in live),
    )
    return replace(request, vision_images=images, vision_layout=layout)


def refresh_vision(
    request: OrganRequest, overrides: Mapping[str, Template] | None = None
) -> OrganRequest:
    """Reproject after trimming without readmitting a previously omitted position."""
    layout = request.vision_layout
    if not isinstance(layout, _InlineLayout):
        return request
    snapshot = layout.overrides if overrides is None else overrides
    messages = (*request.preceding_messages, ("user", request.prompt))
    if (
        snapshot is layout.overrides
        and len(messages) == len(layout.originals)
        and all(
            role == old_role and text is old_text
            for (role, text), (old_role, old_text) in zip(messages, layout.originals, strict=True)
        )
    ):
        return request
    return _paint(request, layout.selected, layout.aliases, layout.thumbnails, snapshot)


def _thumbnail(item: SelectedImage) -> SelectedImage:
    variant = item.gif_thumbnail or prepare_vision_variant(
        item.image.data, item.image.mime, "thumbnail", CHAT_THUMBNAIL_SIDE
    )
    return replace(
        item,
        image=replace(item.image, data=variant.data, mime=variant.mime),
        width=variant.width,
        height=variant.height,
        tier="thumbnail",
    )


async def bind_vision(
    request: OrganRequest,
    selection: VisionSelection,
    overrides: Mapping[str, Template] | None = None,
) -> OrganRequest:
    """Prepare budget alternatives off the event loop only for retained large images."""
    fitted = _paint(request, selection.selected, tuple(selection.aliases.items()), (), overrides)
    layout = fitted.vision_layout
    assert isinstance(layout, _InlineLayout)
    thumbnails = []
    for item in layout.selected:
        if item.tier == "high" and max(item.width, item.height) > CHAT_THUMBNAIL_SIDE:
            thumbnails.append(await asyncio.to_thread(_thumbnail, item))
    return replace(fitted, vision_layout=replace(layout, thumbnails=tuple(thumbnails)))


def reduce_vision(request: OrganRequest) -> OrganRequest:
    """Demote the weakest remaining high detail, then remove the weakest owner."""
    layout = request.vision_layout
    if not isinstance(layout, _InlineLayout) or not layout.selected:
        return request
    alternatives = {item.location: item for item in layout.thumbnails}
    worst = max(layout.thumbnails or layout.selected, key=lambda item: item.rank)
    kept = tuple(
        alternatives[item.location] if item.location == worst.location else item
        for item in layout.selected
        if item.location != worst.location or item.location in alternatives
    )
    alternatives.pop(worst.location, None)
    return _paint(request, kept, layout.aliases, tuple(alternatives.values()), layout.overrides)
