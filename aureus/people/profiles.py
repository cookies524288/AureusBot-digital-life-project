"""Browse and maintain source-bound profiles and local alias overrides."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from aureus.common.sqlite import open_connection, read_only_connection, write_transaction
from aureus.people import history, profile_aliases, profile_editing
from aureus.people.history import HistoricalEntry
from aureus.people.profile_aliases import ProfileAliases
from aureus.people.profile_maintenance import ProfileEdit, ProfileSource
from aureus.people.profile_refresh import RefreshVisible

if TYPE_CHECKING:
    from aureus.people.directory import PeopleDirectory


class Profiles:
    """Browse and maintain source-bound profiles and local alias overrides."""

    def __init__(self, directory: "PeopleDirectory") -> None:
        self._directory = directory

    def browse_profiles(self, query: str, offset: int, limit: int) -> list[HistoricalEntry]:
        """Read one page of imported profiles."""
        rows, _total = self.browse_profiles_page(query, offset, limit)
        return rows

    def browse_profiles_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[list[HistoricalEntry], int]:
        """Return matching profiles and their total count."""
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            return history.browse_profiles(conn, query, offset, limit)

    def browse_profile_resources(
        self,
        query: str,
        offset: int,
        limit: int,
        *,
        include_versions: bool = True,
        refresh_visible: RefreshVisible | None = None,
    ) -> tuple[list[dict[str, object]], int]:
        """List bound profiles and cap visible versions per person."""
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            return history.browse_profile_resources(
                conn,
                query,
                offset,
                limit,
                include_versions=include_versions,
                refresh_visible=refresh_visible or self._directory.profile_refresh_visible,
            )

    def profile_alias_details(self, profile_id: int) -> ProfileAliases | None:
        """Read aliases only for an account-bound source."""
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            return history.profile_alias_details(
                conn, profile_id, self._directory._clock.now().timestamp()
            )

    def profile_details(
        self, source: ProfileSource, active: Callable[[], bool]
    ) -> dict[str, object] | None:
        """Load the effective profile for a bound source group."""
        with read_only_connection(self._directory._db_path, opener=open_connection) as conn:
            return profile_editing.profile_details(
                conn, source, self._directory._clock.now(), active
            )

    def preview_profile(
        self,
        source: ProfileSource,
        edit: ProfileEdit,
        active: Callable[[], bool],
    ) -> dict[str, object] | None:
        """Prepare a versioned local override for the selected source."""
        with write_transaction(
            self._directory._db_path, operation="people.profile_preview"
        ) as conn:
            return profile_editing.preview_profile(
                conn, source, edit, self._directory._clock.now(), active
            )

    def change_profile(self, plan: str, active: Callable[[], bool], *, undo: bool) -> bool:
        """Apply or undo a profile override after validating the preview."""
        with write_transaction(self._directory._db_path, operation="people.profile_change") as conn:
            return profile_editing.change_profile(
                conn, plan, self._directory._clock.now(), active, undo=undo
            )

    def set_profile_aliases(
        self, profile_id: int, aliases: list[str] | None
    ) -> ProfileAliases | None:
        """Replace the alias override or clear it with None."""
        normalized = None if aliases is None else profile_aliases.normalize_aliases(aliases)
        with write_transaction(
            self._directory._db_path, operation="people.profile_aliases"
        ) as conn:
            return history.profile_alias_details(
                conn,
                profile_id,
                self._directory._clock.now().timestamp(),
                write=True,
                aliases=normalized,
            )
