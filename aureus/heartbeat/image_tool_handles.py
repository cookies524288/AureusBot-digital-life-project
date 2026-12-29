"""Ephemeral image handles minted only from owner-projected messages and targets."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from uuid import uuid4

from aureus.memory import MemoryHit
from aureus.memory.image_search import ImageHit
from aureus.memory.image_targets import ImageTarget, image_targets_for_hit
from aureus.organs import OrganRequest
from aureus.timeline import ActorType, TimelineRecord

from .image_positions import ImagePosition, image_positions, source_positions
from .inbox_queries import InboxMessage
from .media_context import media_source
from .perception import Perception
from .tool_result_store import HistoryToolText, MemoryToolText


@dataclass(frozen=True, slots=True)
class MessageBinding:
    """A Planner number is meaningful only alongside this exact original and position."""

    identifier: int
    source: Perception
    position: ImagePosition


def _record(record: TimelineRecord) -> tuple[MessageBinding, ...]:
    source = media_source(record)
    identifier = record.metadata.get("inbox_message_id")
    if (
        not source
        or source.channel != "qq"
        or type(identifier) is not int
        or identifier <= 0
        or identifier != record.id
        or record.metadata.get("source_kind") != "inbox"
    ):
        return ()
    return tuple(
        MessageBinding(identifier, source, slot)
        for slot in source_positions(source, sent=record.actor_type == ActorType.ME)
        if not slot.forward_revision
    )


def image_label(record: TimelineRecord) -> str:
    """Locate image components without exposing a platform file identifier."""
    paths = "、".join(item.position.handle for item in _record(record))
    return f"[图片记忆 m{record.id} · {paths}] " if paths else ""


@dataclass(slots=True)
class ImageHandles:
    """Bound to one explicit query allowance. A child gets its own scope."""

    messages: dict[tuple[str, str], MessageBinding] = field(default_factory=dict, repr=False)
    targets: dict[str, tuple[ImageTarget, ImageHit | MemoryHit]] = field(
        default_factory=dict, repr=False
    )
    displayed: set[str] = field(default_factory=set, repr=False)
    ambiguous: set[tuple[str, str]] = field(default_factory=set, repr=False)
    pending: dict[str, tuple[str, MessageBinding]] = field(default_factory=dict, repr=False)

    def bind(self, name: str, item: MessageBinding) -> None:
        """One issued ID maps only to a structurally unique path on this original."""
        for value in (item.position.handle, item.position.component_path):
            key = name, value
            prior = self.messages.get(key)
            if prior and prior.position != item.position:
                self.ambiguous.add(key)
                del self.messages[key]
            if key not in self.ambiguous:
                self.messages[key] = item

    def marker(self, row: InboxMessage, *, forward: bool = False) -> Callable[[int, str], str]:
        """Stage an opaque per-position label inside the normal history paging budget."""
        known = {s.position: s for s in image_positions(row) if bool(s.forward_revision) == forward}

        def annotate(position: int, marker: str) -> str:
            slot = known.get(position)
            if slot is None:
                return marker
            # Fixed width keeps the next offset stable when a forward is paged.
            key = f"h{10**14 + uuid4().int % (9 * 10**14)}"
            body = f"[图片记忆 {key} · {slot.handle}] {marker}"
            expected = (
                body.replace("─", "—") if forward else json.dumps(body, ensure_ascii=False)[1:-1]
            )
            self.pending[key] = expected, MessageBinding(row.id, row.perception, slot)
            return body

        return annotate

    def issued(self, records: Iterable[TimelineRecord], request: OrganRequest) -> None:
        """Only a successfully dispatched body can grant a reverse query."""
        for row in records:
            if not (label := image_label(row)) or label not in request.prompt:
                continue
            for item in _record(row):
                self.bind(f"m{row.id}", item)
        for exchange in request.tool_history:
            for result in exchange.results:
                if isinstance(result.content, HistoryToolText):
                    for key, (expected, item) in self.pending.items():
                        if (
                            expected in result.content
                            or json.dumps(expected, ensure_ascii=False)[1:-1] in result.content
                        ):
                            self.bind(key, item)
                if not isinstance(result.content, MemoryToolText):
                    continue
                shown = {span.key for span in result.content.spans}
                for key, (_, hit) in self.targets.items():
                    if key not in result.content:
                        continue
                    source = (
                        hit.recall_key
                        if isinstance(hit, MemoryHit)
                        else hit.encounters[0].recall_key
                    )
                    if source in shown:
                        self.displayed.add(key)

    def new_target(self, target: ImageTarget, hit: ImageHit | MemoryHit) -> str:
        """An expired handle cannot accidentally resolve in a new exchange."""
        key = "t" + uuid4().hex[:12]
        self.targets[key] = target, hit
        return key

    def suffix(self, hit: MemoryHit) -> str:
        """Make a verified explicit fact or episode a starting point for image lookup."""
        return "".join(
            f" [{target.kind} memory_id={self.new_target(target, hit)}]"
            for target in image_targets_for_hit(hit)
        )
