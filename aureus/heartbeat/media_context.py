"""Read-only media for a bounded, authorized set of Inbox messages (D520).

Adapted from MaiBot 1.4.8 (GPL-3.0), src/maisaka/builtin_tool/context.py,
visual/chat_history_refresher.py, memory/image_injector.py and context/message_adapter.py.
See THIRD_PARTY.md.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from hashlib import sha256
from typing import Literal, Protocol

from pydantic import PrivateAttr

from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.prompt_text import PromptSlot
from aureus.memory import EmojiStore
from aureus.memory.emoji_types import EmojiRecord
from aureus.organs import ModelPreference
from aureus.timeline import TimelineRecord, VisibilityScope

from .chat_assets import ApprovedAssets
from .inbox_captions import CaptionMatch, CaptionRequest
from .inbox_queries import attachment_placeholders, legacy_attachment_placeholders
from .inbox_store import ConversationKey, InboxImageNote, InboxMessage, InboxStore, SentMedia
from .media_description import (
    MediaKind,
    MediaOrigin,
    clean_description,
    display_description,
    marker_suffix,
    media_marker,
    scoped_description,
)
from .perception import (
    ForwardLayer,
    MediaReference,
    Perception,
    qq_component_text,
    same_image_source,
)

RENDERED_ATTACHMENTS = "rendered_attachment_positions"
RENDERED_SENT = "rendered_sent_positions"
INLINE_PLACEHOLDERS = "inline_image_placeholders"

type MediaPurpose = Literal["live", "history", "forward", "console"]
type MediaAvailability = Literal["ready", "pending", "unavailable"]
type MediaPage = Mapping[int, tuple[MediaPart, ...]]


type _Catalog = Mapping[str, tuple[EmojiRecord, bool]]


class CaptionIndex(Protocol):
    """Authorized exact copies and ephemeral similar-image references (D521)."""

    def caption_source_edges(self, *, allow_similar: bool = True) -> frozenset[int]:
        """Report candidate ID bounds for the selected recall mode."""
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
        allow_similar: bool = True,
    ) -> CaptionMatch | None:
        """Try digest equality before any optional vector lookup."""
        ...

    def caption_current(
        self,
        match: CaptionMatch,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        *,
        exclude_message_id: int | None = None,
        target: Perception | None = None,
        target_position: int | None = None,
        digest: str | None = None,
    ) -> bool:
        """Recheck both grants and attachment identities after an asynchronous lookup."""
        ...

    def exact_captions_for(
        self, rows: Sequence[CaptionRequest]
    ) -> dict[CaptionRequest, CaptionMatch]:
        """Batch authorized asset matches without loading an image model."""
        ...


@dataclass(frozen=True, slots=True)
class MediaWitness:
    """Private, ephemeral source checks for descriptions retained through adoption."""

    row_id: int
    position: int
    source: Perception = field(repr=False, hash=False)
    selection: SentMedia | MediaReference = field(repr=False)
    original: Perception | None = field(default=None, repr=False, hash=False)
    revision: bytes = field(default=b"", repr=False)
    labels: bytes = field(default=b"", repr=False)
    hint: CaptionMatch | None = field(default=None, repr=False, hash=False)
    target_digest: str | None = field(default=None, repr=False)
    origin: str = field(default="", compare=False)

    def matches(self, current: MediaWitness) -> bool:
        """Allow pending forward expansion without accepting source edits."""
        if self.labels and self.revision == self.labels:
            # Completing the scene preserves a decision made from unchanged labels (D492).
            current = replace(current, revision=current.labels)
        return (
            same_image_source(current.source, self.source, allow_renames=True)
            and (
                self.original is None
                or (
                    current.original is not None
                    and same_image_source(current.original, self.original, allow_renames=True)
                )
            )
            and replace(self, source=current.source, original=current.original) == current
        )


class _MediaRecord(TimelineRecord):
    """Keep evidence out of Timeline metadata, serialized prompts and logs."""

    _witnesses: frozenset[MediaWitness] = PrivateAttr(default=frozenset())
    _source: Perception | None = PrivateAttr(default=None)
    _slots: tuple[PromptSlot, ...] = PrivateAttr(default=())
    _references: tuple[tuple[PromptSlot, ...], ...] = PrivateAttr(default=())


def media_slots(record: TimelineRecord) -> tuple[PromptSlot, ...]:
    """Only a producer can bind original positions to a derived record."""
    return record._slots if isinstance(record, _MediaRecord) else ()


def reference_slots(record: TimelineRecord) -> tuple[tuple[PromptSlot, ...], ...]:
    """Read preview positions in the same order as the record's references."""
    return record._references if isinstance(record, _MediaRecord) else ()


def with_media_slots(
    record: TimelineRecord,
    slots: tuple[PromptSlot, ...],
    *,
    references: tuple[tuple[PromptSlot, ...], ...] | None = None,
) -> TimelineRecord:
    """Keep ephemeral offsets out of both Timeline and serialized metadata."""
    if slots == media_slots(record) and (
        references is None or references == reference_slots(record)
    ):
        return record
    derived = (
        record.model_copy()
        if isinstance(record, _MediaRecord)
        else _MediaRecord.model_construct(**record.__dict__)
    )
    derived._slots = slots
    if references is not None:
        derived._references = references
    return derived


def with_media_source(record: TimelineRecord, source: Perception) -> TimelineRecord:
    """Keep the original structural snapshot across asynchronous caption lookups."""
    if not source.attachments and not any(item.kind == "image" for item in source.components):
        return record
    derived = (
        record.model_copy()
        if isinstance(record, _MediaRecord)
        else _MediaRecord.model_construct(**record.__dict__)
    )
    derived._source = source
    return derived


def matches_media_source(record: TimelineRecord, current: Perception) -> bool:
    """Bound an existing view to the same original, allowing a resolved forward preview."""
    return (
        not isinstance(record, _MediaRecord)
        or record._source is None
        or same_image_source(current, record._source, allow_renames=True)
    )


def media_witnesses(record: TimelineRecord) -> frozenset[MediaWitness]:
    """Recover private media versions for a selected chat excerpt."""
    return record._witnesses if isinstance(record, _MediaRecord) else frozenset()


def media_source(record: TimelineRecord) -> Perception | None:
    """Read the original attachment structure without parsing rendered captions."""
    return record._source if isinstance(record, _MediaRecord) else None


def with_witnesses(record: TimelineRecord, witnesses: Collection[MediaWitness]) -> TimelineRecord:
    """Attach a selected revision set to a view without modifying its source."""
    if not witnesses and not isinstance(record, _MediaRecord):
        return record
    derived = (
        record.model_copy()
        if isinstance(record, _MediaRecord)
        else _MediaRecord.model_construct(**record.__dict__)
    )
    derived._witnesses = frozenset(witnesses)
    return derived


@dataclass(frozen=True, slots=True)
class MediaPart:
    """A position in either the sent segment list or the received attachment list."""

    row_id: int
    position: int
    sent: bool
    kind: MediaKind
    origin: MediaOrigin
    text: str | None
    availability: MediaAvailability
    # Private identity for comparing refreshed projections, never an external capability.
    witness: MediaWitness = field(repr=False)
    similar: bool = False


@dataclass(frozen=True, slots=True)
class MediaSpan:
    """The actual description without marker punctuation, before a page is clipped."""

    start: int
    end: int
    witness: MediaWitness


@dataclass(frozen=True, slots=True)
class MediaSlotSpan:
    """Complete generated marker, including pending and outgoing positions."""

    start: int
    end: int
    position: int
    kind: MediaKind
    description: str = field(default="", repr=False)


@dataclass(frozen=True, slots=True)
class RenderedMedia:
    """A derived view. Only actual descriptions consume an attachment position."""

    text: str
    rendered_attachments: tuple[int, ...] = ()
    rendered_sent_positions: tuple[int, ...] = ()
    inline_placeholders: tuple[int, ...] = ()
    spans: tuple[MediaSpan, ...] = field(default=(), repr=False)
    slots: tuple[MediaSlotSpan, ...] = field(default=(), repr=False)

    def dialogue_slots(self, row: InboxMessage, record_id: int) -> tuple[PromptSlot, ...]:
        """Only direct incoming pictures can be submitted by chat (D530)."""
        if row.direction != "incoming":
            return ()
        return tuple(
            PromptSlot(
                slot.start,
                slot.end,
                (row.id, slot.position),
                record_id,
                slot.kind,
                slot.position in self.rendered_attachments,
                description=slot.description,
            )
            for slot in self.slots
            if slot.kind in ("image", "sticker")
            and not row.perception.attachments[slot.position].forward_sender
        )

    def visible(self, start: int, end: int) -> set[MediaWitness]:
        """Omit witnesses for descriptions outside the displayed slice."""
        return {span.witness for span in self.spans if span.start < end and start < span.end}


def _described(part: MediaPart, text: str, origin: MediaOrigin, revision: object) -> MediaPart:
    if not text:
        return part
    stamp = sha256(repr(revision).encode("utf-8")).digest()
    return replace(
        part,
        text=text,
        origin=origin,
        availability="ready",
        witness=replace(part.witness, revision=stamp, origin="similar" if part.similar else origin),
    )


def _note(part: MediaPart, source: InboxMessage, position: int) -> MediaPart:
    item = source.perception.attachments[position]
    note = source.attachment_notes[position]
    return _described(part, *scoped_description(item, note), note)


def _sticker(part: MediaPart, catalog: _Catalog, digest: str, *, exact: bool) -> MediaPart:
    current = catalog.get(digest)
    if current is None:
        return replace(part, availability="unavailable")
    entry, labels_only = current
    if not exact and not entry.is_registered:
        return replace(part, availability="unavailable")
    tags = entry.grouped_tags
    text = "，".join((*tags.emotion, *tags.content)) if labels_only else entry.description
    labels = digest, exact, entry.is_registered, entry.review, tags
    revision = labels if labels_only else (*labels, entry.description)
    witness = replace(part.witness, labels=sha256(repr(labels).encode("utf-8")).digest())
    return _described(
        replace(part, similar=not exact, witness=witness),
        clean_description(text),
        "labels" if labels_only else "catalog",
        revision,
    )


class MediaContext:
    """Resolve a single page off the heartbeat loop, with no inference or downloads."""

    def __init__(
        self,
        store: InboxStore,
        emoji_store: EmojiStore | None,
        allows: Callable[[ConversationKey], bool],
        *,
        files: InboxMediaFiles | None = None,
        assets: ApprovedAssets | None = None,
        caption_index: CaptionIndex | None = None,
    ) -> None:
        self.store = store
        self.emoji_store = emoji_store
        self.allows = allows
        self.files = files
        self.assets = assets
        self.caption_index = caption_index

    def describe_attachment(
        self,
        row_id: int,
        source: Perception,
        position: int,
        note: InboxImageNote | None,
        *,
        catalog: _Catalog | None = None,
    ) -> MediaPart:
        """Describe one already authorized snapshot, also used by the archived Inbox viewer."""
        item = source.attachments[position]
        part = MediaPart(
            row_id,
            position,
            False,
            "sticker" if item.is_emoji else item.kind,
            "none",
            None,
            "pending",
            MediaWitness(row_id, position, source, item),
        )
        if note and note.source == "emoji_catalog":
            if catalog is None:
                catalog = (
                    self.emoji_store.visible_meanings({note.value}) if self.emoji_store else {}
                )
            return _sticker(part, catalog, note.value, exact=note.exact_emoji)
        return _described(part, *scoped_description(item, note), note)

    def resolve(
        self,
        rows: Sequence[InboxMessage],
        *,
        purpose: MediaPurpose,
        direct_vision: Collection[tuple[int, int]] = (),
        positions: Collection[tuple[int, int]] | None = None,
    ) -> MediaPage:
        """Use only current originals, never the text of a previous projection."""
        requested = [
            row
            for row in rows
            if row.direction in ("incoming", "outgoing")
            and (
                row.perception.attachments
                or (
                    row.direction == "outgoing"
                    and any(component.kind == "image" for component in row.perception.components)
                )
            )
            and self.allows(row.conversation)
        ]
        if not requested:
            return {}
        sent = self.store.sent_media_for(requested)
        current = self.store.media_rows_for(requested, sent)
        originals = self.store.sent_originals_for(sent)
        digests = {
            selection.digest
            for selections in sent.values()
            for selection in selections
            if selection.kind == "sticker"
        }
        incoming = {}
        for row in requested:
            source = current.get(row.id)
            if not source or source.direction != "incoming":
                continue
            for position, item in enumerate(source.perception.attachments):
                slot = row.id, position
                forwarded = bool(item.forward_sender and source.perception.has_shared_content)
                if forwarded != (purpose == "forward") or (
                    positions is not None and slot not in positions
                ):
                    continue
                note = source.attachment_notes[position]
                if not item.is_emoji and slot in direct_vision:
                    note = None
                incoming[slot] = note
                if note and note.source == "emoji_catalog":
                    digests.add(note.value)
        catalog = self.emoji_store.visible_meanings(digests) if self.emoji_store else {}
        sticker = cache(self._sticker_available)
        original = cache(self._original)
        assets, exact = self._asset_captions(sent, current)
        result: dict[int, tuple[MediaPart, ...]] = {}
        for expected in requested:
            row = current.get(expected.id)
            if row is None:
                continue
            parts: list[MediaPart] = []
            if row.direction == "outgoing":
                for selection in sent.get(row.id, ()):
                    parts.append(
                        self._sent(
                            row,
                            selection,
                            current,
                            originals,
                            catalog,
                            original,
                            sticker,
                            assets,
                            exact,
                        )
                    )
            else:
                for position in range(len(row.perception.attachments)):
                    slot = row.id, position
                    if slot in incoming:
                        part = self.describe_attachment(
                            row.id, row.perception, position, incoming[slot], catalog=catalog
                        )
                        parts.append(part)
            if parts and self.allows(row.conversation):
                result[row.id] = tuple(parts)
        return result

    def invalid(self, witnesses: Collection[MediaWitness]) -> set[MediaWitness]:
        """Recheck visible originals, files and current catalog versions for a bounded turn."""
        if not witnesses:
            return set()
        rows = self.store.get_messages_by_ids({w.row_id for w in witnesses})
        agreed: set[MediaWitness] = set()
        for witness in witnesses:
            if witness.hint is None or not self.caption_index:
                continue
            row = rows.get(witness.row_id)
            if (
                row
                and self.allows(row.conversation)
                and self.allows(ConversationKey.from_perception(witness.hint.witness.source))
                and self.caption_index.caption_current(
                    witness.hint,
                    row.conversation,
                    row.perception.visibility,
                    exclude_message_id=row.id,
                    target=witness.source,
                    target_position=witness.position,
                    digest=witness.target_digest,
                )
            ):
                agreed.add(witness)
        for forward in (False, True):
            selected = {
                (w.row_id, w.position)
                for w in witnesses
                if w.hint is None
                and (
                    isinstance(w.selection, MediaReference)
                    and bool(w.selection.forward_sender)
                    and w.source.has_shared_content
                )
                == forward
            }
            source_ids = {identifier for identifier, _ in selected}
            page = self.resolve(
                [rows[i] for i in source_ids if i in rows],
                purpose="forward" if forward else "live",
                positions=selected,
            )
            current = {
                (part.row_id, part.position): part.witness
                for parts in page.values()
                for part in parts
                if part.text
            }
            for previous in witnesses:
                latest = current.get((previous.row_id, previous.position))
                if latest and previous.matches(latest):
                    agreed.add(previous)
        return set(witnesses) - agreed

    def _asset_captions(
        self,
        sent: Mapping[int, tuple[SentMedia, ...]],
        current: Mapping[int, InboxMessage],
    ) -> tuple[
        Mapping[tuple[ConversationKey, str], str | None], Mapping[CaptionRequest, CaptionMatch]
    ]:
        """Resolve only approved files that still match the confirmed send digest."""
        assets: dict[tuple[ConversationKey, str], str | None] = {}
        captions: set[CaptionRequest] = set()
        for identifier, selections in sent.items():
            if identifier not in current or self.assets is None:
                continue
            source = current[identifier]
            for selection in selections:
                name = selection.asset_name
                if selection.kind != "asset" or not name:
                    continue
                key = source.conversation, name
                if key not in assets:
                    asset = self.assets.read(*key)
                    assets[key] = sha256(asset[1]).hexdigest() if asset else None
                if assets[key] == selection.digest:
                    captions.add(
                        (source.conversation, source.perception.visibility, selection.digest)
                    )
        exact = (
            self.caption_index.exact_captions_for(tuple(captions))
            if self.caption_index and captions
            else {}
        )
        return assets, exact

    def _sticker_available(self, digest: str) -> bool:
        return self.emoji_store is not None and self.emoji_store.read_media(digest) is not None

    def _original(self, digest: str, mime: str, size: int) -> bool:
        return self.files is not None and self.files.read(digest, mime, size) is not None

    def _sent(
        self,
        row: InboxMessage,
        selection: SentMedia,
        current: Mapping[int, InboxMessage],
        originals: Mapping[SentMedia, tuple[str, int]],
        catalog: _Catalog,
        original: Callable[[str, str, int], bool],
        sticker: Callable[[str], bool],
        assets: Mapping[tuple[ConversationKey, str], str | None],
        exact: Mapping[CaptionRequest, CaptionMatch],
    ) -> MediaPart:
        part = MediaPart(
            row.id,
            selection.component_position,
            True,
            "sticker" if selection.kind == "sticker" else "image",
            "none",
            None,
            "unavailable",
            MediaWitness(row.id, selection.component_position, row.perception, selection),
        )
        if selection.kind == "asset":
            assert selection.asset_name is not None
            if assets.get((row.conversation, selection.asset_name)) != selection.digest:
                return part
            part = replace(part, availability="pending")
            match = exact.get((row.conversation, row.perception.visibility, selection.digest))
            if (
                match is None
                or match.kind != "exact"
                or not self.allows(ConversationKey.from_perception(match.witness.source))
            ):
                return part
            return _described(part, clean_description(match.text), "exact", (match, match.witness))
        if selection.source_inbox_id is not None:
            source = current.get(selection.source_inbox_id)
            position = selection.source_position
            assert position is not None
            if source is None or position >= len(source.perception.attachments):
                return part
            item = source.perception.attachments[position]
            if item.file_id != selection.source_file_id or item.forward_sender:
                return part
            part = replace(part, witness=replace(part.witness, original=source.perception))
            if selection.kind == "resend":
                metadata = originals.get(selection)
                if not metadata or not original(selection.digest, *metadata):
                    return part
                return _note(replace(part, availability="pending"), source, position)
        if selection.digest not in catalog or not sticker(selection.digest):
            return part
        return _sticker(
            replace(part, availability="pending"), catalog, selection.digest, exact=True
        )


def _marker(part: MediaPart) -> str:
    return media_marker(
        part.kind, part.position, part.text or "", part.origin, sent=part.sent, similar=part.similar
    )


def _segments(
    segments: Sequence[tuple[str, MediaPart | None]], separator: str = "", *, strip: bool = False
) -> tuple[str, tuple[MediaSpan, ...], tuple[MediaSlotSpan, ...]]:
    """Track structural segments, including repeated descriptions and human lookalikes."""
    text = separator.join(value for value, _ in segments)
    offset = len(text.lstrip()) - len(text) if strip else 0
    spans = []
    slots = []
    for value, part in segments:
        if part:
            slots.append(
                MediaSlotSpan(
                    offset,
                    offset + len(value),
                    part.position,
                    part.kind,
                    display_description(part.text, part.origin, similar=part.similar),
                )
            )
        if part and part.text:
            suffix = marker_suffix(part.kind, part.origin, sent=part.sent)
            end = offset + len(value) - len(suffix)
            spans.append(MediaSpan(end - len(part.text), end, part.witness))
        offset += len(value) + len(separator)
    result = text.strip() if strip else text
    return result, tuple(spans), tuple(s for s in slots if 0 <= s.start < s.end <= len(result))


def render_media(
    row: InboxMessage,
    parts: Sequence[MediaPart],
    *,
    purpose: MediaPurpose,
    annotate: Callable[[int, str], str] | None = None,
) -> RenderedMedia:
    """Rebuild only structural positions, never search a human text run for markers."""
    source = row.perception
    if not parts:
        return RenderedMedia(source.content)
    sent = row.direction == "outgoing"
    slots = {part.position: part for part in parts if part.row_id == row.id and part.sent == sent}
    if not slots:
        return RenderedMedia(source.content)
    placeholders = attachment_placeholders(source)
    shown = tuple(position for position, part in slots.items() if part.text)
    rendered = {}
    for position, part in slots.items():
        marker = _marker(part) if sent or part.text else placeholders[position]
        if not sent:
            item = source.attachments[position]
            if item.forward_sender:
                marker = f"[转发引文 · {item.forward_sender} · 附件 {position + 1}] {marker}"
            if purpose == "history" and not part.text:
                marker += "（没有已取得的说明）"
        rendered[position] = annotate(position, marker) if annotate else marker
    inline: list[int] = []
    segments: list[tuple[str, MediaPart | None]] = []
    if source.components and source.channel == "qq":
        for component in source.components:
            position = component.position if sent else component.attachment_index
            if (
                position is not None
                and position in rendered
                and component.kind in ("image", "record", "video", "file")
            ):
                segments.append((rendered[position], slots[position]))
                if not sent and position not in shown:
                    inline.append(position)
            else:
                segments.append((qq_component_text(component), None))
        text, spans, markers = _segments(segments, strip=True)
        text = text or source.content
    else:
        bare = source.content in (
            " ".join(placeholders),
            " ".join(legacy_attachment_placeholders(source)),
        )
        if bare:
            segments = [
                (rendered.get(position, marker), slots.get(position))
                for position, marker in enumerate(placeholders)
            ]
        else:
            segments.append((source.content, None))
            segments.extend(
                (marker, slots[position])
                for position, marker in rendered.items()
                if slots[position].text or purpose == "history"
            )
        text, spans, markers = _segments(segments, " " if bare else "\n")
    return RenderedMedia(
        text, () if sent else shown, shown if sent else (), tuple(inline), spans, markers
    )


def project_media_record(
    record: TimelineRecord, row: InboxMessage, parts: Sequence[MediaPart]
) -> TimelineRecord:
    """Refresh only this row's derived slots, preserving independent reference evidence."""
    prior = media_witnesses(record)
    if (
        not parts
        and not prior
        and not record.metadata.get(RENDERED_ATTACHMENTS)
        and not media_slots(record)
    ):
        return record
    if (
        not row.perception.components
        and not prior
        and record.content
        in (
            " ".join(attachment_placeholders(row.perception)),
            " ".join(legacy_attachment_placeholders(row.perception)),
        )
    ):
        row = replace(row, perception=replace(row.perception, content=record.content))
    view = render_media(row, parts, purpose="live")
    if record.metadata.get("source_kind") == "inbox" and any(
        component.kind == "forward" for component in row.perception.components
    ):
        view = replace(view, text=f"{view.text}〔收件箱编号 {row.id}〕")
    metadata = dict(record.metadata)
    for name, positions in (
        (RENDERED_ATTACHMENTS, view.rendered_attachments),
        (RENDERED_SENT, view.rendered_sent_positions),
        (INLINE_PLACEHOLDERS, view.inline_placeholders),
    ):
        if positions:
            metadata[name] = list(positions)
        else:
            metadata.pop(name, None)
    witnesses = {w for w in prior if w.row_id != row.id}
    witnesses.update(view.visible(0, len(view.text)))
    record = with_media_slots(record, view.dialogue_slots(row, record.id))
    if view.text == record.content and metadata == record.metadata and witnesses == prior:
        return record
    derived = record.model_copy(update={"content": view.text, "metadata": metadata})
    return with_witnesses(derived, witnesses)


def render_forward_media(
    layer: ForwardLayer,
    parts: Sequence[MediaPart],
    *,
    annotate: Callable[[int, str], str] | None = None,
) -> RenderedMedia:
    """Only newly decoded, layer-local image spans are eligible for expansion."""
    by_position = {
        part.position: part for part in parts if not part.sent and (part.text or annotate)
    }
    cursor = 0
    segments: list[tuple[str, MediaPart | None]] = []
    for slot in layer.media_slots or ():
        part = by_position.get(slot.attachment_index)
        if (
            part
            and cursor <= slot.start < slot.end <= len(layer.text)
            and layer.text[slot.start : slot.end] == f"[图片·附件 {slot.attachment_index + 1}]"
        ):
            segments.append((layer.text[cursor : slot.start], None))
            marker = _marker(part) if part.text else layer.text[slot.start : slot.end]
            segments.append((annotate(part.position, marker) if annotate else marker, part))
            cursor = slot.end
    segments.append((layer.text[cursor:], None))
    text, spans, markers = _segments(segments)
    return RenderedMedia(
        text, tuple(span.witness.position for span in spans), spans=spans, slots=markers
    )
