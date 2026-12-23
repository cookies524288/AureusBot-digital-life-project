"""Check rolling-summary dependencies and archive a complete frozen batch (D499)."""

import json
from dataclasses import dataclass
from sqlite3 import Connection

from aureus.timeline.focus_memory import FocusActivityRow, FocusItemKey, FocusMemoryStore
from aureus.timeline.qzone_exclusions import unavailable_threads_sql

SUMMARY_PROJECTION = 1


class ArchiveChangedError(Exception):
    """An admitted source or its predecessor changed while the organ was running."""


def observations_available(
    connection: Connection, after: int, rebuilt: list[int], extra: list[int]
) -> bool:
    """Check the inherited chain plus only the surviving observations of a rebuilt batch."""
    return (
        connection.execute(
            f"""WITH hidden AS ({unavailable_threads_sql(connection)})
            SELECT 1 FROM hidden h JOIN timeline t
            ON t.event_type='qzone_feed_read'
            AND json_extract(t.metadata,'$.account_id')=h.account_id
            AND json_extract(t.metadata,'$.id')=h.feed_id
            WHERE t.id IN (SELECT value FROM json_each(?) UNION ALL
                SELECT record_id FROM working_memory_focus_archive
                WHERE summary_id>? AND source_kind='timeline') LIMIT 1""",
            (json.dumps([*rebuilt, *extra]), after),
        ).fetchone()
        is None
    )


@dataclass(slots=True)
class FocusArchive:
    """The writer validates just the frozen selection. Newer arrivals stay pending."""

    previous_id: int
    revision: int | None
    keys: list[FocusItemKey]
    group_sizes: list[int]
    recovered: int | None
    activities: list[FocusActivityRow]
    zone_after: int | None
    rebuilt: list[int]
    observations: list[int]

    def metadata(self) -> dict[str, object]:
        """Persist archive boundaries even if a later cleanup removes individual keys."""
        return {
            "summary_projection": SUMMARY_PROJECTION,
            "group_sizes": self.group_sizes,
            "activity_ids": [item["id"] for item in self.activities],
            **({"archive_id": self.recovered} if self.recovered is not None else {}),
            **({"zone_after": self.zone_after} if self.zone_after is not None else {}),
            **({"zone_rebuilt": self.rebuilt} if self.rebuilt else {}),
        }

    def publish(self, connection: Connection, store: FocusMemoryStore) -> None:
        """Called after the summary INSERT. A stale input rolls the INSERT back as well."""
        previous = connection.execute(
            "SELECT id FROM timeline WHERE id<last_insert_rowid() "
            "AND event_type='working_memory_summary' AND json_extract(metadata,'$.source')='focus' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if (previous[0] if previous else 0) != self.previous_id:
            raise ArchiveChangedError
        if (
            self.revision is not None
            and connection.execute(
                "SELECT 1 FROM inbox_history_exclusions "
                "WHERE rowid>? AND source!='recalled' LIMIT 1",
                (self.revision,),
            ).fetchone()
        ):
            raise ArchiveChangedError
        if self.zone_after is not None and not observations_available(
            connection, self.zone_after, self.rebuilt, self.observations
        ):
            raise ArchiveChangedError
        if self.activities and self.activities != store.read_activities(
            connection, ids=[item["id"] for item in self.activities]
        ):
            raise ArchiveChangedError
        if self.recovered is not None:
            saved = connection.execute(
                "SELECT source_kind,record_id FROM working_memory_focus_archive "
                "WHERE summary_id=? ORDER BY rowid",
                (self.recovered,),
            )
            if [tuple(row) for row in saved] != self.keys:
                raise ArchiveChangedError
            return
        if connection.execute(
            """SELECT 1 FROM json_each(?) k LEFT JOIN working_memory_focus_items i
                   ON i.source_kind=json_extract(k.value,'$[0]')
                   AND i.record_id=json_extract(k.value,'$[1]')
                   LEFT JOIN working_memory_focus_archive a USING(source_kind,record_id)
                   WHERE i.record_id IS NULL OR a.record_id IS NOT NULL LIMIT 1""",
            (json.dumps(self.keys),),
        ).fetchone():
            raise ArchiveChangedError
        store.archive_for_appended_summary(connection, self.keys)
