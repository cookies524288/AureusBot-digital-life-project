"""Process one reviewed image at a time and fence every dispatch and publication."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.memory import image_history as history
from aureus.memory import image_work
from aureus.memory.image_compensation import needs_proposal
from aureus.memory.image_history import Position
from aureus.memory.image_links import publish_action, reconcile_links
from aureus.memory.image_observations import observe_action, observe_current_catalogue
from aureus.memory.image_occurrences import (
    ImageExcludedError,
    ImageWitness,
    OccurrenceRef,
    StaleOccurrenceError,
    get_occurrence,
    record_occurrence,
)
from aureus.memory.image_targets import LinkAccess
from aureus.memory.image_work import Claim, Outcome, caption_generation
from aureus.memory.summary_work import StaleWorkError

from .image_history_media import Recognition, Vector
from .image_history_review import note_for, proof
from .inbox_notes import OBSERVED_CAPTIONS
from .inbox_queries import InboxMessage

if TYPE_CHECKING:
    from .image_history import ImageHistory


def _row(service: ImageHistory, conn: Connection, witness: ImageWitness) -> InboxMessage | None:
    if witness.location.family != "inbox":
        return None
    identifier = int(witness.location.row_id)
    return service.store.get_messages_by_ids(
        [identifier], connection=conn, include_catalog_notes=True
    ).get(identifier)


def _current(
    service: ImageHistory, conn: Connection, item: Claim, row: InboxMessage | None
) -> bool:
    witness = item.witness
    return bool(
        item.job_key
        and history.authorized(conn, item.job_key, service.review.generation)
        and image_work.current(conn, item, service.clock.now())
        and service.worker._accepts(witness)
        and service.worker.source.current(witness, "learning", connection=conn)
        and proof(conn, witness, row)[0] == Position.from_work(item).proof
    )


def relate(
    service: ImageHistory, conn: Connection, ref: OccurrenceRef, witness: ImageWitness
) -> None:
    """Match only the reviewed original against surviving V2 supports and episodes."""
    source = service.worker.summary
    if not source:
        return

    def allowed(database: Connection, stored: ImageWitness) -> bool:
        return (
            stored.generation_key == witness.generation_key
            and stored.digest == witness.digest
            and service.worker.source.current(witness, "learning", connection=database)
        )

    access = LinkAccess(source.allows_scope, source.check_evidence, allowed, service.clock.now())
    reconcile_links(conn, ref, access, source.messages_for_image)


def _local(
    service: ImageHistory, conn: Connection, item: Claim, row: InboxMessage | None
) -> OccurrenceRef:
    witness = item.witness
    now = service.clock.now()
    ref = record_occurrence(conn, witness, now)
    if ref.state != "active" or ref.witness.digest != witness.digest:
        raise StaleOccurrenceError("图片来源已过期")
    if witness.origin == "sent":
        if identifier := observe_action(conn, ref, now):
            publish_action(conn, ref, identifier)
    elif witness.origin == "received":
        relate(service, conn, ref, witness)
    if witness.kind == "sticker" and service.worker.source.emoji_store:
        observe_current_catalogue(conn, ref, now)
    if (
        witness.kind == "image"
        and service.worker.config.image_local_compensation_enabled
        and (note := note_for(row, witness))
        and note.source in OBSERVED_CAPTIONS
        and not history.observation_version(conn, ref.id)[1]
    ):
        image_work.observe_caption(
            conn,
            ref,
            witness,
            note.value,
            note.source,
            caption_generation(note.value, note.source),
            now,
            job_key=item.job_key,
        )
    return ref


def _next(
    service: ImageHistory,
    conn: Connection,
    item: Claim,
    row: InboxMessage | None,
    ref: OccurrenceRef,
) -> None:
    assert item.job_key
    limits = history.limits(conn, item.job_key)
    witness = item.witness
    position = Position.from_work(item)
    frozen, locked = proof(conn, witness, row)
    position = replace(position, proof=frozen)
    if position.vector and item.stage == "local" and limits.vector:
        stage = "vector"
        generation = position.encode()
        limit = limits.vector
    elif position.recognition and item.stage != "recognition" and limits.recognition and not locked:
        stage = "recognition"
        generation = position.encode()
        limit = limits.recognition
    elif (
        position.summary
        and limits.summary
        and not locked
        and (note := note_for(row, witness))
        and note.source in OBSERVED_CAPTIONS
        and needs_proposal(conn, witness, historical=True)
    ):
        stage = "compensate"
        generation = caption_generation(note.value, note.source)
        limit = limits.summary
    else:
        return
    work = image_work.enqueue(
        conn,
        generation,
        witness,
        stage,
        service.clock.now(),
        ref=ref,
        purpose="history",
        job_key=item.job_key,
        attempt_limit=min(limit, service.worker.config.consolidation_attempt_limit),
    )
    history.bind(conn, work)


def _finish(
    service: ImageHistory, conn: Connection, item: Claim, result: Vector | Recognition | Outcome
) -> None:
    assert item.job_key
    row = _row(service, conn, item.witness)
    now = service.clock.now()
    if not _current(service, conn, item, row):
        result = Outcome("stale", "source_changed")
    elif not isinstance(result, Outcome) and not service.idle():
        result = Outcome("deferred", "cancelled")
    conn.execute("SAVEPOINT publish_image_history")
    try:
        outcome = Outcome("done")
        if isinstance(result, Outcome) and result.state != "done":
            outcome = result
        else:
            if isinstance(result, Outcome):
                ref = _local(service, conn, item, row)
            else:
                if not row or not service.media.save(conn, item.witness, row, result):
                    raise StaleWorkError("图片历史输入已变化")
                assert item.occurrence_id
                ref = get_occurrence(conn, item.occurrence_id)
                if not ref:
                    raise StaleWorkError("图片历史来源已移除")
                if isinstance(result, Recognition):
                    row = _row(service, conn, item.witness)
                    note = result.note
                    image_work.observe_caption(
                        conn,
                        ref,
                        item.witness,
                        note.value,
                        note.source,
                        caption_generation(note.value, note.source),
                        now,
                        job_key=item.job_key,
                    )
            _next(service, conn, item, row, ref)
        final = image_work.settle(conn, item, outcome, service.clock.now())
        if outcome.state == "done" and final.state != "done":
            conn.execute("ROLLBACK TO publish_image_history")
            image_work.settle(conn, item, Outcome("stale", "source_changed"), service.clock.now())
    except (StaleWorkError, ImageExcludedError, StaleOccurrenceError):
        conn.execute("ROLLBACK TO publish_image_history")
        image_work.settle(conn, item, Outcome("stale", "source_changed"), service.clock.now())
    finally:
        conn.execute("RELEASE publish_image_history")
    history.synchronize(conn, item.job_key, now)


def _take(service: ImageHistory, conn: Connection) -> tuple[int, Claim | None, InboxMessage | None]:
    now = service.clock.now()
    processed = 0
    for _ in range(image_work.SLICE):
        ready = history.ready(conn, now)
        if not ready:
            for key in tuple(history.running(conn)):
                history.synchronize(conn, key, now)
            break
        key, stage = ready
        claims = image_work.claim(conn, now, 1, stage=stage, job_key=key)
        processed += 1
        if not claims:
            history.synchronize(conn, key, now)
            continue
        item = claims[0]
        if item.stage == "local":
            _finish(service, conn, item, Outcome("done"))
            continue
        row = _row(service, conn, item.witness)
        if row and _current(service, conn, item, row):
            return processed, item, row
        _finish(service, conn, item, Outcome("stale", "source_changed"))
    return processed, None, None


async def run_slice(service: ImageHistory) -> tuple[int, bool]:
    """Only local work holds a writer. Model calls run outside every SQLite transaction."""
    if not service.idle():
        return 0, True
    count, item, row = await service.update(lambda conn: _take(service, conn))
    if not item or not row:
        return count, count > 0

    async def debit(claim: Claim) -> Outcome | None:
        def admit(conn: Connection) -> Outcome | None:
            now = service.clock.now()
            if not service.idle():
                return Outcome("deferred", "cancelled")
            if not _current(service, conn, claim, _row(service, conn, claim.witness)):
                return Outcome("stale", "source_changed")
            if not image_work.renew(conn, claim, now):
                return Outcome("stale", "lease_changed")
            if not history.charge(
                conn, (claim,), now, service.worker.config.consolidation_attempt_limit
            ):
                return Outcome("failed", "attempt_limit")
            return None

        return await service.update(admit)

    try:
        result = await service.media.process(item, row, debit)
    except asyncio.CancelledError:
        await service.update(
            lambda conn: _finish(service, conn, item, Outcome("deferred", "cancelled"))
        )
        raise
    await service.update(lambda conn: _finish(service, conn, item, result))
    return count, True
