"""Resolve whether an original still needs a paid proposal (D525)."""

from sqlite3 import Connection

from aureus.memory.image_occurrences import ImageWitness
from aureus.memory.summary_exclusions import message_key
from aureus.memory.summary_work import Partition, progress


def needs_proposal(conn: Connection, witness: ImageWitness, *, historical: bool = False) -> bool:
    """Existing testimony needs only a local join, even if its old path list was empty."""
    where = witness.location
    if where.family != "inbox" or witness.origin != "received" or witness.kind != "image":
        return False
    scope = where.owner_key, witness.visibility
    if not historical and progress(conn, Partition("inbox", scope)).resolved < int(where.row_id):
        return False
    key = message_key(scope, [witness.message_id])
    if conn.execute(
        """SELECT 1 FROM memory_fact_supports
           WHERE route=? AND visibility=? AND json_extract(locations,'$[0][0]')=?
           UNION ALL SELECT 1 FROM memory_exclusions WHERE kind='summary' AND source_key=?
           UNION ALL SELECT 1 FROM memory_support_exclusions WHERE source_key=?
           LIMIT 1""",
        (*scope, int(where.row_id), key, key),
    ).fetchone():
        return False
    return not conn.execute(
        """SELECT 1 FROM memory_image_occurrences o
           WHERE o.location_key=? AND o.source_revision=? AND o.binding_revision=? AND (
               EXISTS(SELECT 1 FROM memory_image_observations v
                      WHERE v.occurrence_id=o.id AND v.kind IN ('manual','correction')
                      AND v.state IN ('active','disabled'))
               OR EXISTS(SELECT 1 FROM memory_image_links l WHERE l.occurrence_id=o.id
                         AND l.state IN ('active','disabled','unlinked')))
           LIMIT 1""",
        (where.key, witness.source_revision, witness.binding_revision),
    ).fetchone()
