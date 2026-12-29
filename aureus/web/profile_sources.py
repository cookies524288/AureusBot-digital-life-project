"""Profile and summary access shared by the people and resource routes."""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.memory import SummaryScope
from aureus.people import PeopleDirectory


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfileSources:
    """Evaluate source permissions in the same snapshot as the profile read."""

    people: PeopleDirectory | None = None
    refresh: ProfileRefresh | None = None
    can_show_summary: Callable[[SummaryScope], bool] | None = None

    def refresh_visible(self, conn: sqlite3.Connection, row: sqlite3.Row) -> bool:
        """Hide refreshed profiles when the service or source grant is missing."""
        return (
            self.refresh is not None
            and self.can_show_summary is not None
            and self.refresh.visible(conn, row, self.can_show_summary)
        )
