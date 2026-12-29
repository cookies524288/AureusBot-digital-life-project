"""Acquire authorized positions on the shared writer without loading a backlog (D525).

Adapted from MaiBot 1.4.8, src/services/memory_flow_service.py,
ImageMemoryWritebackService (GPL-3.0) and A_Memorix 2.0.0,
core/image/runtime.py, process_jobs_once (AGPL-3.0). See THIRD_PARTY.md.
"""

import asyncio
from collections import Counter
from dataclasses import replace
from datetime import datetime
from functools import partial
from sqlite3 import Connection
from threading import Event

from aureus.common import Clock, MemoryConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.write_queue import WritePriority
from aureus.memory import image_work
from aureus.memory.image_acquisition import forward_eligible
from aureus.memory.image_compensation import needs_proposal
from aureus.memory.image_links import publish_action, reconcile_links
from aureus.memory.image_observations import (
    invalidate_caption,
    observe_action,
    observe_current_catalogue,
)
from aureus.memory.image_occurrences import (
    ImageWitness,
    OccurrenceRef,
    image_cutover,
    image_excluded,
    record_occurrence,
)
from aureus.memory.image_targets import LinkAccess
from aureus.memory.image_work import (
    Claim,
    Outcome,
    caption_generation,
    load_acquisition,
    observe_caption,
)

from .image_memory_source import ImageMemorySource
from .image_positions import binding_revision, pending_forward
from .inbox_media_archive import InboxMediaArchive
from .inbox_notes import OBSERVED_CAPTIONS, InboxImageNote
from .inbox_queries import InboxMessage
from .memory_summary_source import PlatformSummarySource, platform_material


class ImageMemoryWork:
    """Publish small local batches only. D516 independently schedules paid proposals."""

    def __init__(
        self,
        source: ImageMemorySource,
        config: MemoryConfig,
        clock: Clock,
        summary: PlatformSummarySource | None = None,
    ) -> None:
        self.source = source
        self.summary = summary
        self.config = config
        self.clock = clock
        self._pending = Event()
        self._check_at = clock.now()

    def attach(self, archive: InboxMediaArchive | None = None) -> None:
        """Subscribe before live producers start, independently of any embedding model."""
        self.source.store.on_image_message = self.on_message
        self.source.owns_occurrences = True
        self.source.store.on_image_note = self.on_note
        if self.summary:
            self.summary.index.image_learning = self.learning
        if archive is not None:
            archive.on_archive = self.on_archive

    @property
    def enabled(self) -> bool:
        """The master and acquisition switches both gate all local writes."""
        return self.config.enabled and self.config.image_write_enabled

    def _accepts(self, witness: ImageWitness) -> bool:
        return (
            self.enabled
            and (witness.origin != "sent" or self.config.image_self_enabled)
            and (witness.kind != "sticker" or self.config.image_stickers_enabled)
            and (witness.origin != "forward" or self.config.image_forwards_enabled)
        )

    def on_message(self, conn: Connection, row: InboxMessage, first_new: int | None) -> None:
        """Record only pointers in the transaction that inserted this message or expansion."""
        key = row.conversation
        if not self.enabled or not self.source.can_acquire(conn, row):
            return
        if row.id <= image_cutover(conn):
            return
        if self.config.image_forwards_enabled and row.perception.has_shared_content:
            if not forward_eligible(
                conn,
                row.id,
                key.language_scope_key(),
                binding_revision(row.perception),
                self.source.grant_revision(conn, key),
                first=first_new is None,
                pending=pending_forward(row.perception),
            ):
                return
        elif first_new is not None:
            return
        now = self.clock.now()
        for witness in self.source.capture_many([row], connection=conn):
            if first_new is not None and int(witness.location.path) < first_new:
                continue
            if self._accepts(witness) and not image_excluded(conn, witness):
                image_work.enqueue(conn, witness.grant_revision, witness, "acquire", now)
                self._pending.set()

    def _authorized(
        self, conn: Connection, witness: ImageWitness, *, completed: bool = False
    ) -> bool:
        if not self._accepts(witness) or image_excluded(conn, witness):
            return False
        start = load_acquisition(conn, witness)
        return bool(
            start
            and start.generation == witness.grant_revision
            and (not completed or start.state == "done")
            and replace(witness, digest=start.witness.digest) == start.witness
            and (start.witness.digest is None or start.witness.digest == witness.digest)
        )

    def learning(self, conn: Connection, witness: ImageWitness) -> bool:
        """Recheck the grant at receipt and at publication, even across restarts."""
        return self._authorized(conn, witness) and self.source.current(
            witness, "learning", connection=conn
        )

    def on_archive(self, conn: Connection, row: InboxMessage, positions: list[int]) -> None:
        """Resolve previously pending encounters when their owner publishes bytes."""
        if not self.enabled or not self.source.learns(row.conversation):
            return
        selected = set(positions)
        for witness in self.source.capture_many([row], connection=conn):
            if (
                int(witness.location.path) in selected
                and witness.digest
                and self._authorized(conn, witness, completed=True)
            ):
                image_work.enqueue(conn, witness.digest, witness, "resolve", self.clock.now())
                self._pending.set()

    def on_note(
        self,
        conn: Connection,
        identifier: int,
        position: int,
        note: InboxImageNote,
        digest: str | None,
    ) -> None:
        """B1/B2 already checked the source, target and expected note on this connection."""
        if not self.enabled or (note.source not in OBSERVED_CAPTIONS and not note.exact_emoji):
            return
        row = self.source.store.get_messages_by_ids([identifier], connection=conn).get(identifier)
        if not row:
            return
        witness = self.source.capture(row, position, "attachment", connection=conn)
        if witness is None or not self._authorized(conn, witness):
            return
        now = self.clock.now()
        supplied = bool(digest and not witness.digest)
        if note.exact_emoji:
            if not witness.digest:
                return
            generation = witness.digest
        else:
            generation = caption_generation(note.value, note.source)
            invalidate_caption(conn, witness, generation)
            if not self.config.image_local_compensation_enabled:
                return
            if digest and not witness.digest:
                witness = replace(witness, digest=digest)
            observe_caption(
                conn,
                None,
                witness,
                note.value,
                note.source,
                generation,
                now,
                compensation_limit=self._limit(conn, row, witness),
            )
        if not supplied and not self._authorized(conn, witness, completed=True):
            return
        image_work.enqueue(conn, generation, witness, "resolve", now)
        self._pending.set()

    def _limit(self, conn: Connection, row: InboxMessage, witness: ImageWitness) -> int | None:
        config = self.config
        if (
            witness.origin != "received"
            or not config.consolidation_enabled
            or not config.consolidation_extract_enabled
            or not platform_material(row).can_be_evidence
            or not needs_proposal(conn, witness)
        ):
            return None
        return config.consolidation_attempt_limit if config.image_paid_compensation_enabled else 0

    def _publish(self, conn: Connection, item: Claim, now: datetime) -> Outcome:
        old = item.witness
        row = self.source.store.get_messages_by_ids(
            [int(old.location.row_id)], connection=conn, include_catalog_notes=True
        ).get(int(old.location.row_id))
        if row is None or not image_work.current(conn, item, now):
            return Outcome("stale", "source_changed")
        position = int(old.location.path)
        witness = self.source.capture(
            row, position, "segment" if old.origin == "sent" else "attachment", connection=conn
        )
        if (
            witness is None
            or not self._authorized(conn, witness)
            or replace(witness, digest=old.digest) != old
            or (old.digest and witness.digest and old.digest != witness.digest)
        ):
            return Outcome("stale", "source_changed")
        if old.digest and not witness.digest and old.kind == "image":
            # A verified B1 result can arrive when archiving is disabled.
            if not image_work.pending_caption(conn, witness, item.generation):
                return Outcome("stale", "observation_changed")
            witness = old
        ref = record_occurrence(conn, witness, now)
        if ref.state not in ("pending", "active"):
            return Outcome("stale", "occurrence_changed")
        if witness.origin == "sent":
            if observation := observe_action(conn, ref, now):
                publish_action(conn, ref, observation)
        elif self.summary and (
            item.stage == "acquire" or self.config.image_local_compensation_enabled
        ):
            access = LinkAccess(
                self.summary.allows_scope, self.summary.check_evidence, self.learning, now
            )
            reconcile_links(conn, ref, access, self.summary.messages_for_image)
        if witness.kind == "sticker" and self.source.emoji_store:
            observe_current_catalogue(conn, ref, now)
        elif witness.origin != "sent" and witness.digest:
            self._join_caption(conn, row, ref, now)
        return Outcome("done")

    def _join_caption(
        self, conn: Connection, row: InboxMessage, ref: OccurrenceRef, now: datetime
    ) -> None:
        position = int(ref.witness.location.path)
        note = row.attachment_notes[position]
        if (
            ref.state != "active"
            or not self.config.image_local_compensation_enabled
            or not note
            or note.source not in OBSERVED_CAPTIONS
        ):
            return
        generation = caption_generation(note.value, note.source)
        if not image_work.pending_caption(conn, ref.witness, generation):
            return
        observe_caption(
            conn,
            ref,
            ref.witness,
            note.value,
            note.source,
            generation,
            now,
            compensation_limit=self._limit(conn, row, ref.witness),
        )

    def process(self, conn: Connection) -> int:
        """Claim and settle at most four local items on the same writer, in due order."""
        if not self.enabled:
            return 0
        now = self.clock.now()
        due = [
            item
            for stage in ("acquire", "resolve")
            for item in image_work.peek(conn, now, stage=stage)
        ]
        first = sorted(due, key=lambda item: (item.due_at, item.id))[: image_work.SLICE]
        sizes = Counter(item.stage for item in first)
        claims = [
            item
            for stage, size in sizes.items()
            for item in image_work.claim(conn, now, size, stage=stage)
        ]
        for item in sorted(claims, key=lambda item: (item.due_at, item.id)):
            conn.execute("SAVEPOINT image_publish")
            outcome = self._publish(conn, item, self.clock.now())
            final = image_work.settle(conn, item, outcome, self.clock.now())
            if final.reason == "lease_changed":
                conn.execute("ROLLBACK TO image_publish")
            conn.execute("RELEASE image_publish")
        return len(first)

    def due(self) -> bool:
        """Keep only a wake bit in memory. Revisit outstanding leases after a restart."""
        return self.enabled and (self._pending.is_set() or self.clock.now() >= self._check_at)

    async def run_slice(self) -> int:
        """Drain a submitted writer receipt even if foreground cancellation wins."""
        self._pending.clear()
        self._check_at = self.clock.now() + image_work.LEASE
        submit = partial(
            self.source.store.run_queued_write,
            "memory.image_acquire",
            self.process,
            priority=WritePriority.BACKGROUND,
        )
        try:
            count = await wait_for_cleanup(asyncio.create_task(asyncio.to_thread(submit)))
        except asyncio.CancelledError:
            self._pending.set()
            raise
        if count == image_work.SLICE:
            self._pending.set()
        return count
