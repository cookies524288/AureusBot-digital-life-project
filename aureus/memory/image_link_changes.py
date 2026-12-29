"""Keep image edge versions in step with V2 owners (D524).

Adapted from A_Memorix 2.0.0, core/storage/metadata_image.py (AGPL-3.0),
invalidate_image_memory_links and restore_image_memory_links. Invalidate by
exact support, preserving independent evidence and operator overrides.
See THIRD_PARTY.md.
"""

from sqlite3 import Connection

_SUPPORTS = "SELECT observation FROM memory_fact_supports WHERE fact_id=?"
_STATEMENTS = f"""SELECT observation_id FROM memory_image_links
    WHERE support_key IN ({_SUPPORTS}) AND target_type='fact'"""


def rekey_support(conn: Connection, fact: int, previous: str, current: str) -> None:
    """Follow D516's first verified person binding, including prior unlink decisions."""
    conn.execute(
        """UPDATE memory_image_observations SET owner_ref=?,content_digest=?,revision=revision+1
           WHERE owner_ref=? AND id IN (
               SELECT observation_id FROM memory_image_links WHERE support_key=?
           )""",
        (current, current, previous, previous),
    )
    conn.execute(
        "UPDATE memory_image_links SET support_key=?,revision=revision+1 WHERE support_key=?",
        (current, previous),
    )
    conn.execute(
        """UPDATE memory_image_pending_links SET support_key=?
           WHERE target_type='fact' AND target_id=? AND support_key=?""",
        (current, str(fact), previous),
    )


def touch_links(conn: Connection, kind: str, identifier: int) -> None:
    """Expire previous handles without changing independent image maintenance decisions."""
    if kind == "summary":
        conn.execute(
            f"UPDATE memory_image_links SET revision=revision+1 WHERE support_key IN ({_SUPPORTS})",
            (identifier,),
        )
    elif kind == "summary_delta":
        conn.execute(
            """UPDATE memory_image_links SET revision=revision+1
               WHERE target_type IN ('summary','episode') AND target_id=?""",
            (str(identifier),),
        )


def supersede_assertions(conn: Connection, fact: int, *, undo: bool = False) -> None:
    """Retire only the replaced human observations. A later manual correction wins."""
    prior, state = ("superseded", "active") if undo else ("active", "superseded")
    conn.execute(
        f"""UPDATE memory_image_observations SET state=?,revision=revision+1
            WHERE id IN ({_STATEMENTS}) AND state=? AND superseded_by IS NULL
              AND kind IN ('user_statement','correction') AND confirmation='reported'""",
        (state, fact, prior),
    )
    touch_links(conn, "summary", fact)


def drop_fact_links(conn: Connection, fact: int) -> None:
    """Drop derived edges before V2 deletes the last pointers to these support keys."""
    conn.execute(
        f"""UPDATE memory_image_observations SET state='invalid',evidence='{{}}',
            revision=revision+1 WHERE id IN ({_STATEMENTS})
            AND kind IN ('user_statement','correction') AND confirmation='reported'""",
        (fact,),
    )
    conn.execute(f"DELETE FROM memory_image_links WHERE support_key IN ({_SUPPORTS})", (fact,))
    conn.execute(
        "DELETE FROM memory_image_pending_links WHERE target_type='fact' AND target_id=?",
        (str(fact),),
    )
