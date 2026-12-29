"""Evidence for D521 caption matches. Only verified exact copies may become notes.

Result kinds adapt MaiBot 1.4.8, src/maisaka/memory/image_injector.py,
ImageMemoryInjector.build_injection_message (GPL-3.0). See THIRD_PARTY.md.
"""

import json
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from enum import Enum, auto
from hashlib import sha256
from math import isfinite, sumprod
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Literal

from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import write_transaction

from .inbox_notes import OBSERVED_CAPTIONS, InboxImageNote, _note_matches, read_attachment_note
from .inbox_queries import (
    _MESSAGE_COLUMNS,
    _MESSAGES,
    USER_VISIBLE_INBOX_MESSAGE,
    ConversationKey,
    _find_visible_message,
    _message,
)
from .perception import Perception, VisibilityScope, same_image_source

type CaptionRequest = tuple[ConversationKey, VisibilityScope, str]
type Grants = Callable[[ConversationKey], bool]


class OriginalDigest(str):
    """Only a digest calculated from input bytes can stand in for an absent archive."""

    def __new__(cls, data: bytes) -> "OriginalDigest":
        """Derive identity before any writer is acquired."""
        return super().__new__(cls, sha256(data).hexdigest())


class PriorNote(Enum):
    """Legacy non-picture writers can omit the expectation. Explicit None means empty."""

    UNSPECIFIED = auto()


type ExpectedNote = InboxImageNote | PriorNote | None


@dataclass(frozen=True)
class CaptionWitness:
    """A transient source snapshot, including the original grant check for deferred copies."""

    source: Perception
    note: InboxImageNote
    digest: str | None = None
    space: str | None = None
    vector: str | None = field(default=None, repr=False)
    mime: str = ""
    size: int = 0
    files: InboxMediaFiles | None = field(default=None, repr=False)
    allows: Grants | None = field(default=None, repr=False, compare=False)

    def verified_original(self) -> bool:
        """Read and hash before the write transaction. Recheck the binding inside it."""
        return (
            self.digest is not None
            and self.files is not None
            and self.files.read(self.digest, self.mime, self.size) is not None
        )


@dataclass(frozen=True)
class CaptionMatch:
    """A vector hit stays a hint even when its score is one."""

    kind: Literal["exact", "similar"]
    text: str
    score: float
    source_inbox_id: int
    source_position: int
    witness: CaptionWitness = field(repr=False)


def caption_scope(
    conversation: ConversationKey,
    visibility: VisibilityScope,
    source: ConversationKey,
    scope: VisibilityScope,
) -> bool:
    """Preserve D428 visibility for retrieval and for the initial copy."""
    return (
        source == conversation
        or scope is VisibilityScope.GROUP
        or scope is visibility is VisibilityScope.USER_ONLY
    )


# D428 applies to the source, even when an approved asset has the same digest.
_ELIGIBLE = f"""
    m.direction='incoming' AND {USER_VISIBLE_INBOX_MESSAGE}
    AND (:exclude IS NULL OR m.id != :exclude)
    AND picture_allowed(
        c.platform,c.account_id,c.kind,c.recipient_id,nullif(c.temporary_group_id,''))
    AND (
        m.visibility='group' OR (m.visibility='user_only' AND request.value->>'$[1]'='user_only')
        OR json_array(c.platform,c.account_id,c.kind,c.recipient_id,c.temporary_group_id)
           = request.value->'$[0]'
    )
    AND a.value->>'$[0]'='image' AND a.value->>'$[1]'!=''
    AND NOT coalesce(a.value->>'$[2]',0) AND coalesce(a.value->>'$[4]','')=''
    AND picture_caption_origin(m.image_notes,a.key) IN ('direct','exact')
"""

# Keep the digest lookup indexed. Materialize one winning link before decoding any message.
_EXACT = f"""
    WITH winners AS MATERIALIZED (
        SELECT request.key AS request_id, (
            SELECT link.rowid FROM inbox_media_links link INDEXED BY idx_inbox_media_digest
            JOIN inbox_media_assets asset ON asset.digest=link.digest AND asset.available=1
            JOIN inbox_messages m ON m.id=link.message_id
            JOIN inbox_conversations c ON c.id=m.conversation_id
            JOIN json_each(m.attachments) a ON a.key=link.position AND a.value->>'$[1]'=link.file_id
            WHERE link.digest=request.value->>'$[2]' AND {_ELIGIBLE}
            ORDER BY link.message_id DESC, link.position LIMIT 1
        ) AS link_id FROM json_each(:requests) request
    )
    SELECT {_MESSAGE_COLUMNS}, request_id, link.position, link.digest, asset.mime, asset.size
    FROM winners JOIN inbox_media_links link ON link.rowid=winners.link_id
    JOIN inbox_media_assets asset USING(digest)
    JOIN inbox_messages m ON m.id=link.message_id
    JOIN inbox_conversations c ON c.id=m.conversation_id
"""

_SIMILAR = f"""
    SELECT v.message_id, a.key AS position, v.vector
    FROM json_each(:requests) request
    CROSS JOIN inbox_image_vectors v
    CROSS JOIN inbox_messages m ON m.id=v.message_id
    JOIN inbox_conversations c ON c.id=m.conversation_id
    JOIN json_each(m.attachments) a ON a.value->>'$[1]'=v.attachment
    WHERE v.space=:space AND {_ELIGIBLE}
"""


def exact_captions(
    database: Connection,
    requests: Sequence[CaptionRequest],
    exclude: int | None,
    files: InboxMediaFiles,
    allows: Grants | None,
) -> dict[CaptionRequest, CaptionMatch]:
    """Deduplicate authorized requests and verify each distinct original only once per page."""
    accepted = list(dict.fromkeys(row for row in requests if not allows or allows(row[0])))
    payload = [(key.parameters(), scope, digest) for key, scope, digest in accepted]
    matches: dict[CaptionRequest, CaptionMatch] = {}
    checked: dict[str, bool] = {}
    rows = database.execute(
        _EXACT, {"requests": json.dumps(payload, ensure_ascii=False), "exclude": exclude}
    ).fetchall()
    for row in rows:
        request = accepted[row["request_id"]]
        digest = row["digest"]
        position = row["position"]
        source = _message(row)
        note = read_attachment_note(row["image_notes"], position)
        assert note is not None
        proof = CaptionWitness(
            source.perception,
            note,
            digest,
            mime=row["mime"],
            size=row["size"],
            files=files,
            allows=allows,
        )
        if digest not in checked:
            checked[digest] = proof.verified_original()
        if checked[digest] and (not allows or (allows(source.conversation) and allows(request[0]))):
            matches[request] = CaptionMatch(
                "exact", note.value.strip(), 1.0, source.id, position, proof
            )
    return matches


def similar_caption(
    database: Connection,
    conversation: ConversationKey,
    visibility: VisibilityScope,
    space: str,
    query: tuple[float, ...],
    exclude: int | None,
    minimum: float,
    allows: Grants | None,
) -> CaptionMatch | None:
    """Score eligible vectors only. Prefer the newest source and then the earliest position."""
    payload = json.dumps([(conversation.parameters(), visibility)], ensure_ascii=False)
    rows = database.execute(_SIMILAR, {"requests": payload, "exclude": exclude, "space": space})
    best: Row | None = None
    rank: tuple[float, int, int] | None = None
    for row in rows:
        try:
            vector = json.loads(row["vector"])
            if not isinstance(vector, list) or len(vector) != len(query):
                continue
            score = sumprod(query, vector)
        except (ValueError, TypeError, OverflowError):
            continue
        if not isfinite(score) or score < minimum:
            continue
        key = score, row["message_id"], -row["position"]
        if rank is None or key > rank:
            best, rank = row, key
    if best is None or rank is None:
        return None
    row = database.execute(f"{_MESSAGES} WHERE m.id=?", (best["message_id"],)).fetchone()
    source = _message(row)
    if allows and (not allows(conversation) or not allows(source.conversation)):
        return None
    position = best["position"]
    note = read_attachment_note(row["image_notes"], position)
    assert note is not None
    proof = CaptionWitness(
        source.perception, note, space=space, vector=best["vector"], allows=allows
    )
    return CaptionMatch("similar", note.value.strip(), rank[0], source.id, position, proof)


def source_current(
    database: Connection,
    match: CaptionMatch,
    conversation: ConversationKey,
    visibility: VisibilityScope,
    exclude_message_id: int | None,
    allows: Grants | None,
) -> bool:
    """Check the chosen position, source and stored note in the caller's snapshot."""
    proof = match.witness
    key = ConversationKey.from_perception(proof.source)
    index = match.source_position
    if (
        match.source_inbox_id == exclude_message_id
        or not 0 <= index < len(proof.source.attachments)
        or not caption_scope(conversation, visibility, key, proof.source.visibility)
        or not isfinite(match.score)
        or proof.note.source not in OBSERVED_CAPTIONS
        or not match.text
        or match.text != proof.note.value.strip()
    ):
        return False
    for permits in (proof.allows, allows):
        if permits and (not permits(key) or not permits(conversation)):
            return False
    item = proof.source.attachments[index]
    if item.kind != "image" or item.is_emoji or item.forward_sender or not item.file_id:
        return False
    row = _find_visible_message(database, key, match.source_inbox_id)
    if (
        row is None
        or row["direction"] != "incoming"
        or not same_image_source(_message(row).perception, proof.source, allow_renames=True)
        or read_attachment_note(row["image_notes"], index) != proof.note
    ):
        return False
    if match.kind == "similar":
        return (
            database.execute(
                "SELECT 1 FROM inbox_image_vectors "
                "WHERE message_id=? AND attachment=? AND space=? AND vector=?",
                (match.source_inbox_id, item.file_id, proof.space, proof.vector),
            ).fetchone()
            is not None
        )
    return (
        match.kind == "exact"
        and match.score == 1
        and database.execute(
            "SELECT 1 FROM inbox_media_links JOIN inbox_media_assets USING(digest) "
            "WHERE message_id=? AND position=? AND file_id=? AND digest=? "
            "AND available=1 AND mime=? AND size=?",
            (match.source_inbox_id, index, item.file_id, proof.digest, proof.mime, proof.size),
        ).fetchone()
        is not None
    )


def target_current(
    database: Connection,
    identifier: int,
    source: Perception,
    position: int,
    expected_note: ExpectedNote,
    digest: str | None,
    allows: Grants | None,
    *,
    note_source: str | None = None,
) -> bool:
    """Validate a still-authorized ordinary image and compare the previous note atomically."""
    key = ConversationKey.from_perception(source)
    if (allows and not allows(key)) or not 0 <= position < len(source.attachments):
        return False
    row = _find_visible_message(database, key, identifier)
    if (
        row is None
        or row["direction"] != "incoming"
        or not same_image_source(_message(row).perception, source, allow_renames=True)
    ):
        return False
    if note_source is not None:
        current = read_attachment_note(row["image_notes"], position)
        if current and current.source in OBSERVED_CAPTIONS and note_source not in OBSERVED_CAPTIONS:
            return False
        if expected_note is PriorNote.UNSPECIFIED and note_source in OBSERVED_CAPTIONS:
            expected_note = None
        if expected_note is not PriorNote.UNSPECIFIED and current != expected_note:
            return False
    if digest is None:
        return True
    # The target can be a freshly downloaded original when archiving is disabled.
    link = database.execute(
        "SELECT file_id,digest FROM inbox_media_links WHERE message_id=? AND position=?",
        (identifier, position),
    ).fetchone()
    return link is None or tuple(link) == (source.attachments[position].file_id, digest)


def save_attachment_note(
    path: Path,
    identifier: int,
    source: Perception,
    position: int,
    note: InboxImageNote,
    expected_note: ExpectedNote,
    match: CaptionMatch | None,
    digest: str | None,
    allows: Grants | None,
    on_save: Callable[[Connection, int, int, InboxImageNote, str | None], None] | None = None,
    *,
    connection: Connection | None = None,
) -> bool:
    """Write once against the original snapshot and the expected ordinary caption."""
    if (
        not note.value.strip()
        or source.route is None
        or not source.route.message_id
        or not 0 <= position < len(source.attachments)
        or not _note_matches(source.attachments[position], note.source)
    ):
        return False
    if note.source == "vlm_exact":
        if (
            match is None
            or match.kind != "exact"
            or expected_note not in (None, PriorNote.UNSPECIFIED)
            or note.value != match.text
            or digest is None
            or digest != match.witness.digest
            or not match.witness.verified_original()
        ):
            return False
    elif match is not None:
        return False
    writer = (
        nullcontext(connection)
        if connection is not None
        else write_transaction(path, operation="inbox.image_note")
    )
    with writer as database:
        if not target_current(
            database,
            identifier,
            source,
            position,
            expected_note,
            digest,
            allows,
            note_source=note.source,
        ):
            return False
        if match and not source_current(
            database,
            match,
            ConversationKey.from_perception(source),
            source.visibility,
            identifier,
            allows,
        ):
            return False
        # Historical catalog matches still require registration unless known to be exact.
        kind = "emoji_exact" if note.source == "emoji_catalog" and note.exact_emoji else note.source
        saved = (
            database.execute(
                "UPDATE inbox_messages SET image_notes=json_set(image_notes,?,json(?)) WHERE id=?",
                (f'$."{position}"', json.dumps((kind, note.value), ensure_ascii=False), identifier),
            ).rowcount
            > 0
        )
        if saved and on_save:
            on_save(
                database,
                identifier,
                position,
                note,
                str(digest) if isinstance(digest, OriginalDigest) else None,
            )
        return saved
