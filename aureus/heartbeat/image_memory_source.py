"""Read authorized QQ image witnesses without creating new media rights (D524).

Adapted from MaiBot 1.4.8, services/memory_flow_service.py,
ImageMemoryWritebackService._handle_message (GPL-3.0). See THIRD_PARTY.md.
"""

import json
import re
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection
from typing import Literal
from uuid import uuid4

from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.memory.emoji import EmojiStore
from aureus.memory.emoji_recognition_store import visible_catalogue_version
from aureus.memory.image_acquisition import verified_digests
from aureus.memory.image_imports import imported_bytes, imported_current
from aureus.memory.image_occurrences import ImageLocation, ImageWitness
from aureus.memory.image_work import caption_generation
from aureus.memory.summary_protocol import source_revision

from .chat_assets import ApprovedAssets
from .image_positions import ImagePosition, binding_revision, image_positions
from .inbox_captions import caption_scope
from .inbox_notes import OBSERVED_CAPTIONS
from .inbox_queries import ConversationKey, InboxMessage, matches_attachment_snapshot
from .inbox_sent_media import SentMedia, read_sent_media
from .inbox_store import InboxStore
from .memory_summary_source import platform_material
from .perception import TrustLevel, VisibilityScope, same_image_source

type Purpose = Literal["learning", "recall", "management", "original", "delivery"]
type Permission = Callable[[ConversationKey], bool]


@dataclass(frozen=True, slots=True)
class _Link:
    file_id: str
    digest: str
    mime: str
    size: int
    available: bool


@dataclass(frozen=True, slots=True)
class _Bound:
    witness: ImageWitness
    key: ConversationKey
    link: _Link | None
    selection: SentMedia | None


def _links(conn: Connection, owners: Collection[int]) -> dict[tuple[int, int], _Link]:
    return {
        (row[0], row[1]): _Link(*row[2:])
        for row in conn.execute(
            """SELECT l.message_id,l.position,l.file_id,l.digest,a.mime,a.size,a.available
               FROM json_each(?) ids CROSS JOIN inbox_media_links l ON l.message_id=ids.value
               JOIN inbox_media_assets a ON a.digest=l.digest""",
            (json.dumps(list(owners)),),
        )
    }


def _eligible(row: InboxMessage) -> bool:
    source, key = row.perception, row.conversation
    route = source.route
    if (
        not route
        or source.channel != "qq"
        or not route.message_id.strip()
        or not route.account_id.strip()
        or not route.recipient_id.strip()
        or ConversationKey.from_perception(source) != key
        or not (
            (
                key.kind == "group"
                and source.visibility == VisibilityScope.GROUP
                and not key.temporary_group_id
            )
            or (
                key.kind == "private"
                and source.visibility in (VisibilityScope.PRIVATE, VisibilityScope.USER_ONLY)
            )
        )
    ):
        return False
    if row.direction == "outgoing":
        return source.sender_id == key.account_id
    return (
        row.direction == "incoming"
        and bool(source.sender_id.strip())
        and source.sender_id != key.account_id
        and (key.kind == "group" or source.sender_id == key.recipient_id)
        and source.trust in (TrustLevel.VERIFIED_CONTACT, TrustLevel.VERIFIED_USER)
    )


def caption_visible(
    witness: ImageWitness, key: ConversationKey, visibility: VisibilityScope
) -> bool:
    """Check D428 separately from eligible, independently supported V2 knowledge."""
    return witness.location.family == "inbox" and caption_scope(
        key,
        visibility,
        ConversationKey.from_scope_key(witness.location.owner_key),
        VisibilityScope(witness.visibility),
    )


class ImageMemorySource:
    """One bounded snapshot for acquisition, replay and current-source checks.

    Recall ignores producer switches and their generations (D444). Access to
    the Inbox itself still requires the current route grant. This check never
    gates an independently acquired text fact. Only original and delivery
    perform local file I/O, outside caller-owned write transactions.
    """

    def __init__(
        self,
        store: InboxStore,
        allows: Permission,
        learns: Permission,
        *,
        grant_revision: Callable[[Connection, ConversationKey], str] = lambda *_: "",
        route_in_transaction: Callable[[Connection, ConversationKey], bool] | None = None,
        producer_revisions: dict[str, int] | None = None,
        delivers: Permission = lambda _: False,
        files: InboxMediaFiles | None = None,
        assets: ApprovedAssets | None = None,
        emoji_store: EmojiStore | None = None,
        import_root: Path | None = None,
    ) -> None:
        self.store = store
        self.allows = allows
        self.learns = learns
        self._grant = grant_revision
        self._route_in_transaction = route_in_transaction
        self._epoch = ""
        self._producers = producer_revisions or {}
        self.owns_occurrences = False
        self.delivers = delivers
        self.files = files
        self.assets = assets
        self.emoji_store = emoji_store
        self.import_root = import_root

    def change_route(self) -> None:
        """A hot replacement of the Core filter ends all leases under the old filter."""
        self._epoch = uuid4().hex
        self._route_in_transaction = None

    def grant_revision(self, conn: Connection, key: ConversationKey) -> str:
        """Return the active producer generation in the current transaction."""
        return self._epoch + self._grant(conn, key)

    def _permitted(
        self, key: ConversationKey, purpose: Purpose, conn: Connection | None = None
    ) -> bool:
        if not (
            self._route_in_transaction(conn, key)
            if conn and self._route_in_transaction
            else self.allows(key)
        ):
            return False
        if purpose == "learning":
            return self.learns(key)
        if purpose == "delivery":
            return self.delivers(key)
        return purpose in ("recall", "management", "original")

    def can_acquire(self, conn: Connection, row: InboxMessage) -> bool:
        """Apply the same sender and deployment checks to unresolved forwards."""
        return _eligible(row) and self._permitted(row.conversation, "learning", conn)

    @contextmanager
    def _snapshot(self, connection: Connection | None, purpose: Purpose) -> Iterator[Connection]:
        if connection is not None:
            if purpose in ("original", "delivery"):
                raise ValueError("文件核验必须在独立读取阶段执行")
            yield connection
        else:
            with self.store.read_connection() as conn:
                conn.execute("BEGIN")
                yield conn

    def capture(
        self,
        row: InboxMessage,
        position: int,
        kind: Literal["attachment", "segment"],
        *,
        purpose: Purpose = "learning",
        connection: Connection | None = None,
    ) -> ImageWitness | None:
        """Bind one original position. A segment number is never an attachment index."""
        if type(position) is not int or position < 0:
            return None
        for witness in self.capture_many((row,), purpose=purpose, connection=connection):
            if witness.location.position_kind == kind and witness.location.path == str(position):
                return witness
        return None

    def capture_many(
        self,
        rows: Sequence[InboxMessage],
        *,
        purpose: Purpose = "learning",
        connection: Connection | None = None,
    ) -> tuple[ImageWitness, ...]:
        """Read the current notes and verified receipt positions in the same snapshot."""
        expected = {
            r.id: r
            for r in rows
            if _eligible(r) and self._permitted(r.conversation, purpose, connection)
        }
        if not expected:
            return ()
        with self._snapshot(connection, purpose) as conn:
            checked = self.store.get_messages_by_ids(
                expected, connection=conn, include_catalog_notes=True
            )
            current = [
                checked[i]
                for i, original in expected.items()
                if i in checked
                and checked[i].direction == original.direction
                and checked[i].timestamp == original.timestamp
                and same_image_source(
                    checked[i].perception, original.perception, allow_renames=True
                )
            ]
            bound = self._capture(conn, current, expected)
        return self._filter(bound, purpose, connection)

    def _capture(
        self, conn: Connection, rows: Sequence[InboxMessage], expected: dict[int, InboxMessage]
    ) -> list[_Bound]:
        outbound = {r.id: r for r in rows if r.direction == "outgoing"}
        sent = read_sent_media(conn, outbound) if outbound else {}
        owners = {row.id for row in rows if row.direction == "incoming"}
        owners.update(
            item.source_inbox_id
            for items in sent.values()
            for item in items
            if item.source_inbox_id is not None
        )
        links = _links(conn, owners) if owners else {}
        result = []
        for row in rows:
            selections = {item.component_position: item for item in sent.get(row.id, ())}
            version = source_revision(platform_material(row))
            binding = binding_revision(row.perception)
            grant = self.grant_revision(conn, row.conversation)
            for slot in image_positions(row):
                if slot.kind == "attachment" and row.id in expected:
                    original = expected[row.id].perception
                    i = slot.position
                    if i >= len(original.attachments) or not matches_attachment_snapshot(
                        (row.perception, row.perception.attachments[i], row.attachment_notes[i]),
                        original,
                        original.attachments[i],
                    ):
                        continue
                selection = selections.get(slot.position)
                owner = (row.id, slot.position)
                if selection and selection.source_inbox_id is not None:
                    assert selection.source_position is not None
                    owner = selection.source_inbox_id, selection.source_position
                link = links.get(owner)
                witness = _witness(row, slot, version, binding, grant, selection, link)
                if witness:
                    if self._producers:
                        epoch = "".join(
                            f":{self._producers[name]}"
                            for name in (witness.origin, witness.kind)
                            if name in self._producers
                        )
                        witness = replace(witness, grant_revision=grant + epoch)
                    result.append(_Bound(witness, row.conversation, link, selection))
        return result

    def _filter(
        self, bound: list[_Bound], purpose: Purpose, connection: Connection | None = None
    ) -> tuple[ImageWitness, ...]:
        return tuple(
            item.witness
            for item in bound
            if (purpose in ("learning", "recall", "management") or self._readable(item, purpose))
            and self._permitted(item.key, purpose, connection)
        )

    def caption_current(self, conn: Connection, witness: ImageWitness, revision: str) -> bool:
        """Use the exact note generation for both console review and dispatch."""
        location = witness.location
        if location.family != "inbox" or location.position_kind != "attachment":
            return False
        row_id, position = int(location.row_id), int(location.path)
        row = self.store.get_messages_by_ids(
            (row_id,), connection=conn, include_catalog_notes=True
        ).get(row_id)
        if not row or position >= len(row.attachment_notes):
            return False
        note = row.attachment_notes[position]
        return bool(
            note
            and note.source in OBSERVED_CAPTIONS
            and caption_generation(note.value, note.source) == revision
        )

    def original(self, witness: ImageWitness, *, management: bool = False) -> bytes | None:
        """Read only the bound local original, without any remote fallback."""
        if witness.origin == "imported":
            with self._snapshot(None, "original") as conn:
                return imported_bytes(conn, witness, self.import_root)
        if witness.location.family != "inbox" or not witness.digest:
            return None
        identifier = int(witness.location.row_id)
        with self._snapshot(None, "original") as conn:
            row = self.store.get_messages_by_ids(
                [identifier], connection=conn, include_catalog_notes=True
            ).get(identifier)
            if (
                not row
                or not _eligible(row)
                or not self._permitted(
                    row.conversation, "management" if management else "learning", conn
                )
            ):
                return None
            for item in self._capture(conn, [row], {}):
                expected = (
                    replace(witness, grant_revision=item.witness.grant_revision)
                    if management
                    else witness
                )
                if item.witness == expected:
                    data = self._read(item, "original")
                    if data and sha256(data).hexdigest() == witness.digest:
                        return data
        return None

    def _readable(self, item: _Bound, purpose: Purpose) -> bool:
        return self._read(item, purpose) is not None

    def _read(self, item: _Bound, purpose: Purpose) -> bytes | None:
        key, witness, link, selection = item.key, item.witness, item.link, item.selection
        digest = witness.digest
        if (
            not digest
            or (witness.origin == "forward" and purpose == "delivery")
            or not self._permitted(key, purpose)
        ):
            return None
        if witness.kind == "sticker":
            catalog = self.emoji_store
            if not catalog or digest not in catalog.visible_meanings({digest}):
                return None
            return (
                catalog.read_sendable(digest)
                if purpose == "delivery"
                else catalog.read_media(digest)
            )
        if selection and selection.asset_name:
            asset = self.assets.read(key, selection.asset_name) if self.assets else None
            return asset[1] if asset and sha256(asset[1]).hexdigest() == digest else None
        if (
            self.files
            and link
            and link.available
            and link.digest == digest
            and (not selection or selection.source_file_id == link.file_id)
        ):
            return self.files.read(digest, link.mime, link.size)
        return None

    def file_owner(self, conn: Connection, witness: ImageWitness) -> tuple[str, str] | None:
        """Identify retained file references for an authorized review, without reading bytes."""
        digest, location = witness.digest, witness.location
        if not digest or not self.current(witness, "management", connection=conn):
            return None
        if location.family != "inbox":
            return location.family, digest
        if witness.kind == "sticker":
            if self.emoji_store and visible_catalogue_version(conn, digest) is not None:
                return "catalogue", digest
            return None
        owner, position = int(location.row_id), int(location.path)
        if location.position_kind == "segment":
            kind, owner, position, _, name = json.loads(witness.attachment_id)
            if kind == "asset":
                return "approved_asset", json.dumps((location.owner_key, name))
        link = _links(conn, (owner,)).get((owner, position))
        if link and link.available and link.digest == digest:
            return "inbox", digest
        return None

    def current(
        self, witness: ImageWitness, purpose: Purpose, *, connection: Connection | None = None
    ) -> bool:
        """An old learning grant cannot be revived by switching it on again."""
        return witness in self.current_many((witness,), purpose, connection=connection)

    def recall_positions(
        self, conn: Connection, identifiers: Collection[int]
    ) -> tuple[ImageWitness, ...]:
        """Bind current authorized Inbox rows for a bounded batch of vector IDs."""
        rows = self.store.get_messages_by_ids(
            identifiers, connection=conn, include_catalog_notes=True
        )
        eligible = [
            r
            for r in rows.values()
            if _eligible(r) and self._permitted(r.conversation, "recall", conn)
        ]
        return self._filter(self._capture(conn, eligible, {}), "recall", conn)

    def current_many(
        self,
        witnesses: Collection[ImageWitness],
        purpose: Purpose,
        *,
        connection: Connection | None = None,
    ) -> frozenset[ImageWitness]:
        """A pending identity can gain an authoritative digest, never change a known one."""
        requested = [w for w in witnesses if w.location.family == "inbox"]
        with self._snapshot(connection, purpose) as conn:
            valid = {
                w
                for w in witnesses
                if w.location.family != "inbox"
                and purpose != "delivery"
                and (
                    imported_bytes(conn, w, self.import_root) is not None
                    if purpose == "original"
                    else imported_current(conn, w, management=purpose == "management")
                )
            }
            if not requested:
                return frozenset(valid)
            rows = self.store.get_messages_by_ids(
                (int(w.location.row_id) for w in requested),
                connection=conn,
                include_catalog_notes=True,
            )
            eligible = [
                r
                for r in rows.values()
                if _eligible(r) and self._permitted(r.conversation, purpose, connection)
            ]
            bound = self._capture(conn, eligible, {})
            unarchived = {item.witness.location for item in bound if not item.witness.digest}
            verified = verified_digests(
                conn,
                [
                    w
                    for w in requested
                    if self.owns_occurrences
                    and w.digest
                    and w.kind == "image"
                    and purpose in ("recall", "learning", "management")
                    and w.location in unarchived
                ],
                include_disabled=purpose == "management",
            )
        actual = {item.witness.location: item for item in bound}
        for old in requested:
            item = actual.get(old.location)
            if not item:
                continue
            new = item.witness
            if not new.digest and old.digest and verified.get(old.location.key) == old.digest:
                # B1 may have verified an original while archive storage was off.
                # That identity survives eviction, but grants no access to a file.
                new = replace(new, digest=old.digest)
            updated = replace(
                old,
                digest=old.digest or new.digest,
                grant_revision=new.grant_revision
                if purpose in ("recall", "management")
                else old.grant_revision,
            )
            if updated == new and self._filter([item], purpose, connection):
                valid.add(old)
        return frozenset(valid)


def position_binding(binding: str, identity: str, reported: str | None) -> str:
    """Use one attachment revision for acquisition and verified vector provenance."""
    return sha256(json.dumps((binding, identity, reported)).encode()).hexdigest()


def _witness(
    row: InboxMessage,
    slot: ImagePosition,
    revision: str,
    binding: str,
    grant: str,
    selection: SentMedia | None,
    link: _Link | None,
) -> ImageWitness | None:
    source, position = row.perception, slot.position
    assert source.route
    reported = None
    if slot.kind == "segment":
        if selection is None:
            return None
        identity = json.dumps(
            (
                selection.kind,
                selection.source_inbox_id,
                selection.source_position,
                selection.source_file_id,
                selection.asset_name,
            ),
            separators=(",", ":"),
            ensure_ascii=False,
        )
        digest = selection.digest
        sticker = selection.kind == "sticker"
        origin = "sent"
    else:
        item, note = source.attachments[position], row.attachment_notes[position]
        if link and link.file_id != item.file_id:
            return None
        sticker, identity = item.is_emoji, item.file_id
        if slot.forward_revision:
            reported = item.forward_sender
            identity = json.dumps(
                (item.file_id, slot.component_path, slot.forward_revision),
                separators=(",", ":"),
                ensure_ascii=False,
            )
        origin = "forward" if reported else "received"
        digest = link.digest if link else None
        if sticker:
            # Only the exact tag comes from hashing the source bytes. A matched
            # label can describe another sticker with similar visual features.
            digest = (
                note.value
                if note and note.exact_emoji and re.fullmatch("[a-f0-9]{64}", note.value)
                else None
            )
    binding = position_binding(binding, identity, reported)
    return ImageWitness(
        ImageLocation(
            "inbox", row.conversation.language_scope_key(), str(row.id), slot.kind, str(position)
        ),
        revision,
        origin,
        "sticker" if sticker else "image",
        identity,
        source.visibility,
        message_id=source.route.message_id,
        speaker_id=source.sender_id,
        reported_speaker=reported,
        observed_at=row.timestamp,
        digest=digest,
        grant_revision=grant,
        binding_revision=binding,
    )
