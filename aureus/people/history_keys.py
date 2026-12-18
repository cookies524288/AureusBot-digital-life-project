"""Resolve imported person keys within the directory or publication transaction."""

import sqlite3
from collections.abc import Sequence


def person_id(conn: sqlite3.Connection, instance: str, key: str | None) -> int | None:
    """Resolve one subject within its source instance."""
    row = conn.execute(
        "SELECT person_id FROM historical_person_keys WHERE instance = ? AND person_key = ?",
        (instance, key),
    ).fetchone()
    return int(row[0]) if row is not None else None


def bind(conn: sqlite3.Connection, instance: str, key: str | None, owner: int) -> bool:
    """An absent key needs no mapping. Reject conflicting ownership before publication."""
    if not key:
        return True
    existing = person_id(conn, instance, key)
    if existing is not None and existing != owner:
        return False
    conn.execute(
        "INSERT INTO historical_person_keys VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
        (instance, key, owner),
    )
    return True


def memory_keys(conn: sqlite3.Connection, person_ids: Sequence[int]) -> tuple[str, ...]:
    """List native and imported keys without expanding the supplied identity group."""
    placeholders = ",".join("?" for _ in person_ids)
    rows = conn.execute(
        "SELECT instance, person_key FROM historical_person_keys "
        f"WHERE person_id IN ({placeholders}) ORDER BY person_id, instance, person_key",
        person_ids,
    )
    keys = [f"aureus:{member}" for member in person_ids]
    keys.extend(f"maibot:{instance}:{key}" for instance, key in rows)
    return tuple(dict.fromkeys(keys))


def mapped_subjects(conn: sqlite3.Connection, group: Sequence[int]) -> tuple[tuple[str, str], ...]:
    """Return imported subjects only for owners that retain an account."""
    if not group:
        return ()
    placeholders = ",".join("?" for _ in group)
    return tuple(
        (row["instance"], row["person_key"])
        for row in conn.execute(
            f"""SELECT instance, person_key FROM historical_person_keys mapping
            WHERE person_id IN ({placeholders}) AND EXISTS (
                SELECT 1 FROM accounts WHERE accounts.person_id = mapping.person_id
            ) ORDER BY instance, person_key""",
            group,
        )
    )
