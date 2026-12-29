"""Read fixed historical Inbox pages and count independently authorized positions.

Adapted from MaiBot 1.4.8, src/webui/routers/memory.py,
backfill_image_memories (GPL-3.0). See THIRD_PARTY.md.
"""

from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from itertools import islice
from sqlite3 import Connection
from uuid import uuid4

from aureus.memory import image_history as history
from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.image_compensation import needs_proposal
from aureus.memory.image_history import (
    PAGE_SIZE,
    ImageHistoryPreview,
    ImageHistoryRequest,
    ImageLimits,
    ImagePlan,
    Position,
)
from aureus.memory.image_occurrences import ImageWitness, image_excluded, occurrence_at
from aureus.memory.image_work import caption_generation
from aureus.memory.summary_protocol import designated_image_paths

from .image_compensation import enabled
from .image_history_media import HistoryMedia
from .image_memory_work import ImageMemoryWork
from .image_positions import image_positions
from .inbox_notes import OBSERVED_CAPTIONS, InboxImageNote
from .inbox_queries import InboxMessage
from .memory_summary_source import platform_material


def note_for(row: InboxMessage | None, witness: ImageWitness) -> InboxImageNote | None:
    """Read only a note bound to this exact attachment."""
    if row and witness.location.position_kind == "attachment":
        return row.attachment_notes[int(witness.location.path)]
    return None


def proof(conn: Connection, witness: ImageWitness, row: InboxMessage | None) -> tuple[str, bool]:
    """Seal the note, original and correction revisions between stages."""
    ref = occurrence_at(conn, witness.location)
    version, locked = history.observation_version(conn, ref.id) if ref else ("", False)
    note = note_for(row, witness)
    value = (
        ref.id if ref else None,
        ref.revision if ref else None,
        version,
        caption_generation(note.value, note.source) if note else None,
    )
    return sha256(str(value).encode()).hexdigest(), locked


class HistoryReview:
    """Reuse V2 selection and C2 identity, without charging or inserting a receipt."""

    def __init__(self, worker: ImageMemoryWork, media: HistoryMedia) -> None:
        self.worker = worker
        self.media = media
        self.source = worker.source

    def generation(self, tier: int) -> str:
        """Separate producer, policy and processing generations from source revisions."""
        config = self.worker.config
        return sha256(
            str(
                (
                    "image-history/1",
                    self.worker.enabled,
                    config.image_stickers_enabled,
                    config.image_self_enabled,
                    config.image_forwards_enabled,
                    config.image_local_compensation_enabled,
                    config.consolidation_attempt_limit if tier >= 2 else None,
                    enabled(config) if tier >= 3 else None,
                    config.semantic_deduplication_enabled if tier >= 3 else None,
                    config.auto_correction_enabled if tier >= 3 else None,
                    self.media.version(tier),
                )
            ).encode()
        ).hexdigest()

    def _inputs(
        self,
        conn: Connection,
        request: ImageHistoryRequest,
        allows: ScopeCheck,
        through: int,
        counts: Counter[str],
    ) -> Iterator[tuple[ImageWitness, InboxMessage | None]]:
        selected = request.selection
        if request.owner:
            for item in history.imported(conn, request.owner, through):
                if (
                    item.kind in request.kinds
                    and allows((request.owner, item.visibility))
                    and (
                        not selected.since
                        or (item.observed_at and item.observed_at >= selected.since)
                    )
                    and (
                        not selected.before
                        or (item.observed_at and item.observed_at < selected.before)
                    )
                    and self.source.current(item, "learning", connection=conn)
                ):
                    yield item, None
            return
        queries = self.source.store.summary_queries
        if selected.scope and not allows(selected.scope):
            raise KeyError("图片历史范围不存在")
        for key, visibility in queries.summary_scopes(connection=conn, through=through):
            scope = key.language_scope_key(), visibility
            if (
                (selected.scope and selected.scope != scope)
                or not allows(scope)
                or not self.source.allows(key)
                or not self.source.learns(key)
            ):
                continue
            after = 0
            while page := tuple(
                islice(queries.summary_sequences(conn, key, visibility, after, through), PAGE_SIZE)
            ):
                after = page[-1]
                rows = self.source.store.get_messages_by_ids(
                    page, connection=conn, include_catalog_notes=True
                )
                chunk: list[InboxMessage] = []
                for identifier in page:
                    row = rows.get(identifier)
                    if not row or not self.source.can_acquire(conn, row):
                        continue
                    if selected.mode == "priority" or selected.person_id is not None:
                        if not self.worker.summary or not self.worker.summary.history._selected(
                            conn, selected, scope, platform_material(row)
                        ):
                            continue
                    elif (selected.since and row.timestamp < selected.since) or (
                        selected.before and row.timestamp >= selected.before
                    ):
                        continue
                    chunk.append(row)
                positions = self.source.capture_many(chunk, connection=conn)
                bound = {(int(w.location.row_id), int(w.location.path)): w for w in positions}
                for row in chunk:
                    for slot in image_positions(row):
                        witness = bound.get((row.id, slot.position))
                        if not witness:
                            # Never reconstruct a send from a display placeholder.
                            sticker = (
                                slot.kind == "attachment"
                                and row.perception.attachments[slot.position].is_emoji
                            )
                            if ("sticker" if sticker else "image") in request.kinds:
                                counts["unresolved"] += 1
                        elif witness.kind in request.kinds:
                            yield witness, row

    def _position(
        self,
        conn: Connection,
        request: ImageHistoryRequest,
        witness: ImageWitness,
        row: InboxMessage | None,
        counts: Counter[str],
        assets: set[str],
        vectors: set[tuple[str, str]],
    ) -> Position | None:
        if not self.worker._accepts(witness):
            counts["disallowed"] += 1
            return None
        ref = occurrence_at(conn, witness.location)
        if image_excluded(conn, witness) or (ref and ref.state == "disabled"):
            counts["excluded"] += 1
            return None
        if ref and ref.witness.generation_key == witness.generation_key:
            counts["processed"] += 1
            if not witness.digest and ref.witness.digest:
                witness = replace(witness, digest=ref.witness.digest)
            if ref.witness.digest and ref.witness.digest != witness.digest:
                counts["stale"] += 1
                return None
        elif ref:
            counts["stale"] += 1
        if not witness.digest:
            counts["unresolved"] += 1
            return None
        counts["duplicate"] += int(witness.digest in assets)
        assets.add(witness.digest)
        try:
            readable = self.source.original(witness) is not None
        except OSError:
            readable = False
        counts["unavailable"] += int(not readable)
        frozen, locked = proof(conn, witness, row)
        note = note_for(row, witness)
        observed = bool(note and note.source in OBSERVED_CAPTIONS)
        counts["reused"] += int(observed and not locked)
        if request.tier >= 2:
            if witness.origin != "received":
                counts["blocked_vector_owner"] += 1
            elif not readable:
                counts["blocked_vector_original"] += 1
            elif not self.media.index or not self.media.routes("image_embedding"):
                counts["blocked_vector_route"] += 1
        vector = bool(
            request.tier >= 2
            and witness.origin == "received"
            and readable
            and self.media.index
            and self.media.routes("image_embedding")
        )
        if vector:
            key = (witness.digest, witness.kind)
            if key in vectors or self.media.reusable(conn, witness):
                counts["reused"] += 1
            else:
                counts["vector"] += 1
            vectors.add(key)
        ordinary = (
            request.tier >= 3
            and not locked
            and witness.kind == "image"
            and witness.origin == "received"
            and self.worker.config.image_local_compensation_enabled
        )
        if request.tier >= 3:
            if witness.origin != "received" or witness.kind != "image":
                counts["blocked_recognition_owner"] += 1
            elif locked:
                counts["blocked_recognition_locked"] += 1
            elif note and not observed:
                counts["blocked_recognition_legacy"] += 1
            elif not note:
                if not readable:
                    counts["blocked_recognition_original"] += 1
                elif not ordinary or not self.media.vision.background_descriptions:
                    counts["blocked_recognition_disabled"] += 1
                elif not self.media.routes("vlm"):
                    counts["blocked_recognition_route"] += 1
        recognition = bool(
            ordinary
            and readable
            and note is None
            and self.media.vision.background_descriptions
            and self.media.routes("vlm")
        )
        if recognition:
            if self.media.exact(witness):
                counts["reused"] += 1
            else:
                counts["recognition"] += 1
        summary = False
        if ordinary and row and (observed or (recognition and request.limits.recognition)):
            material = platform_material(row)
            if material.can_be_evidence and witness.location.path in designated_image_paths(
                material
            ):
                if not self.worker.summary or not enabled(self.worker.config):
                    counts["blocked_summary_disabled"] += 1
                elif not self.media.routes("summarizer"):
                    counts["blocked_summary_route"] += 1
                elif needs_proposal(conn, witness, historical=True):
                    summary = True
                    counts["summary"] += 1
        return Position(witness, frozen, vector, recognition, summary)

    def review(
        self,
        request: ImageHistoryRequest,
        allows: ScopeCheck,
        *,
        previous: ImagePlan | None = None,
        stage: Callable[[int, Sequence[Position]], None] | None = None,
    ) -> ImagePlan:
        """Read fixed pages and optionally stage their checked pointers off-loop."""
        if not self.worker.enabled:
            raise ValueError("图片记忆写入未启用")
        generation = self.generation(request.tier)
        counts: Counter[str] = Counter()
        assets: set[str] = set()
        vectors: set[tuple[str, str]] = set()
        digest = sha256()
        page: list[Position] = []
        with self.source.store.read_connection() as conn:
            conn.execute("BEGIN")
            if previous:
                through = previous.through
            elif request.owner:
                through = history.import_bound(conn, request.owner)
            else:
                through = conn.execute("SELECT coalesce(max(id),0) FROM inbox_messages").fetchone()[
                    0
                ]
            for witness, row in self._inputs(conn, request, allows, through, counts):
                result = self._position(conn, request, witness, row, counts, assets, vectors)
                if not result:
                    continue
                digest.update(result.witness.encode().encode())
                digest.update(result.encode().encode())
                counts["eligible"] += 1
                if stage:
                    page.append(result)
                    if len(page) >= PAGE_SIZE:
                        # A rollback-journal Inbox cannot commit with this reader open.
                        conn.execute("COMMIT")
                        stage(counts["eligible"] - len(page), page)
                        conn.execute("BEGIN")
                        page = []
        if stage and page:
            stage(counts["eligible"] - len(page), page)
        requests = ImageLimits(counts["vector"], counts["recognition"], counts["summary"])
        paid = False
        for name in ("vector", "recognition", "summary"):
            ceiling = getattr(request.limits, name)
            if counts[name] > ceiling:
                counts[f"blocked_{name}_limit"] += counts[name] - ceiling
            paid |= counts[name] > 0 and ceiling > 0
        preview = ImageHistoryPreview(
            previous.preview.reference if previous else uuid4().hex,
            request.tier,
            counts["eligible"],
            counts["processed"],
            counts["unresolved"],
            counts["unavailable"],
            counts["disallowed"],
            counts["duplicate"],
            counts["stale"],
            counts["excluded"],
            len(assets),
            counts["reused"],
            requests,
            request.limits,
            None if paid else 0,
            {
                key.removeprefix("blocked_"): value
                for key, value in counts.items()
                if key.startswith("blocked_")
            },
        )
        expires = previous.expires if previous else self.worker.clock.now() + timedelta(minutes=10)
        return ImagePlan(request, preview, digest.hexdigest(), through, generation, expires)
