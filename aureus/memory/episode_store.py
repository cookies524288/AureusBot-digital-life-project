"""Publish extractive episode projections under the same lock as the validated sources."""

import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from sqlite3 import Connection, Row

from aureus.memory.conversation_episodes import Episode, EpisodeBatch, EpisodePlan
from aureus.memory.episode_sources import EpisodeAccess, current, source_for
from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.token_index import refresh_tokens

_RETRY = timedelta(minutes=1)
_FIELDS = """SELECT e.*,d.route,d.visibility,d.summary,d.recorded_at,
    a.edited_content,coalesce(a.is_enabled,1) AS enabled,
    coalesce(a.is_removed,0) AS removed
    FROM memory_conversation_episodes e JOIN memory_summary_deltas d ON d.id=e.delta_id
    LEFT JOIN memory_edits a ON a.kind='summary_delta' AND a.entry_id=d.id
    WHERE d.summary<>'' AND NOT coalesce(a.is_bundle_removed,0)"""


def charge_dispatch(
    conn: Connection, batch: EpisodeBatch, access: EpisodeAccess, now: datetime, limit: int
) -> bool:
    """Provision an attempt before leaving the writer, including interrupted calls."""
    if not current(conn, batch, access):
        return False
    identifiers = json.dumps([s.identifier for s in batch.sources])
    if conn.execute(
        """SELECT count(*) FROM memory_episode_inputs
        WHERE id IN (SELECT value FROM json_each(?)) AND next_check<=? AND attempts<?""",
        (identifiers, now.timestamp(), limit),
    ).fetchone()[0] != len(batch.sources):
        return False
    conn.execute(
        """UPDATE memory_episode_inputs SET attempts=attempts+1,
        next_check=CASE WHEN attempts+1<? THEN ? END,reason='dispatched'
        WHERE id IN (SELECT value FROM json_each(?))""",
        (limit, (now + _RETRY).timestamp(), identifiers),
    )
    return True


def fail_batch(
    conn: Connection, batch: EpisodeBatch, reason: str, now: datetime, *, dispatched: bool = True
) -> None:
    """A rejected call before dispatch cannot consume the organ's attempt allowance."""
    conn.executemany(
        """UPDATE memory_episode_inputs SET reason=?,attempts=attempts-?,
        next_check=CASE WHEN ? THEN next_check ELSE ? END
        WHERE id=? AND reason='dispatched'""",
        [
            (reason, not dispatched, dispatched, (now + _RETRY).timestamp(), s.identifier)
            for s in batch.sources
        ],
    )


def _save(conn: Connection, event: Episode, batch: EpisodeBatch, now: datetime) -> None:
    if conn.execute(
        """SELECT 1 FROM memory_exclusions
        WHERE kind='episode' AND source_key=?""",
        (event.key,),
    ).fetchone():
        return
    previous = conn.execute(
        """SELECT e.delta_id,a.id FROM memory_conversation_episodes e
        LEFT JOIN memory_edits a ON a.kind='summary_delta' AND a.entry_id=e.delta_id
        WHERE e.episode_key=?""",
        (event.key,),
    ).fetchone()
    if previous:
        if previous[1] is not None:
            # Never overwrite the maintainer's edited, disabled or removed revision.
            return
        identifier = previous[0]
        conn.execute(
            "UPDATE memory_summary_deltas SET summary=?,recorded_at=? WHERE id=?",
            (event.text, now.isoformat(), identifier),
        )
        conn.execute("DELETE FROM memory_episode_members WHERE delta_id=?", (identifier,))
        conn.execute("DELETE FROM memory_conversation_episodes WHERE delta_id=?", (identifier,))
    else:
        identifier = conn.execute(
            """INSERT INTO memory_summary_deltas
            (route,visibility,summary,entities,relations,recorded_at)
            VALUES(?,?,?,'[]','[]',?) RETURNING id""",
            (*event.sources[0].scope, event.text, now.isoformat()),
        ).fetchone()[0]
    conn.execute(
        "INSERT INTO memory_conversation_episodes VALUES(?,?,?,?,?,?,?)",
        (
            identifier,
            event.key,
            batch.fingerprint,
            batch.signature,
            json.dumps(event.participants),
            event.start.timestamp(),
            event.end.timestamp(),
        ),
    )
    conn.executemany(
        "INSERT INTO memory_episode_members VALUES(?,?,?,?)",
        [
            (identifier, pos, source.identifier, source.revision)
            for pos, source in enumerate(event.sources)
        ],
    )
    refresh_tokens(conn, "summary_delta", identifier)


def publish_plan(conn: Connection, plan: EpisodePlan, access: EpisodeAccess, now: datetime) -> bool:
    """Recheck the exact billed group. Late permission loss blocks the complete write."""
    if not current(conn, plan.group, access):
        return False
    for source in plan.group.sources:
        if not conn.execute(
            """SELECT 1 FROM memory_episode_inputs
            WHERE id=? AND reason='dispatched'""",
            (source.identifier,),
        ).fetchone():
            return False
    for event in plan.episodes:
        _save(conn, event, plan.group, now)
    conn.executemany(
        """UPDATE memory_episode_inputs SET fingerprint=?,
        reason='completed',next_check=NULL WHERE id=?""",
        [(s.revision, s.identifier) for s in plan.group.sources],
    )
    return True


def _verified(
    conn: Connection, row: Row, access: EpisodeAccess, when: datetime | None
) -> Episode | None:
    sources = []
    scope = (row["route"], row["visibility"])
    if not access[0](scope):
        return None
    for item in conn.execute(
        """SELECT i.*,m.revision FROM memory_episode_members m
        JOIN memory_episode_inputs i ON i.id=m.input_id WHERE m.delta_id=? ORDER BY m.position""",
        (row["delta_id"],),
    ):
        source = source_for(conn, item, access, when)
        if not source or source.revision != item["revision"] or source.scope != scope:
            return None
        sources.append(source)
    if not sources or not access[0](scope):
        return None
    event = Episode(tuple(sources))
    if (
        event.key != row["episode_key"]
        or event.text != row["summary"]
        or event.start.timestamp() != row["starts_at"]
        or event.end.timestamp() != row["ends_at"]
        or event.participants != tuple(json.loads(row["participants"]))
    ):
        return None
    return event


def visible_episodes(
    conn: Connection,
    access: EpisodeAccess,
    identifiers: set[int] | None,
    *,
    constraints: RecallConstraints | None = None,
    include_inactive: bool = False,
) -> Iterator[HistoricalMemory]:
    """Return only complete, presently authorized reconstructions in event order."""
    if identifiers is not None and not identifiers:
        return
    query = _FIELDS
    arguments = []
    if identifiers is not None:
        query += " AND e.delta_id IN (SELECT value FROM json_each(?))"
        arguments.append(json.dumps(tuple(identifiers)))
    if not include_inactive:
        query += " AND coalesce(a.is_enabled,1) AND NOT coalesce(a.is_removed,0)"
    for row in conn.execute(query + " ORDER BY e.ends_at DESC,e.delta_id DESC", arguments):
        participants = json.loads(row["participants"])
        if constraints:
            if constraints.person_keys is not None and not set(participants).intersection(
                constraints.person_keys
            ):
                continue
            if (
                constraints.window_person_keys is not None
                and participants
                and not set(participants).intersection(constraints.window_person_keys)
            ):
                continue
        event = _verified(
            conn, row, access, constraints.when if constraints and not constraints.dated else None
        )
        if not event or (
            constraints
            and not all(
                constraints.in_interval(s.start) and constraints.in_interval(s.end)
                for s in event.sources
            )
        ):
            continue
        yield HistoricalMemory(
            MemorySource("aureus", "memory", "summary_deltas", (row["delta_id"],)),
            row["edited_content"] or row["summary"],
            "会话事件",
            recorded_at=event.start,
            valid_from=event.start,
            valid_to=event.end,
            evidence=tuple(dict.fromkeys(e for s in event.sources for e in s.evidence)),
            received_at=datetime.fromisoformat(row["recorded_at"]),
            entry_id=row["delta_id"],
            is_enabled=bool(row["enabled"]),
            is_recallable=bool(row["enabled"] and not row["removed"]),
            is_removed=bool(row["removed"]),
            original_text=row["summary"] if row["edited_content"] else None,
        )
