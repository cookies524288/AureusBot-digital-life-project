"""Publish image observations and their contentless text index in the same transaction.

Adapted from A_Memorix 2.0.0, core/storage/metadata_image.py,
add_image_observation and list_image_observations (AGPL-3.0). Preserve
replaced generations, separate original references from owned text and
invalidate only edges depending on a replaced observation. See THIRD_PARTY.md.
"""

import json
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection
from typing import Literal

from aureus.memory.emoji_recognition_store import visible_catalogue_version
from aureus.memory.image_occurrences import (
    ImageWitness,
    OccurrenceRef,
    StaleOccurrenceError,
    get_occurrence,
    image_excluded,
    occurrence_at,
)
from aureus.memory.token_index import bigrams

type ObservationKind = Literal[
    "model_description",
    "user_statement",
    "correction",
    "manual",
    "self_action",
    "catalogue",
    "imported",
]


def drop_observation_tokens(conn: Connection, identifier: int) -> None:
    """Remove all searchable terms for one observation, leaving the owner intact."""
    if not conn.in_transaction:
        raise RuntimeError("图片观察投影必须在写入事务内更新")
    conn.execute("DELETE FROM memory_image_fts WHERE rowid=?", (identifier,))


def refresh_observation(conn: Connection, identifier: int) -> None:
    """Index active owned text only, never a copy of speech or catalogue content."""
    drop_observation_tokens(conn, identifier)
    row = conn.execute(
        """SELECT v.text FROM memory_image_observations v
           JOIN memory_image_occurrences o ON o.id=v.occurrence_id
           WHERE v.id=? AND v.state='active' AND v.superseded_by IS NULL
             AND v.text IS NOT NULL AND o.state='active'""",
        (identifier,),
    ).fetchone()
    if row and (terms := bigrams(row[0])):
        conn.execute("INSERT INTO memory_image_fts(rowid,terms) VALUES(?,?)", (identifier, terms))


def add_observation(
    conn: Connection,
    ref: OccurrenceRef,
    kind: ObservationKind,
    confirmation: str,
    owner_ref: str,
    owner_revision: str,
    now: datetime,
    *,
    text: str | None = None,
    content_digest: str | None = None,
    evidence: dict[str, object] | None = None,
    observed_at: datetime | None = None,
) -> int | None:
    """Return a new ID only. Duplicate input cannot revive a corrected or disabled row."""
    if not conn.in_transaction:
        raise RuntimeError("图片观察必须在写入事务内更新")
    if (
        ref.state not in ("active", "pending")
        or get_occurrence(conn, ref.id) != ref
        or image_excluded(conn, ref.witness)
    ):
        raise StaleOccurrenceError("图片记录已变化")
    if text is not None:
        text = text.strip()
        content_digest = sha256(text.encode()).hexdigest()
    if not content_digest or text == "":
        raise ValueError("缺少图片观察内容或依据")
    event = observed_at or ref.witness.observed_at
    row = conn.execute(
        """INSERT INTO memory_image_observations(
            occurrence_id,kind,confirmation,owner_ref,owner_revision,content_digest,
            text,evidence,observed_at,recorded_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(occurrence_id,kind,owner_ref,owner_revision,content_digest)
           DO NOTHING RETURNING id""",
        (
            ref.id,
            kind,
            confirmation,
            owner_ref,
            owner_revision,
            content_digest,
            text,
            json.dumps(evidence or {}, ensure_ascii=False, separators=(",", ":")),
            event.timestamp() if event else None,
            now.timestamp(),
        ),
    ).fetchone()
    if not row:
        return None
    if text is not None:
        refresh_observation(conn, row[0])
    return row[0]


def observe_action(conn: Connection, ref: OccurrenceRef, now: datetime) -> int | None:
    """Only a receipt establishes the action, never the reason for sending it."""
    witness = ref.witness
    if witness.origin != "sent" or not witness.digest:
        return None
    return add_observation(
        conn,
        ref,
        "self_action",
        "confirmed",
        witness.generation_key,
        witness.source_revision,
        now,
        content_digest=witness.digest,
    )


def observe_catalogue(
    conn: Connection, ref: OccurrenceRef, catalogue_key: str, revision: str, now: datetime
) -> int | None:
    """Keep the exact owner reference. Read its authorized meaning at display time."""
    if ref.witness.kind != "sticker" or catalogue_key != ref.witness.digest:
        return None
    return add_observation(
        conn,
        ref,
        "catalogue",
        "unconfirmed",
        catalogue_key,
        revision,
        now,
        content_digest=catalogue_key,
    )


def observe_current_catalogue(conn: Connection, ref: OccurrenceRef, now: datetime) -> int | None:
    """A missing or revoked catalogue cannot supply an image observation."""
    digest = ref.witness.digest
    if ref.witness.kind != "sticker" or not digest:
        return None
    version = visible_catalogue_version(conn, digest)
    if version is None:
        return None
    return observe_catalogue(conn, ref, digest, version, now)


def current_catalogue_text(
    conn: Connection, witness: ImageWitness, owner: str, version: str
) -> str | None:
    """Resolve only this sticker's visible catalogue version for review or dispatch."""
    digest = witness.digest
    if not digest or digest != owner or visible_catalogue_version(conn, digest) != version:
        return None
    scene, emotions, contents = conn.execute(
        "SELECT description,emotion_tags,content_tags FROM emoji_assets WHERE digest=?",
        (digest,),
    ).fetchone()
    return "；".join(
        part
        for part in (scene, "、".join(json.loads(emotions)), "、".join(json.loads(contents)))
        if part
    )


def invalidate_caption(conn: Connection, witness: ImageWitness, current: str) -> None:
    """Retire stale projections immediately, even if an old generation is replayed."""
    ref = occurrence_at(conn, witness.location)
    if not ref or ref.state != "active" or ref.witness.generation_key != witness.generation_key:
        return
    for (identifier,) in conn.execute(
        """SELECT id FROM memory_image_observations WHERE occurrence_id=?
           AND state='active' AND kind='model_description' AND owner_revision!=?""",
        (ref.id, current),
    ).fetchall():
        _retire_observation(conn, identifier, None)


def supersede_observation(conn: Connection, identifier: int, replacement: int) -> None:
    """Keep the operator-visible replacement chain."""
    _retire_observation(conn, identifier, replacement)


def _retire_observation(conn: Connection, identifier: int, replacement: int | None) -> None:
    """Revoke derived search, work and links without disturbing unrelated V2 support."""
    if not conn.in_transaction:
        raise RuntimeError("图片观察必须在写入事务内更新")
    row = conn.execute(
        """UPDATE memory_image_observations
           SET state=?,superseded_by=?,revision=revision+1
           WHERE id=? AND state='active' AND superseded_by IS NULL
           RETURNING occurrence_id,kind,owner_revision""",
        ("superseded" if replacement is not None else "invalid", replacement, identifier),
    ).fetchone()
    if not row:
        raise StaleOccurrenceError("图片观察已变化")
    drop_observation_tokens(conn, identifier)
    conn.execute(
        """UPDATE memory_image_links SET state='invalid',revision=revision+1
           WHERE occurrence_id=? AND observation_id=? AND state IN ('active','disabled')""",
        (row[0], identifier),
    )
    if row[1] == "model_description":
        conn.execute(
            """UPDATE memory_image_work SET state='stale',reason='observation_changed',
               lease_token=NULL,lease_until=NULL,revision=revision+1
               WHERE occurrence_id=? AND generation=? AND stage='compensate'
                 AND state IN ('pending','leased','deferred','failed')""",
            (row[0], row[2]),
        )


def publish_caption(
    conn: Connection,
    ref: OccurrenceRef,
    caption: str,
    origin: str,
    generation: str,
    now: datetime,
) -> int | None:
    """An automatic refresh can only replace other model observations."""
    if conn.execute(
        """SELECT 1 FROM memory_image_observations old
           LEFT JOIN memory_image_observations correction ON correction.id=old.superseded_by
           WHERE old.occurrence_id=? AND old.kind='model_description'
             AND (old.state='disabled' OR correction.kind IN ('manual','correction')) LIMIT 1""",
        (ref.id,),
    ).fetchone():
        return None
    identifier = add_observation(
        conn,
        ref,
        "model_description",
        "unconfirmed",
        origin,
        generation,
        now,
        text=caption,
    )
    if identifier is not None:
        prior = conn.execute(
            """SELECT id FROM memory_image_observations
               WHERE occurrence_id=? AND kind='model_description' AND state='active'
                 AND superseded_by IS NULL AND id!=?""",
            (ref.id, identifier),
        ).fetchall()
        for (previous,) in prior:
            supersede_observation(conn, previous, identifier)
    return identifier
