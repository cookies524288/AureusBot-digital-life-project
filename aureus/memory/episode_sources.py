"""Collect only newly published, scoped originals for optional episode organization."""

import json
from collections.abc import Iterable, Sequence
from datetime import datetime
from sqlite3 import Connection, Row

from aureus.memory.conversation_episodes import (
    MAX_CHARS,
    MAX_SOURCES,
    EpisodeBatch,
    EpisodeSource,
    digest,
    group_paragraphs,
)
from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    EvidenceCheck,
    Observation,
    ScopeCheck,
    valid_groups,
)
from aureus.memory.summary_protocol import SummaryScope

type EpisodeAccess = tuple[ScopeCheck, EvidenceCheck]
type Position = tuple[float, int]


def _proof(groups: Sequence[tuple[int, Observation]]) -> str:
    return json.dumps([(fact, group.key) for fact, group in groups])


def _add(
    conn: Connection,
    scope: SummaryScope,
    kind: str,
    entry: int,
    groups: Sequence[tuple[int, Observation]],
    now: datetime,
) -> None:
    times = [g.observed_at.timestamp() for _, g in groups if g.observed_at]
    if not times or len(times) != len(groups):
        return
    conn.execute(
        """INSERT INTO memory_episode_inputs
        (route,visibility,kind,entry_id,observation,observed_at,next_check)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(kind,entry_id,observation) DO NOTHING""",
        (*scope, kind, entry, _proof(groups), min(times), now.timestamp()),
    )


def queue_inputs(
    conn: Connection,
    scope: SummaryScope,
    after_delta: int,
    additions: Iterable[tuple[int, Observation]],
    check: EvidenceCheck,
    now: datetime,
) -> None:
    """Pin the observation group as published, including the proof for each paragraph."""
    for fact, group in additions:
        if group.scope == scope and group.origin in ("summary", "person"):
            _add(conn, scope, "summary", fact, ((fact, group),), now)
    rows = conn.execute(
        """SELECT id FROM memory_summary_deltas
        WHERE route=? AND visibility=? AND id>? AND summary<>'' ORDER BY id""",
        (*scope, after_delta),
    )
    for (delta,) in rows:
        verified = []
        for row in conn.execute(
            RESOURCE_ROWS
            + """ WHERE fact.id IN (
            SELECT id FROM memory_summary_facts WHERE delta_id=?1 UNION
            SELECT fact_id FROM memory_fact_dependencies WHERE delta_id=?1)
            ORDER BY fact.id""",
            (delta,),
        ):
            g = next(valid_groups(conn, row, check, scope.__eq__), None)
            if not g:
                break
            verified.append((row["id"], g))
        else:
            _add(conn, scope, "summary_delta", delta, verified, now)


def _actor(observation: Observation) -> str | None:
    if not observation.assertion.sender_id:
        return None
    if observation.assertion.person_id is not None:
        return f"aureus:{observation.assertion.person_id}"
    return "local:" + digest((observation.scope, observation.assertion.sender_id))


def _paragraph(conn: Connection, item: Row) -> str | None:
    row = conn.execute(
        """SELECT d.summary,e.edited_content FROM memory_summary_deltas d
        LEFT JOIN memory_edits e ON e.kind='summary_delta' AND e.entry_id=d.id
        WHERE d.id=? AND d.route=? AND d.visibility=? AND d.summary<>''
        AND coalesce(e.is_enabled,1) AND NOT coalesce(e.is_removed,0)
        AND NOT coalesce(e.is_bundle_removed,0)
        AND NOT EXISTS(SELECT 1 FROM memory_conversation_episodes WHERE delta_id=d.id)""",
        (item["entry_id"], item["route"], item["visibility"]),
    ).fetchone()
    return (row[1] or row[0]) if row else None


def source_for(
    conn: Connection, item: Row, access: EpisodeAccess, when: datetime | None = None
) -> EpisodeSource | None:
    """A correction can close a claim, but not erase what was said at that time."""
    allows, check = access
    scope = (item["route"], item["visibility"])
    if not allows(scope):
        return None
    paragraph = item["kind"] == "summary_delta"
    text = _paragraph(conn, item) if paragraph else None
    if paragraph and not text:
        return None
    actors = []
    observations = []
    times = []
    for identifier, observation in json.loads(item["observation"]):
        fact = conn.execute(RESOURCE_ROWS + " WHERE fact.id=?", (identifier,)).fetchone()
        if (
            not fact
            or not fact["is_enabled"]
            or fact["is_removed"]
            or fact["is_bundle_removed"]
            or fact["superseded_by"] == identifier
            or (when and fact["superseded_by"] is not None)
            or (paragraph and fact["edited_content"] is not None)
        ):
            return None

        def matches(g: Observation, key: str = observation) -> bool:
            return g.key == key

        group = next(
            valid_groups(conn, fact, check, scope.__eq__, eligible=matches, when=when), None
        )
        if not group or group.observed_at is None:
            return None
        if not paragraph:
            text = fact["edited_content"] or fact["text"]
        if actor := _actor(group):
            actors.append(actor)
        times.append(group.observed_at)
        observations.append(group)
    if not text or len(text) > MAX_CHARS or not observations or not allows(scope):
        return None
    proof = item["observation"]
    participants = tuple(dict.fromkeys(actors))
    revision = digest(
        (scope, proof, participants, text, [g.assertion.revisions for g in observations])
    )
    return EpisodeSource(
        item["id"],
        scope,
        item["kind"],
        item["entry_id"],
        proof,
        revision,
        text,
        min(times),
        max(times),
        participants,
        tuple(dict.fromkeys(e for g in observations for e in g.evidence())),
    )


def ready_batch(
    conn: Connection, access: EpisodeAccess, now: datetime, after: Position
) -> tuple[EpisodeBatch | None, Position]:
    """Rotate a bounded keyset page even if all of it has lost its grants."""
    rows = conn.execute(
        """SELECT * FROM memory_episode_inputs
        WHERE (next_check,id)>(?,?) AND next_check<=? ORDER BY next_check,id LIMIT ?""",
        (*after, now.timestamp(), MAX_SOURCES),
    ).fetchall()
    pos = (rows[-1]["next_check"], rows[-1]["id"]) if len(rows) == MAX_SOURCES else (0.0, 0)
    sources = []
    for item in rows:
        if sources and sources[0].scope != (item["route"], item["visibility"]):
            continue
        source = source_for(conn, item, access)
        if source and source.revision != item["fingerprint"]:
            sources.append(source)
    batches = group_paragraphs(sources)
    return (batches[0] if batches else None), pos


def current(conn: Connection, batch: EpisodeBatch, access: EpisodeAccess) -> bool:
    """Prove membership, revision, authorship and permissions in the caller's snapshot."""
    for source in batch.sources:
        item = conn.execute(
            "SELECT * FROM memory_episode_inputs WHERE id=?", (source.identifier,)
        ).fetchone()
        if not item or source_for(conn, item, access) != source:
            return False
    return True
