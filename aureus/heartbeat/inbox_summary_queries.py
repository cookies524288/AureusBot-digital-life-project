"""Read summary evidence and filter legacy inbox history by original source."""

import json
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
from sqlite3 import Connection

from aureus.common.sqlite import open_connection, read_only_connection

from .inbox_queries import (
    _KEY,
    _MESSAGES,
    _SUMMARY_MESSAGE,
    ConversationKey,
    InboxMessage,
    _conversation,
    _message,
)
from .perception import VisibilityScope


class InboxSummaryQueries:
    """Keep platform IDs and timeline exclusions separate from evidence sequence numbers."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def summary_scopes(
        self,
        after_id: int = 0,
        *,
        connection: Connection | None = None,
        through: int = 2**63 - 1,
    ) -> list[tuple[ConversationKey, VisibilityScope]]:
        """List eligible conversations and visibility scopes without reading message bodies."""
        if connection is None:
            with closing(open_connection(self._path)) as database:
                return self.summary_scopes(after_id, connection=database, through=through)
        rows = connection.execute(
            f"""
            SELECT c.*, m.visibility FROM inbox_messages m
            JOIN inbox_conversations c ON c.id = m.conversation_id
            WHERE m.id>? AND m.id<=? AND {_SUMMARY_MESSAGE}
            GROUP BY c.id, m.visibility ORDER BY min(m.id)
            """,
            (after_id, through),
        ).fetchall()
        return [(_conversation(row), VisibilityScope(row["visibility"])) for row in rows]

    def summary_sequences(
        self,
        connection: Connection,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        after_id: int,
        through: int,
    ) -> Iterator[int]:
        """Project only eligible IDs for operator counts, without loading chat bodies."""
        rows = connection.execute(
            f"""SELECT m.id FROM inbox_messages m
                JOIN inbox_conversations c ON c.id=m.conversation_id
                WHERE {_KEY} AND {_SUMMARY_MESSAGE} AND m.visibility=? AND m.id>? AND m.id<=?
                ORDER BY m.id""",
            (*conversation.parameters(), visibility, after_id, through),
        )
        return (row[0] for row in rows)

    def summary_window(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        after_id: int,
        limit: int,
        *,
        connection: Connection | None = None,
    ) -> tuple[InboxMessage, ...]:
        """Read one ordered window, optionally within the caller's memory transaction."""
        if connection is None:
            with closing(open_connection(self._path)) as database:
                return self.summary_window(
                    conversation, visibility, after_id, limit, connection=database
                )
        rows = connection.execute(
            f"""{_MESSAGES} WHERE {_KEY} AND {_SUMMARY_MESSAGE}
                AND m.visibility=? AND m.id>?
                ORDER BY m.id LIMIT ?""",
            (*conversation.parameters(), visibility, after_id, limit),
        )
        return tuple(_message(row, history_notes=True) for row in rows)

    def summary_evidence(
        self,
        connection: Connection,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        sequence: int,
        message_id: str,
    ) -> InboxMessage | None:
        """Locate the original evidence in the supplied transaction."""
        row = connection.execute(
            f"""{_MESSAGES} WHERE {_KEY} AND {_SUMMARY_MESSAGE} AND m.visibility=?
            AND m.id=? AND m.message_id=?""",
            (*conversation.parameters(), visibility, sequence, message_id),
        ).fetchone()
        return _message(row) if row is not None else None

    def summary_before(
        self,
        connection: Connection,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        before: int,
        limit: int,
    ) -> tuple[InboxMessage, ...]:
        """Read adjacent context in descending order, with the same visibility as the target."""
        rows = connection.execute(
            f"""{_MESSAGES} WHERE {_KEY} AND {_SUMMARY_MESSAGE}
                AND m.visibility=? AND m.id<? ORDER BY m.id DESC LIMIT ?""",
            (*conversation.parameters(), visibility, before, limit),
        )
        return tuple(_message(row, history_notes=True) for row in rows)

    def summary_link(
        self,
        connection: Connection,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        before: int,
        message_id: str,
    ) -> InboxMessage | None:
        """Only an unambiguous same-route original can resolve a quote or a recipient."""
        rows = connection.execute(
            f"""{_MESSAGES} WHERE {_KEY} AND {_SUMMARY_MESSAGE}
                AND m.visibility=? AND m.id<? AND m.message_id=? LIMIT 2""",
            (*conversation.parameters(), visibility, before, message_id),
        ).fetchall()
        return _message(rows[0], history_notes=True) if len(rows) == 1 else None

    def existing_message_ids(self, conversation: ConversationKey, ids: Iterable[str]) -> set[str]:
        """Find canonical or excluded platform IDs on this exact route."""
        encoded = json.dumps(tuple(ids))
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"""SELECT m.message_id FROM inbox_messages m
                JOIN inbox_conversations c ON c.id = m.conversation_id WHERE {_KEY}
                AND m.message_id IN (SELECT value FROM json_each(?))
                UNION SELECT source_key FROM inbox_history_exclusions
                WHERE scope = ? AND source IN ('platform','recalled')
                AND source_key IN (SELECT value FROM json_each(?))""",
                (*conversation.parameters(), encoded, conversation.language_scope_key(), encoded),
            ).fetchall()
        return {row[0] for row in rows}

    def excluded_timeline_ids(self, conversation: ConversationKey, ids: Iterable[int]) -> set[int]:
        """Find legacy timeline IDs excluded from this conversation."""
        with read_only_connection(self._path) as database:
            return {
                int(row[0])
                for row in database.execute(
                    """SELECT source_key FROM inbox_history_exclusions
                       WHERE scope = ? AND source = 'timeline'
                       AND source_key IN (SELECT CAST(value AS TEXT) FROM json_each(?))""",
                    (conversation.language_scope_key(), json.dumps(tuple(ids))),
                )
            }
