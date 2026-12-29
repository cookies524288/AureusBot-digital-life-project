"""Bind imported image knowledge to its original installation or staged source (D528).

Adapted from A_Memorix 2.0.0, core/image/runtime.py, import_records and
release_installation (AGPL-3.0). Resolve keys after projection, inside the
existing publication transaction. Never create an Inbox or a live statement.
See THIRD_PARTY.md.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Literal

from aureus.memory.bundle_images import IMAGE_LIMIT_BYTES, inspect_image
from aureus.memory.bundle_sources import MIGRATED_RECORD_SIGNATURE
from aureus.memory.history import MemorySource, active_history_knowledge
from aureus.memory.image_observations import add_observation, refresh_observation
from aureus.memory.image_occurrences import (
    ImageLocation,
    ImageWitness,
    OccurrenceRef,
    image_excluded,
    occurrence_at,
    record_occurrence,
)
from aureus.memory.image_targets import ImageTarget, LinkAccess, history_target


def original_hash(*values: object) -> str:
    """Hash immutable source values, never a local primary key or grant version."""
    return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _history(conn: Connection, key: str, owner: str, *, structural: bool = False) -> Row | None:
    """A missing structural locator is not a missing statement or dependent fact."""
    cursor = conn.cursor()
    cursor.row_factory = Row
    row = cursor.execute(
        """SELECT h.*,coalesce(e.revision,0) AS edit_revision
        FROM memory_history h LEFT JOIN memory_edits e
        ON e.kind='history' AND e.entry_id=h.id
        WHERE h.source_key=? AND (h.status='active' OR (? AND h.status='missing'))
          AND coalesce(e.is_enabled,1) AND NOT coalesce(e.is_removed,0)
          AND NOT coalesce(e.is_bundle_removed,0) AND e.edited_content IS NULL""",
        (key, structural),
    ).fetchone()
    if row is None:
        return None
    family, _, identifier = owner.partition(":")
    if family == "package":
        authorized = conn.execute(
            """SELECT 1 FROM memory_bundle_members m
           JOIN memory_bundles b USING(installation_id)
           WHERE m.installation_id=? AND m.entry_id=? AND b.installed""",
            (identifier, row["id"]),
        ).fetchone()
    else:
        authorized = conn.execute(
            f"""SELECT 1 FROM memory_bundle_sources member
            JOIN memory_history original USING(source_key)
            WHERE member.instance=? AND member.source_key=?
              AND member.signature={MIGRATED_RECORD_SIGNATURE}""",
            (identifier, key),
        ).fetchone()
    return row if authorized else None


def imported_current(conn: Connection, witness: ImageWitness, *, management: bool = False) -> bool:
    """Recheck both original locators and the exact active generation."""
    if witness.origin != "imported" or image_excluded(conn, witness):
        return False
    ref = occurrence_at(conn, witness.location)
    if not ref or witness != ref.witness or (ref.state == "disabled" and not management):
        return False
    owner = witness.location.owner_key
    return all(
        _history(conn, key, owner, structural=True) is not None
        for key in (witness.message_id, witness.attachment_id)
    )


def imported_bytes(
    conn: Connection, witness: ImageWitness, attachment_root: Path | None
) -> bytes | None:
    """Read the selected owner's local original. Digest equality grants no fallback."""
    digest = witness.digest
    if not digest or not imported_current(conn, witness):
        return None
    if witness.location.family == "package":
        row = conn.execute(
            """SELECT content FROM memory_bundle_images b
          JOIN memory_bundle_image_owners a USING(digest)
          WHERE a.installation_id=? AND b.digest=?""",
            (witness.location.owner_key.removeprefix("package:"), digest),
        ).fetchone()
        if not row:
            return None
        payload = row[0]
    else:
        if not attachment_root:
            return None
        directory = (attachment_root / "attachments").resolve()
        path = (directory / digest).resolve()
        if directory.parent != attachment_root.resolve() or path.parent != directory:
            return None
        try:
            with path.open("rb") as reader:
                payload = reader.read(IMAGE_LIMIT_BYTES + 1)
        except OSError:
            return None
    if len(payload) > IMAGE_LIMIT_BYTES or sha256(payload).hexdigest() != digest:
        return None
    try:
        inspect_image(payload)
    except ValueError:
        return None
    return payload


def imported_observation_current(
    conn: Connection,
    witness: ImageWitness,
    owner_ref: str,
    text: str | None = None,
    *,
    digest: str | None = None,
) -> bool:
    """Apply maintenance overlays on the staged source as well as image maintenance."""
    row = _history(conn, owner_ref, witness.location.owner_key)
    if not row:
        return False
    content = row["content"].strip()
    return sha256(content.encode()).hexdigest() == digest if digest else content == text


def _signature(row: Row) -> str:
    return original_hash(
        row["source_key"],
        row["content"],
        row["recorded_at"],
        row["evidence"],
        row["valid_from"],
        row["valid_to"],
        row["status"],
    )


def imported_link(conn: Connection, ref: OccurrenceRef, row: Row, access: LinkAccess) -> str | None:
    """Verify an imported semantic link without treating its structural row as testimony."""
    owner = ref.witness.location.owner_key
    if not imported_current(conn, ref.witness, management=True):
        return None
    if row["text"] and not imported_observation_current(
        conn, ref.witness, row["owner_ref"], row["text"]
    ):
        return None
    target = ImageTarget(row["target_type"], row["target_id"])
    if target.kind in ("entity", "relation") and not access.graph:
        return None
    link = _history(conn, row["support_key"], owner, structural=True)
    record = _history(conn, target.identifier, owner, structural=target.kind == "entity")
    if not record or not link:
        return None
    if target.kind in ("entity", "relation"):
        graph = conn.execute(
            "SELECT status,subject_source,object_source FROM memory_graph_sources "
            "WHERE source_key=?",
            (target.identifier,),
        ).fetchone()
        if not graph or graph[0] != "active":
            return None
        if target.kind == "relation" and not all(
            endpoint
            and _history(conn, endpoint, owner, structural=True)
            and conn.execute(
                "SELECT 1 FROM memory_graph_sources WHERE source_key=? "
                "AND status='active' AND kind='entity'",
                (endpoint,),
            ).fetchone()
            for endpoint in graph[1:]
        ):
            return None
    elif not next(
        active_history_knowledge(conn, access.now, source=MemorySource.decode(target.identifier)),
        None,
    ):
        return None
    stamp = access.now.timestamp()
    if (record["valid_from"] is not None and stamp < record["valid_from"]) or (
        record["valid_to"] is not None and stamp >= record["valid_to"]
    ):
        return None
    recorded = record["recorded_at"]
    instant = datetime.fromtimestamp(recorded, UTC) if recorded is not None else None
    if access.constraints and not access.constraints.check_history(record["person_key"], instant):
        return None
    version = original_hash(_signature(record), _signature(link))
    return (
        original_hash(version, record["edit_revision"], link["edit_revision"])
        if version == row["evidence_revision"]
        else None
    )


@dataclass(frozen=True, slots=True)
class ImportedOccurrence:
    """A real original location, optionally without verified local media."""

    source: MemorySource
    asset: MemorySource
    digest: str | None
    path: str
    observed: datetime | None
    reported_speaker: str | None = None
    visibility: str = "user_only"
    sticker: bool = False


@dataclass(frozen=True, slots=True)
class ImportedNote:
    """Original IDs are scoped by the installation, including a replaced generation."""

    source: MemorySource
    occurrence: str
    text: str
    provenance: str
    confirmation: str
    observed: datetime | None
    replaced_by: str = ""
    reporter: str = ""
    evidence: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ImportedEdge:
    """A structural reference whose destination has already been remapped."""

    source: MemorySource
    occurrence: str
    target: MemorySource
    relation: str
    observed: datetime | None = None
    reporter: str = ""
    note: str = ""
    has_metadata: bool = False


@dataclass(slots=True)
class ImageImport:
    """Map external references once, after all of their semantic dependencies exist."""

    family: Literal["maibot", "package"]
    identifier: str
    occurrences: dict[str, ImportedOccurrence] = field(default_factory=dict)
    notes: dict[str, ImportedNote] = field(default_factory=dict)
    edges: list[ImportedEdge] = field(default_factory=list)
    skipped: int = 0
    unresolved: int = 0

    @property
    def owner(self) -> str:
        """The installation ID is derived from the original package ID and version."""
        return f"{self.family}:{self.identifier}"

    def _witness(self, key: str, item: ImportedOccurrence) -> ImageWitness:
        source, asset = item.source.encode(), item.asset.encode()
        path = item.path or "import"
        location = ImageLocation(
            self.family,
            self.owner,
            key,
            "import" if self.family == "package" else "component",
            path,
        )
        return ImageWitness(
            location,
            original_hash(source, asset, path),
            "imported",
            "sticker" if item.sticker else "image",
            asset,
            item.visibility,
            message_id=source,
            reported_speaker=item.reported_speaker,
            observed_at=item.observed,
            digest=item.digest,
            binding_revision=original_hash(asset, item.path, item.sticker),
        )

    def publish(self, conn: Connection, now: datetime) -> dict[str, OccurrenceRef]:
        """Keep unresolved legacy rows in their archive, never invent an edge or active text."""
        refs: dict[str, OccurrenceRef] = {}
        for key, item in self.occurrences.items():
            witness = self._witness(key, item)
            if image_excluded(conn, witness):
                self.skipped += 1
                continue
            if not all(
                _history(conn, code, self.owner, structural=True)
                for code in (witness.attachment_id, witness.message_id)
            ):
                self.unresolved += 1
                continue
            previous = occurrence_at(conn, witness.location)
            ref = record_occurrence(conn, witness, now)
            if ref.state not in ("pending", "active"):
                continue
            if previous:
                # An operator may have disabled, edited or removed any child.
                # Replaying the same snapshot is not a second publication.
                if previous.state == "pending" and ref.state == "active":
                    for (identifier,) in conn.execute(
                        "SELECT id FROM memory_image_observations WHERE occurrence_id=?", (ref.id,)
                    ):
                        refresh_observation(conn, identifier)
                continue
            refs[key] = ref
        mapped = {}
        for key, note in self.notes.items():
            if not (ref := refs.get(note.occurrence)):
                continue
            source = note.source.encode()
            identifier = add_observation(
                conn,
                ref,
                "imported",
                note.confirmation or "unconfirmed",
                source,
                original_hash(source, note.text, note.provenance, note.confirmation),
                now,
                text=note.text,
                observed_at=note.observed,
                evidence={
                    "provenance": note.provenance,
                    "reporter": note.reporter,
                    "source": note.evidence,
                    "observed": note.observed.timestamp() if note.observed else None,
                },
            )
            if identifier:
                mapped[key] = identifier
                if note.observed is None:
                    conn.execute(
                        "UPDATE memory_image_observations SET observed_at=NULL WHERE id=?",
                        (identifier,),
                    )
        for key, identifier in mapped.items():
            note = self.notes[key]
            if not note.replaced_by:
                continue
            successor = mapped.get(note.replaced_by)
            if successor is not None and (
                successor == identifier
                or self.notes[note.replaced_by].occurrence != note.occurrence
            ):
                successor = None
            if successor is None:
                self.unresolved += 1
            conn.execute(
                """UPDATE memory_image_observations SET state='superseded',superseded_by=?
                WHERE id=?""",
                (successor, identifier),
            )
            refresh_observation(conn, identifier)
        for edge in self.edges:
            if (ref := refs.get(edge.occurrence)) and not self._edge(conn, ref, edge, mapped, now):
                self.unresolved += 1
        return refs

    def _edge(
        self,
        conn: Connection,
        ref: OccurrenceRef,
        edge: ImportedEdge,
        mapped: dict[str, int],
        now: datetime,
    ) -> bool:
        key = edge.source.encode()
        link = _history(conn, key, self.owner, structural=True)
        target = history_target(edge.target)
        if not target or not link:
            return False
        destination = _history(
            conn, target.identifier, self.owner, structural=target.kind == "entity"
        )
        if not destination:
            return False
        version = original_hash(_signature(destination), _signature(link))
        if edge.note:
            if edge.note not in mapped or self.notes[edge.note].occurrence != edge.occurrence:
                return False
            observation = mapped[edge.note]
            if edge.reporter or edge.observed or edge.has_metadata:
                conn.execute(
                    """UPDATE memory_image_observations
                    SET evidence=json_set(evidence,'$.links',
                        json_patch(coalesce(evidence->'$.links','{}'),?))
                    WHERE id=?""",
                    (
                        json.dumps(
                            {
                                key: {
                                    "reporter": edge.reporter,
                                    "has_metadata": edge.has_metadata,
                                    "observed": edge.observed.timestamp()
                                    if edge.observed
                                    else None,
                                }
                            }
                        ),
                        observation,
                    ),
                )
        else:
            # An independent structural edge has no assertion text. Bind it to its
            # own evidence, never to the newest unrelated caption on the picture.
            observation = add_observation(
                conn,
                ref,
                "imported",
                "unconfirmed",
                key,
                version,
                now,
                content_digest=version,
                observed_at=edge.observed,
                evidence={
                    "reporter": edge.reporter,
                    "has_metadata": edge.has_metadata,
                    "provenance": "link",
                    "observed": edge.observed.timestamp() if edge.observed else None,
                },
            )
        if observation is None:
            return False
        conn.execute(
            """INSERT INTO memory_image_links(
            occurrence_id,observation_id,target_type,target_id,support_key,relation,evidence_revision)
            VALUES(?,?,?,?,?,?,?)""",
            (
                ref.id,
                observation,
                target.kind,
                target.identifier,
                key,
                edge.relation or "related",
                version,
            ),
        )
        return True
