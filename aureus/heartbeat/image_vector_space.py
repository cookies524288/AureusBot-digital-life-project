"""Bind completed image embeddings to compatible live Inbox originals.

Fingerprint fields and canonical serialization ported from MaiBot 1.4.8
src/A_memorix/core/image/fingerprints.py (AGPL-3.0). HostImageEmbedder
and ImageMemoryRuntime.ensure_embedding_space adapted to use completed
calls, opaque route identities and the existing Inbox. See THIRD_PARTY.md.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from hashlib import sha256
from heapq import heapify, heappush, heapreplace
from math import hypot, isclose, isfinite, sumprod
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.memory.bundle_image_vectors import installed_vectors
from aureus.memory.image_acquisition import verified_digests
from aureus.memory.image_occurrences import ImageWitness
from aureus.organs.embedding_organ import ImageEmbeddingRoute

from .image_memory_source import ImageMemorySource, position_binding
from .image_positions import binding_revision
from .inbox_queries import USER_VISIBLE_INBOX_MESSAGE
from .perception import MediaReference, Perception

if TYPE_CHECKING:
    from aureus.memory.image_search import VisualCandidates

_PAGE = 32
type Allows = Callable[[str, str], bool]
type Cancelled = Callable[[], bool]
type Routes = Callable[[], tuple[ImageEmbeddingRoute, ...]]


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(value: object) -> str:
    return sha256(_canonical(value).encode()).hexdigest()


def build_image_embedding_fingerprint(
    route: ImageEmbeddingRoute, dimension: int, preprocess_version: str, *, sticker: bool
) -> tuple[str, str]:
    """Keep modality and normalization explicit even for equal numerical vectors."""
    comparable = {
        "dimension": dimension,
        "modality": "sticker" if sticker else "image",
        "model": route.model.strip(),
        "normalization": "l2",
        "preprocess_version": preprocess_version.strip(),
        "provider": route.space.strip(),
        "version": 1,
        "request_protocol_hash": route.protocol,
    }
    return "sha256:" + _hash(comparable), _canonical(comparable)


@dataclass(frozen=True, slots=True)
class VectorInput:
    """The owner who prepared this request hashed the original before resizing."""

    digest: str
    route: ImageEmbeddingRoute
    attachment: MediaReference


@dataclass(frozen=True, slots=True)
class _Vector:
    identifier: int
    message: int
    file_id: str
    space: str
    encoded: str
    digest: str
    fingerprint: str
    metadata: str
    binding: str
    checksum: str

    def revision(self, other: _Vector) -> str:
        return f"{self.identifier}:{other.identifier}:{_hash((self.checksum, other.checksum))}"

    def intact(self) -> bool:
        return self.checksum == _hash(
            (
                self.identifier,
                self.message,
                self.file_id,
                self.space,
                self.encoded,
                self.digest,
                self.fingerprint,
                self.metadata,
                self.binding,
            )
        )

    def values(self) -> tuple[float, ...] | None:
        try:
            vector = json.loads(self.encoded)
            if (
                not isinstance(vector, list)
                or not vector
                or not all(type(v) in (int, float) for v in vector)
            ):
                return None
            values = tuple(float(v) for v in vector)
        except (ValueError, OverflowError, RecursionError):
            return None
        if not all(isfinite(v) for v in values) or not isclose(hypot(*values), 1, abs_tol=1e-6):
            return None
        return values


_SELECT = f"""SELECT v.id,v.message_id,v.attachment,v.space,v.vector,
               p.digest,p.fingerprint,p.metadata,p.binding,p.checksum
        FROM inbox_image_vector_meta p
        CROSS JOIN inbox_image_vectors v ON v.id=p.vector_id
        CROSS JOIN inbox_messages m ON m.id=v.message_id
        WHERE m.direction='incoming' AND {USER_VISIBLE_INBOX_MESSAGE} AND """


class InboxVectorSpace:
    """Read only prepared vectors. No provider call or file lookup is allowed."""

    def __init__(self, routes: Routes, side: int, threshold: float) -> None:
        self.routes = routes
        self.source: ImageMemorySource | None = None
        self._ordinary = f"vision/1:side={side}:threshold_mb={float(threshold)}:first_frame/1"

    def _signature(self, route: ImageEmbeddingRoute, size: int, sticker: bool) -> tuple[str, str]:
        return build_image_embedding_fingerprint(
            route, size, "original/first_frame/1" if sticker else self._ordinary, sticker=sticker
        )

    def compatible(self, metadata: str, dimension: int, sticker: bool) -> bool:
        """Import only a complete canonical signature from a currently available route."""
        return any(
            self._signature(route, dimension, sticker)[1] == metadata for route in self.routes()
        )

    def proof(
        self, metadata: dict[str, object], space: str, item: MediaReference, digest: str
    ) -> VectorInput | None:
        """Only the actual successful model route can certify a completed embedding."""
        for route in self.routes():
            identity = (route.space, route.model, route.protocol)
            if all(re.fullmatch(r"[0-9a-f]{64}", part) for part in identity) and identity == (
                space,
                metadata.get("image_model"),
                metadata.get("image_protocol"),
            ):
                return VectorInput(digest, route, item)
        return None

    def save(
        self,
        conn: Connection,
        identifier: int,
        message: int,
        file_id: str,
        space: str,
        encoded: str,
        size: int,
        source: Perception | None,
        proof: VectorInput | None,
    ) -> None:
        """Update provenance in the same transaction as the existing vector ID."""
        conn.execute("DELETE FROM inbox_image_vector_meta WHERE vector_id=?", (identifier,))
        if not source or not proof or proof.route not in self.routes():
            return
        item = proof.attachment
        if (
            proof.route.space != space
            or item.file_id != file_id
            or item.forward_sender
            or item not in source.attachments
            or any(other.file_id == file_id and other != item for other in source.attachments)
        ):
            return
        # A single legacy file ID can name several identical direct positions.
        # Never attribute a vector to ambiguous attachments or flattened forwards.
        binding = position_binding(binding_revision(source), file_id, None)
        fingerprint, metadata = self._signature(proof.route, size, item.is_emoji)
        checksum = _hash(
            (
                identifier,
                message,
                file_id,
                space,
                encoded,
                proof.digest,
                fingerprint,
                metadata,
                binding,
            )
        )
        conn.execute(
            "INSERT INTO inbox_image_vector_meta VALUES(?,?,?,?,?,?)",
            (identifier, proof.digest, fingerprint, metadata, binding, checksum),
        )

    @staticmethod
    def _matches(witness: ImageWitness, row: _Vector) -> bool:
        return bool(
            witness.location.family == "inbox"
            and witness.origin == "received"
            and row.message == int(witness.location.row_id)
            and witness.attachment_id == row.file_id
            and row.binding == witness.binding_revision
            and (not witness.digest or witness.digest == row.digest)
            and row.intact()
        )

    def _own(self, conn: Connection, witness: ImageWitness) -> tuple[_Vector | None, bool]:
        if not self.source or witness.origin != "received":
            return None, False
        row = conn.execute(
            """SELECT id FROM inbox_image_vectors WHERE message_id=? AND attachment=?""",
            (int(witness.location.row_id), witness.attachment_id),
        ).fetchone()
        if not row:
            return None, False
        data = conn.execute(_SELECT + "p.vector_id=?", (row[0],)).fetchone()
        if data and self._matches(witness, vector := _Vector(*data)):
            if not witness.digest:
                # Pending query inputs can gain a verified digest while waiting.
                # An authoritative receipt takes precedence over any vector proof.
                latest = self.source.recall_positions(conn, (vector.message,))
                current = next((w for w in latest if w.location == witness.location), None)
                if not current or not self._matches(current, vector):
                    return None, True
                if self.source.owns_occurrences:
                    known = verified_digests(conn, (current,)).get(current.location.key)
                    if known and known != vector.digest:
                        return None, True
            return vector, False
        return None, True

    def ready_digest(self, conn: Connection, witness: ImageWitness) -> str | None:
        """Read the original hash separately from current embedding availability."""
        if not self.source or not self.source.current(witness, "recall", connection=conn):
            return None
        own, _ = self._own(conn, witness)
        return own.digest if own else None

    def _values(
        self, row: _Vector, sticker: bool, routes: tuple[ImageEmbeddingRoute, ...]
    ) -> tuple[float, ...] | None:
        values = row.values()
        if not values or not any(
            row.space == route.space
            and self._signature(route, len(values), sticker) == (row.fingerprint, row.metadata)
            for route in routes
        ):
            return None
        return values

    def reusable(
        self, conn: Connection, witness: ImageWitness, allows: Allows
    ) -> tuple[tuple[float, ...], ImageEmbeddingRoute] | None:
        """Return a verified compatible vector only for an authorized local reconstruction."""
        if not witness.digest or not self.source or witness.origin != "received":
            return None
        routes = self.routes()
        own, _ = self._own(conn, witness)
        sticker = witness.kind == "sticker"
        if own and (values := self._values(own, sticker, routes)):
            return values, next(r for r in routes if self._values(own, sticker, (r,)))
        for row in self._stream(
            conn,
            digest=witness.digest,
            allows=allows,
            cancelled=lambda: False,
            include_imported=False,
        ):
            for route in routes:
                if values := self._values(row, sticker, (route,)):
                    return values, route
        return None

    def save_history(
        self,
        conn: Connection,
        witness: ImageWitness,
        source: Perception,
        values: tuple[float, ...],
        route: ImageEmbeddingRoute,
    ) -> bool:
        """Replace an incompatible vector in place, under the reviewed position's lease."""
        if (
            not witness.digest
            or witness.origin != "received"
            or route not in self.routes()
            or not isclose(hypot(*values), 1, abs_tol=1e-6)
        ):
            return False
        item = source.attachments[int(witness.location.path)]
        if item.file_id != witness.attachment_id or any(
            other.file_id == item.file_id and other != item for other in source.attachments
        ):
            return False
        existing, _ = self._own(conn, witness)
        if existing and self._values(existing, item.is_emoji, self.routes()):
            return True
        message = int(witness.location.row_id)
        encoded = json.dumps(values)
        identifier = conn.execute(
            """INSERT INTO inbox_image_vectors(message_id,attachment,space,vector)
            VALUES (?,?,?,?) ON CONFLICT(message_id,attachment) DO UPDATE SET
            space=excluded.space,vector=excluded.vector RETURNING id""",
            (message, item.file_id, route.space, encoded),
        ).fetchone()[0]
        proof = VectorInput(witness.digest, route, item)
        self.save(
            conn,
            identifier,
            message,
            item.file_id,
            route.space,
            encoded,
            len(values),
            source,
            proof,
        )
        conn.execute(
            "DELETE FROM inbox_image_retries WHERE message_id=? AND attachment=?",
            (message, item.file_id),
        )
        return True

    def _stream(
        self,
        conn: Connection,
        *,
        digest: str | None = None,
        fingerprint: str | None = None,
        allows: Allows,
        cancelled: Cancelled,
        include_imported: bool = True,
    ) -> Iterator[_Vector]:
        assert self.source
        lookup = "p.digest=?" if digest else "p.fingerprint=?"
        cursor = conn.execute(_SELECT + lookup, (digest or fingerprint,))
        while not cancelled() and (page := cursor.fetchmany(_PAGE)):
            yield from self._eligible(conn, [_Vector(*row) for row in page], allows, cancelled)
        if include_imported:
            yield from self._installed(
                conn, allows, cancelled, digest=digest, fingerprint=fingerprint
            )

    @staticmethod
    def _installed(
        conn: Connection,
        allows: Allows,
        cancelled: Cancelled,
        *,
        digest: str | None = None,
        fingerprint: str | None = None,
        rowid: int | None = None,
    ) -> Iterator[_Vector]:
        # The negative ID domain prevents a collision with Inbox vector IDs.
        for item in installed_vectors(
            conn,
            allows=allows,
            cancelled=cancelled,
            digest=digest,
            fingerprint=fingerprint,
            rowid=rowid,
        ):
            w = item.ref.witness
            fields = (
                -item.rowid,
                -item.ref.id,
                w.attachment_id,
                item.provider,
                _canonical(item.values),
                w.digest or "",
                item.fingerprint,
                item.metadata,
                _hash((w.generation_key, w.grant_revision, item.ref.revision)),
            )
            yield _Vector(*fields, _hash(fields))

    def _eligible(
        self, conn: Connection, page: Sequence[_Vector], allows: Allows, cancelled: Cancelled
    ) -> Iterator[_Vector]:
        assert self.source
        positions = self.source.recall_positions(conn, {r.message for r in page})
        assets = verified_digests(conn, positions)
        eligible = {
            (int(w.location.row_id), w.attachment_id, w.binding_revision, assets[w.location.key]): w
            for w in positions
            if w.origin == "received"
            and w.location.key in assets
            and (not w.digest or w.digest == assets[w.location.key])
            and allows(w.location.owner_key, w.visibility)
        }
        for row in page:
            if cancelled():
                return
            witness = eligible.get((row.message, row.file_id, row.binding, row.digest))
            if witness and self._matches(witness, row):
                yield row

    def visual_current(
        self,
        conn: Connection,
        witness: ImageWitness,
        digest: str,
        revision: str,
        allows: Allows,
    ) -> bool:
        """Check exactly the selected pair at dispatch, without repeating a nearest search."""
        if not (
            self.source
            and (routes := self.routes())
            and allows(witness.location.owner_key, witness.visibility)
            and self.source.current(witness, "recall", connection=conn)
            and re.fullmatch(r"-?[1-9][0-9]{0,18}:-?[1-9][0-9]{0,18}:[a-f0-9]{64}", revision)
        ):
            return False
        left, right, _ = revision.split(":")
        rows = {
            str(row[0]): _Vector(*row)
            for row in conn.execute(_SELECT + "p.vector_id IN (?,?)", (left, right))
        }
        for identifier in (left, right):
            if identifier.startswith("-") and -int(identifier) < 2**63:
                for entry in self._installed(conn, allows, lambda: False, rowid=-int(identifier)):
                    rows[identifier] = entry
        query, candidate = rows.get(left), rows.get(right)
        if (
            not query
            or not candidate
            or query.revision(candidate) != revision
            or candidate.digest != digest
            or query.digest == digest
            or query.fingerprint != candidate.fingerprint
            or not self._values(query, witness.kind == "sticker", routes)
        ):
            return False
        own, _ = self._own(conn, witness)
        if query.digest != (witness.digest or (own.digest if own else None)):
            return False
        required = (candidate,) if query == own else (query, candidate)
        inbox = tuple(item for item in required if item.identifier > 0)
        return not inbox or tuple(self._eligible(conn, inbox, allows, lambda: False)) == inbox

    def visual_candidates(
        self,
        conn: Connection,
        witness: ImageWitness,
        limit: int,
        threshold: float,
        eligible: Callable[[str, float], bool],
        cancelled: Cancelled,
        allows: Allows,
    ) -> VisualCandidates:
        """Bound RAM to one page and a heap of eligible distinct digests."""
        from aureus.memory.image_search import VisualCandidates

        if cancelled():
            return VisualCandidates("cancelled")
        if not self.source or not (routes := self.routes()):
            return VisualCandidates("unavailable")
        if not allows(witness.location.owner_key, witness.visibility) or not self.source.current(
            witness, "recall", connection=conn
        ):
            return VisualCandidates("stale")
        sticker = witness.kind == "sticker"
        own, stale = self._own(conn, witness)
        query = self._values(own, sticker, routes) if own else None
        digest = witness.digest or (own.digest if own else None)
        if not query and digest:
            stale = stale or own is not None
            for alternative in self._stream(
                conn, digest=digest, allows=allows, cancelled=cancelled
            ):
                if query := self._values(alternative, sticker, routes):
                    own = alternative
                    break
                stale = True
        if cancelled():
            return VisualCandidates("cancelled")
        if not query or not own:
            return VisualCandidates("stale" if stale else "unavailable")
        best: list[tuple[float, str, str]] = []
        scanned = 0
        if limit <= 0 or not isfinite(threshold):
            return VisualCandidates("ready")
        for candidate in self._stream(
            conn, fingerprint=own.fingerprint, allows=allows, cancelled=cancelled
        ):
            scanned += 1
            if candidate.digest == digest or not (
                values := self._values(candidate, sticker, routes)
            ):
                continue
            score = min(1.0, sumprod(query, values))
            pair = (score, candidate.digest)
            if score < threshold or (len(best) == limit and pair <= best[0][:2]):
                continue
            previous = next((i for i, p in enumerate(best) if p[1] == candidate.digest), None)
            if previous is not None and best[previous][:2] >= pair:
                continue
            if not eligible(candidate.digest, score):
                continue
            entry = (*pair, own.revision(candidate))
            if previous is not None:
                best[previous] = entry
                heapify(best)
            elif len(best) < limit:
                heappush(best, entry)
            else:
                heapreplace(best, entry)
        if cancelled():
            return VisualCandidates("cancelled", scanned=scanned)
        if routes != self.routes() or not self.source.current(witness, "recall", connection=conn):
            return VisualCandidates("stale", scanned=scanned)
        best.sort(reverse=True)
        return VisualCandidates(
            "ready",
            tuple((key, score) for score, key, _ in best),
            scanned,
            len(best),
            tuple(version for _, _, version in best),
        )
