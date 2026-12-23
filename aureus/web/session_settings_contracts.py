"""Session settings and the complete note history returned to the console."""

from typing_extensions import TypedDict

from aureus.common.qq_moderation import Moderation


class SessionNote(TypedDict):
    """An active note with its origin and supporting evidence."""

    id: int
    scope_key: str
    content: str
    source: str
    reason: str
    evidence_ref: str
    created_at: str
    updated_at: str


class SessionNoteAudit(TypedDict):
    """Stored note edit, including optional before and after text."""

    id: int
    scope_key: str
    action: str
    actor: str
    note_id: int | None
    before_content: str | None
    after_content: str | None
    reason: str
    evidence_ref: str
    recorded_at: str


class SessionSettingsResponse(TypedDict):
    """Session rules, retained notes and the separate moderation grant."""

    enabled: bool
    manual_prompt: str
    notes_locked: bool
    learning_enabled: bool
    notes: list[SessionNote]
    audit: list[SessionNoteAudit]
    moderation: Moderation


class SessionNoteReceipt(TypedDict):
    """Identifier returned by a successful note change."""

    id: int
