"""Verify and update robot marks on registered contacts."""

import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from aureus.common.sqlite import write_transaction
from aureus.people.person import RobotMark

if TYPE_CHECKING:
    from aureus.people.directory import PeopleDirectory

MarkSource = Literal["planner", "maintainer"]


class RobotMarks:
    """Verify and update robot marks on registered contacts."""

    def __init__(self, directory: "PeopleDirectory") -> None:
        self._directory = directory

    def is_robot(self, person_id: int, *, connection: sqlite3.Connection | None = None) -> bool:
        """Check the person in the supplied transaction or the directory read connection."""
        return (connection if connection is not None else self._directory._require_open()).execute(
            "SELECT 1 FROM robot_marks WHERE person_id = ?", (person_id,)
        ).fetchone() is not None

    def is_robot_account(
        self, platform: str, account_id: str, connection: sqlite3.Connection | None = None
    ) -> bool:
        """Check the registered platform account independently of its display name."""
        return (connection if connection is not None else self._directory._require_open()).execute(
            "SELECT 1 FROM accounts JOIN robot_marks USING(person_id) "
            "WHERE platform = ? AND account_id = ?",
            (platform, account_id),
        ).fetchone() is not None

    def robot_marks(self) -> dict[int, RobotMark]:
        """Read current marks with verification status and provenance."""
        return {
            row[0]: RobotMark(row[0], datetime.fromisoformat(row[1]), row[2], bool(row[3]), row[4])
            for row in self._directory._require_open().execute(
                "SELECT person_id, marked_at, marked_by, verified, reason FROM robot_marks"
            )
        }

    def mark_robot(self, person_id: int, *, by: MarkSource, verified: bool, reason: str) -> bool:
        """Apply a mark while reserving verification for the maintainer."""
        self._directory._require_open()
        with write_transaction(self._directory._db_path, operation="people.mark_robot") as conn:
            return self.change_robot(
                conn, person_id, robot=True, by=by, verified=verified, reason=reason
            )

    def change_robot(
        self,
        conn: sqlite3.Connection,
        person_id: int,
        *,
        robot: bool,
        by: MarkSource,
        verified: bool,
        reason: str,
    ) -> bool:
        """Update a mark in the caller’s transaction."""
        if not robot:
            return (
                conn.execute(
                    "DELETE FROM robot_marks WHERE person_id = ? "
                    "AND (verified = 0 OR ? = 'maintainer')",
                    (person_id, by),
                ).rowcount
                == 1
            )
        if verified and by != "maintainer":
            return False
        changed = conn.execute(
            "INSERT INTO robot_marks(person_id, marked_at, marked_by, verified, reason) "
            "SELECT id, ?, ?, ?, ? FROM people WHERE id = ? AND kind = 'contact' "
            "ON CONFLICT(person_id) DO UPDATE SET marked_at=excluded.marked_at, "
            "marked_by=excluded.marked_by, verified=excluded.verified, reason=excluded.reason "
            "WHERE excluded.marked_by='maintainer' AND "
            "(marked_by != excluded.marked_by OR verified != excluded.verified)",
            (self._directory._now(), by, int(verified), reason, person_id),
        )
        return changed.rowcount == 1

    def unmark_robot(self, person_id: int, *, by: MarkSource) -> bool:
        """Allow the planner to remove only unverified marks."""
        self._directory._require_open()
        with write_transaction(self._directory._db_path, operation="people.unmark_robot") as conn:
            return self.change_robot(conn, person_id, robot=False, by=by, verified=False, reason="")

    def robot_is_verified(self, conn: sqlite3.Connection, person_id: int) -> bool:
        """Check maintainer verification in the same transaction as the proposed change."""
        return (
            conn.execute(
                "SELECT 1 FROM robot_marks WHERE person_id = ? AND verified = 1", (person_id,)
            ).fetchone()
            is not None
        )
