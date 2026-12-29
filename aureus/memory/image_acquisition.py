"""Bound the lifetime of grants for forward cards with unresolved children."""

import json
from collections.abc import Sequence
from sqlite3 import Connection

from .image_occurrences import (
    ImageWitness,
    activate_policy,
    get_occurrence,
    invalidate_occurrence,
    revoke_grant,
)


def acquisition_policy(conn: Connection) -> tuple[dict[str, str], dict[str, int]]:
    """A fresh deployment with QQ off needs no acquisition state."""
    rows = conn.execute(
        """SELECT owner_key,policy,revision FROM memory_image_grants
           WHERE owner_key IN ('global','sent','sticker','forward','local','paid')"""
    ).fetchall()
    return {k: p for k, p, _ in rows}, {k: r for k, _, r in rows}


def start_acquisition(conn: Connection, policy: dict[str, str]) -> dict[str, int]:
    """Fence changed producers independently without scanning any work backlog."""
    prior, _ = acquisition_policy(conn)
    activate_policy(conn, policy["global"])
    for name in ("sent", "sticker", "forward"):
        conn.execute(
            """INSERT INTO memory_image_grants(owner_key,revision,policy) VALUES(?,0,?)
               ON CONFLICT(owner_key) DO UPDATE SET revision=revision+1,policy=excluded.policy
               WHERE policy<>excluded.policy""",
            (name, policy[name]),
        )
    # Autoincrement work IDs also fence in-flight late joins, independently
    # of producer generation, wall time, and the ordinary acquisition switch.
    for name in ("local", "paid"):
        conn.execute(
            """INSERT INTO memory_image_grants(owner_key,revision,policy) VALUES(?,0,?)
               ON CONFLICT(owner_key) DO UPDATE SET
               revision=CASE WHEN excluded.policy='0'
                 THEN coalesce((SELECT seq FROM sqlite_sequence WHERE name='memory_image_work'),0)
                 ELSE revision END,policy=excluded.policy
               WHERE policy<>excluded.policy""",
            (name, policy[name]),
        )
    if any(prior.get(key) != policy[key] for key in ("global", "forward", "sticker")):
        conn.execute("DELETE FROM memory_image_forward_sources")
    return acquisition_policy(conn)[1]


def verified_digests(
    conn: Connection, witnesses: Sequence[ImageWitness], *, include_disabled: bool = False
) -> dict[str, str]:
    """Require an existing asset binding when B1 verified an unarchived original."""
    if not witnesses:
        return {}
    keys = [(w.location.key, w.source_revision, w.binding_revision) for w in witnesses]
    return dict(
        conn.execute(
            """SELECT o.location_key,o.digest FROM json_each(?) it
           CROSS JOIN memory_image_occurrences o
           ON o.location_key=json_extract(it.value,'$[0]')
           AND o.source_revision=json_extract(it.value,'$[1]')
           AND o.binding_revision=json_extract(it.value,'$[2]')
           AND (o.state='active' OR (? AND o.state='disabled' AND o.digest IS NOT NULL))""",
            (json.dumps(keys), include_disabled),
        )
    )


def forward_eligible(
    conn: Connection,
    row_id: int,
    owner: str,
    binding: str,
    grant: str,
    *,
    first: bool,
    pending: bool,
) -> bool:
    """Do not infer earlier consent from today's settings or from a resolved sibling."""
    values = (row_id, owner, binding, grant)
    if first:
        if pending:
            conn.execute("INSERT INTO memory_image_forward_sources VALUES(?,?,?,?)", values)
        return True
    record = conn.execute(
        "SELECT owner_key,binding_revision,grant_revision FROM memory_image_forward_sources "
        "WHERE row_id=?",
        (row_id,),
    ).fetchone()
    if record is None:
        return False
    matches = tuple(record) == values[1:]
    if not pending or not matches:
        discard_forwards(conn, [row_id])
    return matches


def discard_forwards(conn: Connection, ids: Sequence[int]) -> None:
    """Forget only pending forward authorizations on withdrawal, cleanup or clear."""
    if (
        ids
        and conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='memory_image_forward_sources' AND type='table'"
        ).fetchone()
    ):
        conn.execute(
            "DELETE FROM memory_image_forward_sources "
            "WHERE row_id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        )


def discard_image_sources(conn: Connection, owner: str, ids: Sequence[int]) -> None:
    """Retire only this conversation's positions on withdrawal, clear or history removal."""
    if (
        not ids
        or not conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='memory_image_occurrences'"
        ).fetchone()
    ):
        return
    rows = conn.execute(
        """SELECT o.id FROM json_each(?) it CROSS JOIN memory_image_occurrences o
           ON o.family='inbox' AND o.owner_key=? AND o.row_id=CAST(it.value AS TEXT)
           WHERE o.state IN ('active','pending','disabled')""",
        (json.dumps(ids), owner),
    ).fetchall()
    for (identifier,) in rows:
        ref = get_occurrence(conn, identifier)
        assert ref
        invalidate_occurrence(conn, ref)
    # Work can predate an occurrence. Match the indexed JSON prefix through the
    # exact row ID and its comma, excluding e.g. row 10 when withdrawing row 1.
    prefixes = [
        json.dumps(("inbox", owner, str(i)), ensure_ascii=False, separators=(",", ":"))[:-1]
        for i in ids
    ]
    conn.executemany(
        """UPDATE memory_image_work SET state='stale',reason='source_changed',
           lease_token=NULL,lease_until=NULL,revision=revision+1
           WHERE location_key>=? AND location_key<? AND state IN
           ('pending','leased','deferred','failed')""",
        ((prefix + ",", prefix + "-") for prefix in prefixes),
    )


def revoke_acquisition(conn: Connection, scope: str) -> None:
    """Apply the owner's generation change before its settings transaction commits."""
    revoke_grant(conn, scope)
    conn.execute("DELETE FROM memory_image_forward_sources WHERE owner_key=?", (scope,))
