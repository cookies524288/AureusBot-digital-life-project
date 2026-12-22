"""Resolve effective profiles and linked speakers in the same read snapshot."""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from aureus.common.sqlite import open_connection, read_only_connection
from aureus.people import history, profile_editing, profile_reading, profile_refresh
from aureus.people.history import HistoricalEntry
from aureus.people.person import Person
from aureus.people.profile_refresh import RefreshVisible

if TYPE_CHECKING:
    from aureus.people.directory import PeopleDirectory


class ProfileRecall:
    """Resolve effective profiles and linked speakers in the same read snapshot."""

    def __init__(self, directory: "PeopleDirectory") -> None:
        self._directory = directory

    def profile_for_account(
        self,
        platform: str,
        account_id: str,
        *,
        use_local_aliases: bool,
        use_local_content: bool,
    ) -> tuple[Person, HistoricalEntry] | None:
        """Read the effective reply profile for a contact account."""
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            person = self._directory.find(platform, account_id, connection=conn)
            if person is None or person.is_user:
                return None
            entries = history.for_recall(
                conn,
                person.id,
                1,
                self._directory._clock.now().timestamp(),
                use_local_aliases=use_local_aliases,
                use_local_content=use_local_content,
            )
            return (person, entries[0]) if entries else None

    def visible_profile_sections(
        self, person_id: int, *, refresh_visible: RefreshVisible | None = None
    ) -> list[str]:
        """Read effective summary sections without disclosing raw records or evidence."""
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            return profile_editing.visible_profile_sections(
                conn,
                person_id,
                self._directory._clock.now(),
                refresh_visible or self._directory.profile_refresh_visible,
            )

    def unique_profile_names(self, names: Sequence[str]) -> dict[str, int]:
        """Match exact, unambiguous topics without assigning a speaker identity."""
        if not names:
            return {}
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            rows = conn.execute(
                f"""SELECT name, min(id) FROM people
                    WHERE name IN ({",".join("?" for _ in names)})
                      AND EXISTS (SELECT 1 FROM accounts WHERE accounts.person_id = people.id)
                    GROUP BY name HAVING count(*) = 1""",
                names,
            )
            return dict(rows)

    def recall_profile_summaries(
        self, person_ids: Sequence[int] | None = None, *, use_local_content: bool = True
    ) -> list[tuple[int, str, str]]:
        """Batch effective profile summaries for the memory index."""
        if person_ids is not None and not person_ids:
            return []
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            condition = ""
            if person_ids is not None:
                condition = f" WHERE id IN ({','.join('?' for _ in person_ids)})"
            people = conn.execute(
                f"SELECT id, name FROM people{condition} ORDER BY id",
                () if person_ids is None else person_ids,
            ).fetchall()
            sections = profile_editing.visible_profile_sections_many(
                conn,
                [row["id"] for row in people],
                self._directory._clock.now(),
                self._directory.profile_refresh_visible,
                use_local_content=use_local_content,
            )
        return [
            (row["id"], row["name"], summary)
            for row in people
            if (summary := "；".join(sections[row["id"]]))
        ]

    def platform_profiles(
        self,
        person_id: int,
        *,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        refresh_visible: RefreshVisible | None = None,
    ) -> tuple[history.PersonPlatformProfile, ...]:
        """Resolve linked accounts and permitted profiles in one snapshot."""
        self._directory._require_open()
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            return profile_reading.platform_profiles(
                conn,
                self._directory.linked_person_ids(person_id, connection=conn),
                self._directory._clock.now().timestamp(),
                use_local_aliases=use_local_aliases,
                use_local_content=use_local_content,
                refresh_visible=refresh_visible or self._directory.profile_refresh_visible,
            )

    def recall_group(
        self,
        person_id: int,
        *,
        limit: int,
        current_platform: str | None = None,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        refresh_visible: RefreshVisible | None = None,
        include_linked: bool = True,
    ) -> history.PersonRecallGroup:
        """Read the speaker group and its authorized history in one snapshot."""
        self._directory._require_open()
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            person_ids = (
                self._directory.linked_person_ids(person_id, connection=conn)
                if include_linked
                else (person_id,)
            )
            refresh_visible = refresh_visible or self._directory.profile_refresh_visible
            if len(person_ids) > 1 or (
                refresh_visible is not None
                and profile_refresh.active_profile(conn, person_id, visible=refresh_visible)
                is not None
            ):
                return profile_reading.recall_group(
                    conn,
                    person_id,
                    person_ids,
                    limit,
                    self._directory._clock.now().timestamp(),
                    current_platform=current_platform,
                    use_local_aliases=use_local_aliases,
                    use_local_content=use_local_content,
                    refresh_visible=refresh_visible,
                )
            return history.PersonRecallGroup(
                person_ids,
                {},
                (),
                tuple(
                    self._directory.history_for(
                        person_id,
                        limit=limit,
                        use_local_aliases=use_local_aliases,
                        use_local_content=use_local_content,
                        connection=conn,
                    )
                ),
            )

    def recall_group_for_account(
        self,
        platform: str,
        account_id: str,
        *,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        include_linked: bool = True,
    ) -> tuple[Person, history.PersonRecallGroup] | None:
        """Resolve a registered speaker and their authorized profile in one snapshot."""
        self._directory._require_open()
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            person = self._directory.find(platform, account_id, connection=conn)
            if person is None:
                return None
            person_ids = (
                self._directory.linked_person_ids(person.id, connection=conn)
                if include_linked
                else (person.id,)
            )
            return person, profile_reading.recall_group(
                conn,
                person.id,
                person_ids,
                1,
                self._directory._clock.now().timestamp(),
                current_platform=platform,
                use_local_aliases=use_local_aliases,
                use_local_content=use_local_content,
                refresh_visible=self._directory.profile_refresh_visible,
            )
