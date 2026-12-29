"""Publish and read exact V2 support edges in the owning writer transaction (D524).

Adapted from A_Memorix 2.0.0 (AGPL-3.0), core/utils/summary_importer.py
_image_evidence_catalog and _link_summary_image_evidence, core/storage/
metadata_image.py upsert_image_memory_link, remap_image_memory_links and
list_image_memory_links.
Use support-specific conflicts and preserve operator decisions. See THIRD_PARTY.md.
"""

import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import batched
from sqlite3 import Connection, Row

from aureus.memory.conversation_episodes import EpisodePlan, digest
from aureus.memory.fact_supports import Observation
from aureus.memory.image_imports import imported_link
from aureus.memory.image_observations import add_observation
from aureus.memory.image_occurrences import (
    ImageLocation,
    ImageWitness,
    OccurrenceRef,
    get_occurrence,
    image_excluded,
    occurrence_at,
)
from aureus.memory.image_targets import (
    ImageTarget,
    LinkAccess,
    Projection,
    SupportedFact,
    projections,
    supported_fact,
)
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.summary_protocol import (
    SummaryEvidence,
    SummaryMessage,
    SummaryScope,
    SummaryWindow,
    source_revision,
    verified_image_positions,
)

type MaterialReader = Callable[
    [Connection, SummaryScope, SummaryEvidence], tuple[SummaryMessage, ...]
]

_READ_BATCH = 32


@dataclass(frozen=True, slots=True)
class ImageSupport:
    """Bind a report to the original picture, preserving a distinct reporter."""

    identifier: int
    group: Observation
    reporter: str
    witness: ImageWitness


@dataclass(frozen=True, slots=True)
class LinkChanges:
    """Count only newly accepted rows, excluding idempotent replays."""

    linked: int = 0
    pending: int = 0


@dataclass(frozen=True, slots=True)
class ImageLink:
    """One checked hop with the complete version witness for subsequent dispatch."""

    id: int
    revision: int
    occurrence_id: int
    occurrence_revision: int
    observation_id: int
    observation_revision: int
    target: ImageTarget
    support_key: str
    target_revision: str
    fact_id: int | None
    reporter: str
    observed_at: datetime | None


def _bind(
    identifier: int,
    group: Observation,
    material: tuple[SummaryMessage, ...],
    originals: dict[tuple[int, str], ImageWitness],
) -> Iterator[ImageSupport]:
    if group.family != "inbox" or not group.assertion.revisions:
        return
    for position in verified_image_positions(material, group.assertion):
        owner = next(m for m in material if m.sequence == position[0])
        witness = originals.get(position)
        if (
            not witness
            or witness.kind != "image"
            or witness.origin != "received"
            or witness.location.position_kind != "attachment"
            or group.scope != (witness.location.owner_key, witness.visibility)
            or witness.message_id != owner.message_id
            or witness.speaker_id != owner.sender_id
            or witness.source_revision != source_revision(owner)
            or len(owner.images) != len(owner.image_ids)
            or owner.image_ids[owner.images.index(position[1])] != witness.attachment_id
            or owner.observed_at != witness.observed_at
        ):
            continue
        yield ImageSupport(identifier, group, material[0].sender_id, witness)


def bind_images(
    window: SummaryWindow,
    accepted_facts: Iterable[tuple[int, Observation]],
    witnesses: Iterable[ImageWitness],
) -> tuple[ImageSupport, ...]:
    """Limit the catalogue to original human assets inside this exact source window."""
    material = {m.sequence: m for m in (*window.earlier, *window.messages)}
    originals = {
        (int(w.location.row_id), w.location.path): w
        for w in witnesses
        if w.location.family == "inbox" and (w.location.owner_key, w.visibility) == window.scope
    }
    result = []
    for identifier, group in accepted_facts:
        if group.scope != window.scope:
            continue
        messages = tuple(
            material[seq] for seq, _, _ in group.assertion.locations if seq in material
        )
        result.extend(_bind(identifier, group, messages, originals))
    return tuple(result)


def _writer(conn: Connection) -> None:
    if not conn.in_transaction:
        raise RuntimeError("图片关联必须在写入事务内更新")


def _put(
    conn: Connection, occurrence: int, observation: int, key: str, projection: Projection
) -> int:
    return conn.execute(
        """INSERT INTO memory_image_links(
           occurrence_id,observation_id,target_type,target_id,support_key,relation,evidence_revision)
           VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
        (
            occurrence,
            observation,
            projection.target.kind,
            projection.target.identifier,
            key,
            projection.relation,
            projection.evidence,
        ),
    ).rowcount


def _statement(
    conn: Connection, ref: OccurrenceRef, support: ImageSupport, now: datetime
) -> int | None:
    group = support.group
    original = group.assertion.revisions[0]
    correction = conn.execute(
        "SELECT 1 FROM memory_fact_versions WHERE fact_id=? AND assertion='correction'",
        (support.identifier,),
    ).fetchone()
    kind = "correction" if correction else "user_statement"
    identifier = add_observation(
        conn,
        ref,
        kind,
        "reported",
        group.key,
        original,
        now,
        content_digest=group.key,
        observed_at=group.observed_at,
        evidence={"reporter": support.reporter, "source": group.assertion.locations[0][0]},
    )
    if identifier is not None:
        return identifier
    row = conn.execute(
        """SELECT id FROM memory_image_observations
           WHERE occurrence_id=? AND kind=? AND owner_ref=?
             AND owner_revision=? AND content_digest=? AND state='active'
             AND superseded_by IS NULL""",
        (ref.id, kind, group.key, original, group.key),
    ).fetchone()
    return row[0] if row else None


def _attach(
    conn: Connection,
    ref: OccurrenceRef,
    fact: SupportedFact,
    support: ImageSupport,
    access: LinkAccess,
) -> int:
    if (
        ref.state not in ("pending", "active")
        or ref.witness.generation_key != support.witness.generation_key
        or ref.witness.grant_revision != support.witness.grant_revision
        or (support.witness.digest and support.witness.digest != ref.witness.digest)
    ):
        return 0
    identifier = _statement(conn, ref, support, access.now)
    if identifier is None:
        return 0
    added = 0
    for projection in projections(conn, fact, access):
        count = _put(conn, ref.id, identifier, support.group.key, projection)
        if (
            not count
            and projection.target.kind == "fact"
            and not conn.execute(
                """SELECT 1 FROM memory_image_links WHERE occurrence_id=? AND observation_id=?
               AND support_key=? AND target_type='fact' AND state='active'
               AND target_id=? AND evidence_revision=?""",
                (
                    ref.id,
                    identifier,
                    support.group.key,
                    str(support.identifier),
                    projection.evidence,
                ),
            ).fetchone()
        ):
            # An explicit unlink of this support also invalidates its derived targets.
            break
        added += count
    return added


def publish_links(
    conn: Connection, supports: Iterable[ImageSupport], revisions: LinkAccess
) -> LinkChanges:
    """Bind only already committed V2 supports. A missing encounter gets a pointer, no text."""
    _writer(conn)
    linked = pending = 0
    for support in supports:
        witness, group = support.witness, support.group
        if image_excluded(conn, witness) or not revisions.current(conn, witness):
            continue
        fact = supported_fact(conn, group.key, revisions, support.identifier)
        if not fact or fact.group != group:
            continue
        ref = occurrence_at(conn, witness.location)
        if ref is None:
            pending += conn.execute(
                """INSERT INTO memory_image_pending_links VALUES(?,?,'fact',?,?,'assertion',?)
                   ON CONFLICT DO NOTHING""",
                (
                    witness.location.key,
                    witness.source_revision,
                    str(support.identifier),
                    group.key,
                    digest((witness.generation_key, witness.grant_revision)),
                ),
            ).rowcount
        else:
            linked += _attach(conn, ref, fact, support, revisions)
    return LinkChanges(linked, pending)


def publish_window_links(
    conn: Connection,
    window: SummaryWindow,
    accepted: Iterable[int],
    access: LinkAccess,
) -> LinkChanges:
    """Use only the live receipt inserted at acquisition, never a text history grant."""
    identifiers = set(accepted)
    if window.history is not None or not identifiers:
        return LinkChanges()
    witnesses = []
    groups = {}
    for item in (*window.earlier, *window.messages):
        if not item.is_human or not item.images:
            continue
        revision = source_revision(item)
        for path in item.images:
            location = ImageLocation(
                "inbox", window.scope[0], str(item.sequence), "attachment", path
            )
            row = conn.execute(
                """SELECT witness FROM memory_image_work WHERE location_key=?
                   AND source_revision=? AND stage='acquire' AND job_key IS NULL
                   AND state NOT IN ('stale','failed') ORDER BY id LIMIT 1""",
                (location.key, revision),
            ).fetchone()
            if row:
                witnesses.append(ImageWitness.decode(row[0]))
                # A person receipt may already own this support. The later dialogue
                # publication can add a verified paragraph or edge without a new fact.
                for key, identifier in _support_keys(conn, window.scope, item.sequence):
                    if identifier in identifiers and key not in groups:
                        fact = supported_fact(conn, key, access, identifier)
                        if fact:
                            groups[key] = (identifier, fact.group)
    return publish_links(conn, bind_images(window, groups.values(), witnesses), access)


def _support_keys(
    conn: Connection, scope: SummaryScope, sequence: int
) -> Iterator[tuple[str, int]]:
    yield from conn.execute(
        """SELECT observation,fact_id FROM memory_fact_supports
           WHERE route=?1 AND visibility=?2 AND json_extract(locations,'$[0][0]')=?3
           UNION ALL SELECT observation,fact_id FROM memory_fact_supports
           WHERE route=?1 AND visibility=?2 AND json_extract(locations,'$[1][0]')=?3""",
        (*scope, sequence),
    )


def reconcile_links(
    conn: Connection,
    ref: OccurrenceRef,
    access: LinkAccess,
    materials: MaterialReader,
) -> LinkChanges:
    """Resolve either the authored or quoted original, including a verified unlabelled path."""
    _writer(conn)
    witness = ref.witness
    location = witness.location
    if (
        witness.origin != "received"
        or witness.kind != "image"
        or get_occurrence(conn, ref.id) != ref
        or ref.state not in ("pending", "active")
        or image_excluded(conn, witness)
        or not access.current(conn, witness)
    ):
        return LinkChanges()
    markers = dict(
        conn.execute(
            """DELETE FROM memory_image_pending_links WHERE location_key=? AND source_revision=?
           AND target_type='fact' RETURNING support_key,evidence_revision""",
            (location.key, witness.source_revision),
        )
    )
    seq = int(location.row_id)
    scope = location.owner_key, witness.visibility
    linked = 0
    proof = digest((witness.generation_key, witness.grant_revision))
    for key, identifier in _support_keys(conn, scope, seq):
        if markers.get(key, proof) != proof:
            continue
        fact = supported_fact(conn, key, access, identifier)
        if not fact:
            continue
        group = fact.group
        messages = materials(conn, group.scope, group.assertion)
        for support in _bind(fact.row["id"], group, messages, {(seq, location.path): witness}):
            linked += _attach(conn, ref, fact, support, access)
    return LinkChanges(linked)


def _receipt(witness: ImageWitness) -> Projection:
    key = witness.generation_key
    return Projection(ImageTarget("action", key), "sent", key, key)


def publish_action(conn: Connection, ref: OccurrenceRef, observation: int) -> None:
    """A confirmed receipt proves one sent segment, without an inferred motive."""
    _writer(conn)
    witness = ref.witness
    if witness.origin == "sent" and witness.digest and get_occurrence(conn, ref.id) == ref:
        _put(conn, ref.id, observation, witness.generation_key, _receipt(witness))


def publish_episode_links(conn: Connection, plan: EpisodePlan, access: LinkAccess) -> None:
    """A later episode can only use already accepted and still authorized supports."""
    for event in plan.episodes:
        row = conn.execute(
            "SELECT delta_id FROM memory_conversation_episodes WHERE episode_key=?", (event.key,)
        ).fetchone()
        if not row:
            continue
        target = ImageTarget("episode", str(row[0]))
        keys = {(i, k) for source in event.sources for i, k in json.loads(source.proof)}
        for identifier, key in keys:
            fact = supported_fact(conn, key, access, identifier)
            if not fact:
                continue
            rows = conn.execute(
                """SELECT l.occurrence_id,l.observation_id FROM memory_image_links l
                   JOIN memory_image_observations v ON l.observation_id=v.id
                   WHERE l.support_key=? AND l.target_type='fact' AND l.target_id=?
                     AND l.state='active' AND v.state='active' AND v.superseded_by IS NULL""",
                (key, str(identifier)),
            )
            for occurrence, observation in rows:
                ref = get_occurrence(conn, occurrence)
                if (
                    not ref
                    or ref.state not in ("pending", "active")
                    or not access.current(conn, ref.witness)
                ):
                    continue
                for proof in projections(conn, fact, access, target=target):
                    _put(conn, occurrence, observation, key, proof)


def _checked(
    conn: Connection,
    row: Row,
    ref: OccurrenceRef,
    access: LinkAccess,
    facts: dict[str, SupportedFact | None],
) -> ImageLink | None:
    target = ImageTarget(row["target_type"], row["target_id"])
    key = row["support_key"]
    if ref.witness.origin == "imported":
        version = imported_link(conn, ref, row, access)
        if not version:
            return None
        evidence = json.loads(row["evidence"])
        metadata = evidence.get("links", {}).get(key, evidence)
        reporter = metadata.get("reporter") or evidence.get("reporter", "")
        instant = metadata.get("observed")
        return ImageLink(
            row["id"],
            row["revision"],
            ref.id,
            ref.revision,
            row["observation_id"],
            row["observation_revision"],
            target,
            key,
            version,
            None,
            reporter,
            datetime.fromtimestamp(instant, UTC) if instant is not None else None,
        )
    if target.kind == "action":
        if (
            ref.witness.origin != "sent"
            or row["kind"] != "self_action"
            or key != ref.witness.generation_key
            or row["content_digest"] != ref.witness.digest
        ):
            return None
        projection = _receipt(ref.witness)
        fact_id = None
        reporter = ref.witness.speaker_id or ""
        stamp = ref.witness.observed_at
    else:
        if row["kind"] not in ("user_statement", "correction") or row["owner_ref"] != key:
            return None
        if key not in facts:
            facts[key] = supported_fact(conn, key, access)
        fact = facts[key]
        if not fact or fact.group.scope != (ref.witness.location.owner_key, ref.witness.visibility):
            return None
        fact_id = fact.row["id"]
        if (
            target.kind != "fact"
            and not conn.execute(
                """SELECT 1 FROM memory_image_links WHERE occurrence_id=? AND observation_id=?
               AND target_type='fact' AND target_id=? AND support_key=? AND state='active'
               AND relation='assertion'""",
                (ref.id, row["observation_id"], str(fact_id), key),
            ).fetchone()
        ):
            return None
        projection = next(
            (
                p
                for p in projections(conn, fact, access, target=target, relation=row["relation"])
                if p.target == target and p.relation == row["relation"]
            ),
            None,
        )
        reporter = json.loads(row["evidence"])["reporter"]
        stamp = fact.group.observed_at
    if (
        not projection
        or projection.target != target
        or projection.relation != row["relation"]
        or projection.evidence != row["evidence_revision"]
    ):
        return None
    return ImageLink(
        row["id"],
        row["revision"],
        ref.id,
        ref.revision,
        row["observation_id"],
        row["observation_revision"],
        target,
        key,
        projection.revision,
        fact_id,
        reporter,
        stamp,
    )


def review_links(conn: Connection, ref: OccurrenceRef, access: LinkAccess) -> tuple[ImageLink, ...]:
    """Check targets for management, including a separately disabled observation or edge."""
    cursor = conn.cursor()
    cursor.row_factory = Row
    rows = cursor.execute(
        """SELECT l.*,v.kind,v.owner_ref,v.evidence,v.content_digest,v.text,
                  v.revision AS observation_revision
           FROM memory_image_links l JOIN memory_image_observations v ON l.observation_id=v.id
           WHERE l.occurrence_id=? AND l.state IN ('active','disabled')
             AND v.state IN ('active','disabled') AND v.superseded_by IS NULL ORDER BY l.id""",
        (ref.id,),
    )
    facts: dict[str, SupportedFact | None] = {}
    return tuple(link for row in rows if (link := _checked(conn, row, ref, access, facts)))


def remap_image_links(conn: Connection, targets: Mapping[int, int], access: LinkAccess) -> int:
    """After a V2 merge or split, follow only surviving equivalent support identities."""
    _writer(conn)
    count = 0
    for old, new in targets.items():
        if old == new:
            continue
        rows = conn.execute(
            """SELECT l.id,l.occurrence_id,l.observation_id,l.support_key,l.evidence_revision
               FROM memory_image_links l JOIN memory_image_observations v ON v.id=l.observation_id
               WHERE l.target_type='fact' AND l.target_id=? AND l.state='active'
                 AND l.relation='assertion' AND v.state='active' AND v.superseded_by IS NULL""",
            (str(old),),
        ).fetchall()
        for previous, occurrence, observation, key, revision in rows:
            fact = supported_fact(conn, key, access, new)
            ref = get_occurrence(conn, occurrence)
            if (
                not fact
                or not ref
                or ref.state not in ("pending", "active")
                or not access.current(conn, ref.witness)
                or image_excluded(conn, ref.witness)
            ):
                continue
            target = ImageTarget("fact", str(new))
            proof = fact.projection(target, "assertion")
            if proof.evidence == revision:
                count += _put(conn, occurrence, observation, key, proof)
            conn.execute(
                "UPDATE memory_image_links SET state='invalid',revision=revision+1 WHERE id=?",
                (previous,),
            )
    return count


def _read(
    conn: Connection,
    parameters: Sequence[int] | Sequence[tuple[str, str]],
    predicate: str,
    access: LinkAccess,
    limit: int,
) -> tuple[ImageLink, ...]:
    if not parameters or limit <= 0:
        return ()
    if access.constraints is None:
        access = replace(access, constraints=RecallConstraints(when=access.now))
    # Drive each lookup from the bounded request. Never load the graph or the archive.
    cursor = conn.cursor()
    cursor.row_factory = Row
    rows = cursor.execute(
        f"""SELECT l.*,v.kind,v.owner_ref,v.evidence,v.content_digest,v.text,
                   v.revision AS observation_revision
            FROM json_each(?) q CROSS JOIN memory_image_links l ON {predicate}
            JOIN memory_image_observations v ON l.observation_id=v.id
            WHERE l.state='active' AND v.state='active' AND v.superseded_by IS NULL""",
        (json.dumps(parameters),),
    )
    result = []
    for batch in batched(rows, _READ_BATCH):
        seen: dict[int, OccurrenceRef | None] = {}
        facts: dict[str, SupportedFact | None] = {}
        for row in batch:
            identifier = row["occurrence_id"]
            if identifier not in seen:
                ref = get_occurrence(conn, identifier)
                if (
                    not ref
                    or ref.state not in ("pending", "active")
                    or image_excluded(conn, ref.witness)
                    or not access.current(conn, ref.witness)
                ):
                    ref = None
                seen[identifier] = ref
            ref = seen[identifier]
            if ref and (link := _checked(conn, row, ref, access, facts)):
                result.append(link)
                if len(result) == limit:
                    return tuple(result)
    return tuple(result)


def targets_for_occurrences(
    conn: Connection, ids: Sequence[int], access: LinkAccess, *, limit: int = 20
) -> tuple[ImageLink, ...]:
    """Resolve one verified hop from each requested encounter."""
    return _read(conn, tuple(dict.fromkeys(ids)), "l.occurrence_id=q.value", access, limit)


def occurrences_for_targets(
    conn: Connection, targets: Sequence[ImageTarget], access: LinkAccess, *, limit: int = 20
) -> tuple[ImageLink, ...]:
    """Resolve only the typed targets explicitly selected by the caller."""
    pairs = [(target.kind, target.identifier) for target in dict.fromkeys(targets)]
    return _read(
        conn,
        pairs,
        "l.target_type=json_extract(q.value,'$[0]') AND l.target_id=json_extract(q.value,'$[1]')",
        access,
        limit,
    )
