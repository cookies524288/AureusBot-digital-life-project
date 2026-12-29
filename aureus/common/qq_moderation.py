"""Per-account and group moderation grants (D462)."""

from typing import Literal

type Moderation = Literal["off", "mute", "kick", "kick_reject"]

MODERATION_SCHEMA = """CREATE TABLE qq_moderation (
    scope_key TEXT PRIMARY KEY,
    level TEXT NOT NULL CHECK(level IN ('off','mute','kick','kick_reject'))
)"""


def allows_moderation(level: Moderation, action: str, reject: bool = False) -> bool:
    """A kick never implies permission to refuse re-entry."""
    if action == "group_ban":
        return level in ("mute", "kick", "kick_reject")
    return action == "group_kick" and (level == "kick_reject" or (level == "kick" and not reject))
