"""Bind persistent QQ components and flattened attachments (D524).

Adapted from A_Memorix 2.0.0, core/image/component_paths.py,
iter_message_image_components (AGPL-3.0). See THIRD_PARTY.md.
"""

import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from typing import Literal

from aureus.common.qq_media import image_file_id

from .inbox_queries import InboxMessage
from .perception import (
    FORWARD_PENDING,
    FORWARD_UNSUPPORTED,
    MAX_FORWARD_DEPTH,
    ForwardLayer,
    MessageComponent,
    Perception,
    qq_message_text,
    select_forward_layer,
)


@dataclass(frozen=True, slots=True)
class ImagePosition:
    """Only the Inbox position is a V2 attachment or A1 segment index."""

    position: int
    kind: Literal["attachment", "segment"]
    component_path: str
    forward_revision: str = ""

    @property
    def handle(self) -> str:
        """Disambiguate sent segments, nested forwards and incoming attachments."""
        kind = "forward" if self.forward_revision else self.kind
        return f"{kind}.{self.component_path}"


def _revision(value: object) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def binding_revision(source: Perception) -> str:
    """Bind more than the V2 authored projection without pinning a mutable preview."""
    components = tuple(
        MessageComponent("forward", part.position, forward_id=part.forward_id)
        if part.kind == "forward"
        else part
        for part in source.components
    )
    # A valid forward expansion changes both projected text and appended attachments.
    # Already resolved slots have their own node revision below.
    projected = source.content == qq_message_text(source.components)
    stable = replace(
        source,
        components=components,
        content=qq_message_text(components) if projected else source.content,
        attachments=tuple(item for item in source.attachments if not item.forward_sender),
        sender_nickname=None,
        sender_group_card=None,
    )
    return _revision(asdict(stable))


def _walk(
    layer: ForwardLayer, path: str, parents: tuple[str | None, ...] = (), binding: str = ""
) -> Iterator[ImagePosition]:
    if (
        len(parents) > MAX_FORWARD_DEPTH
        or layer.text in (*FORWARD_PENDING, FORWARD_UNSUPPORTED)
        or (layer.forward_id and layer.forward_id in parents)
    ):
        return
    lineage = (*parents, layer.forward_id)
    revision = _revision((binding, layer.forward_id, layer.text))
    for index, slot in enumerate(layer.media_slots or ()):
        if (
            0 <= slot.start < slot.end <= len(layer.text)
            and layer.text[slot.start : slot.end] == f"[图片·附件 {slot.attachment_index + 1}]"
        ):
            yield ImagePosition(
                slot.attachment_index,
                "attachment",
                f"{path}.{index}",
                _revision((revision, slot.start, slot.end)),
            )
    for index, child in enumerate(layer.children):
        yield from _walk(child, f"{path}.{index}", lineage, revision)


def image_positions(row: InboxMessage) -> tuple[ImagePosition, ...]:
    """Keep positions distinct even when cache keys or file contents repeat."""
    return source_positions(row.perception, sent=row.direction == "outgoing")


def source_positions(source: Perception, *, sent: bool) -> tuple[ImagePosition, ...]:
    """Use the same structural coordinates in projected records and the owning store."""
    if sent:
        return tuple(
            ImagePosition(part.position, "segment", str(part.position))
            for part in source.components
            if part.kind == "image"
        )
    forward: dict[int, ImagePosition] = {}
    claimed: set[int] = set()
    ambiguous: set[int] = set()
    for part in source.components:
        if part.kind != "forward":
            continue
        indices = Counter(part.attachment_indices or ())
        ambiguous.update(claimed.intersection(indices))
        ambiguous.update(index for index, count in indices.items() if count != 1)
        claimed.update(indices)
        layer = select_forward_layer(part, ())
        if isinstance(layer, ForwardLayer):
            for slot in _walk(layer, str(part.position)):
                if slot.position in forward or slot.position not in indices:
                    ambiguous.add(slot.position)
                forward[slot.position] = slot
    result = []
    for index, item in enumerate(source.attachments):
        if item.kind != "image" or not image_file_id(item.file_id) or index in ambiguous:
            continue
        if item.forward_sender or index in claimed:
            if item.forward_sender and index in forward:
                result.append(forward[index])
        else:
            result.append(ImagePosition(index, "attachment", str(index)))
    return tuple(result)


def pending_forward(source: Perception) -> bool:
    """Only unresolved tickets may append new forwarded positions after intake."""

    def pending(layer: ForwardLayer) -> bool:
        return bool(layer.forward_id and layer.text in FORWARD_PENDING) or any(
            pending(child) for child in layer.children
        )

    return any(
        pending(layer)
        for card in source.components
        if card.kind == "forward"
        and isinstance(layer := select_forward_layer(card, ()), ForwardLayer)
    )
