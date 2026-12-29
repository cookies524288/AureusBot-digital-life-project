"""Read verified priority messages and mention counts without advancing cursors."""

import json
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from aureus.common.sqlite import open_connection, read_only_connection

from .inbox_queries import (
    _KEY,
    _MESSAGES,
    _UNREAD,
    ConversationKey,
    InboxMessage,
    _conversation,
    _message,
)
from .perception import TrustLevel


class InboxAttentionQueries:
    """Read attention pages from the same database as the inbox store."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def list_priority_unread(
        self,
        conversation: ConversationKey,
        sender_ids: Iterable[str],
        *,
        after_id: int | None = None,
        limit: int = 50,
    ) -> list[InboxMessage]:
        """Page verified priority messages in arrival order for this route."""
        senders = tuple(sender_ids)
        if not senders:
            return []
        placeholders = ", ".join("?" for _ in senders)
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"{_MESSAGES} WHERE {_KEY} AND {_UNREAD} AND m.id > ? "
                f"AND m.trust != ? AND m.sender_id IN ({placeholders}) ORDER BY m.id LIMIT ?",
                (*conversation.parameters(), after_id or 0, TrustLevel.UNVERIFIED, *senders, limit),
            ).fetchall()
        return [_message(row) for row in rows]

    def list_mentioned_unread(
        self,
        conversation: ConversationKey,
        *,
        after_id: int | None = None,
        limit: int = 50,
    ) -> list[InboxMessage]:
        """Page verified unread mentions in arrival order (D137)."""
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"{_MESSAGES} WHERE {_KEY} AND {_UNREAD} AND m.id > ? "
                "AND m.trust != ? AND m.mentioned = 1 ORDER BY m.id LIMIT ?",
                (*conversation.parameters(), after_id or 0, TrustLevel.UNVERIFIED, limit),
            ).fetchall()
        return [_message(row) for row in rows]

    def list_mention_conversations(
        self,
        limit: int = 5,
        *,
        pending_ids: Iterable[int] = (),
        special_accounts: Iterable[tuple[str, str]] = (),
    ) -> list[tuple[ConversationKey, str, int, int]]:
        """Count mentions and special contacts once, including pending messages."""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                """SELECT c.*, SUM(m.mentioned) AS mention_count,
                          COUNT(*) - SUM(m.mentioned) AS special_count
                   FROM inbox_messages m JOIN inbox_conversations c ON c.id = m.conversation_id
                   WHERE m.direction = 'incoming' AND m.trust != ?
                     AND (m.mentioned = 1 OR EXISTS (
                         SELECT 1 FROM json_each(?) AS account
                         WHERE json_extract(account.value, '$[0]') = c.platform
                           AND json_extract(account.value, '$[1]') = m.sender_id))
                     AND (m.id > COALESCE(c.last_read_id, 0)
                          OR m.id IN (SELECT value FROM json_each(?)))
                   GROUP BY c.id ORDER BY COUNT(*) DESC, MIN(m.id) LIMIT ?""",
                (
                    TrustLevel.UNVERIFIED,
                    json.dumps(tuple(special_accounts)),
                    json.dumps(tuple(pending_ids)),
                    limit,
                ),
            )
            return [
                (_conversation(row), row["name"], row["mention_count"], row["special_count"])
                for row in rows
            ]

    def list_attention_unread(
        self,
        conversation: ConversationKey,
        bound_senders: Iterable[str],
        *,
        special_senders: Iterable[str] = (),
        after: tuple[int, int] | None = None,
        limit: int = 50,
        through: int | None = None,
        min_timestamp: datetime | None = None,
        newest_contacts: bool = False,
    ) -> list[InboxMessage]:
        """Read owner messages before special contacts, mentions and quotes (D149).

        Args:
            conversation: Full conversation route.
            bound_senders: Owner accounts on this platform.
            special_senders: Special contacts on this platform.
            after: Last (priority rank, inbox ID), with owners at 0 and others at 1.
            limit: Maximum rows in this page.
            through: Optional inclusive upper bound on the inbox ID.
            min_timestamp: Optional lower bound on the message time for freshness.
            newest_contacts: Order non-owner priority rows by descending arrival ID (D453).

        Returns:
            Owner rows in ascending order followed by the selected priority order.
        """
        owners = tuple(bound_senders)
        senders = {*owners, *special_senders}
        after_rank, after_id = after if after is not None else (None, None)
        sort_id = "CASE WHEN identity_rank = 1 THEN -id ELSE id END" if newest_contacts else "id"
        if newest_contacts and after_rank == 1 and after_id is not None:
            after_id = -after_id
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"""WITH candidates AS (
                    SELECT m.*, c.platform, c.account_id, c.kind, c.recipient_id,
                           c.temporary_group_id, c.name, NOT ({_UNREAD}) AS is_read,
                           CASE WHEN m.sender_id IN (SELECT value FROM json_each(?))
                                THEN 0 ELSE 1 END AS identity_rank
                    FROM inbox_messages m JOIN inbox_conversations c ON c.id = m.conversation_id
                    WHERE {_KEY} AND {_UNREAD} AND m.trust != ?
                      AND (? IS NULL OR m.id <= ?)
                      AND (? IS NULL OR CASE WHEN m.source_timestamp IS NULL
                           THEN COALESCE(m.received_at, m.timestamp) >= ?
                           ELSE m.source_timestamp >= ? END)
                      AND (m.sender_id IN (SELECT value FROM json_each(?)) OR m.mentioned = 1
                           OR (m.quoted_message_id IS NOT NULL AND EXISTS (
                               SELECT 1 FROM inbox_messages own
                               WHERE own.conversation_id = m.conversation_id
                               AND own.message_id = m.quoted_message_id
                               AND own.direction = 'outgoing'
                               AND own.sender_id = c.account_id AND own.visibility = m.visibility)))
                )
                SELECT * FROM candidates
                WHERE ? IS NULL OR identity_rank > ? OR (identity_rank = ? AND {sort_id} > ?)
                ORDER BY identity_rank, {sort_id} LIMIT ?""",
                (
                    json.dumps(owners),
                    *conversation.parameters(),
                    TrustLevel.UNVERIFIED,
                    through,
                    through,
                    min_timestamp,
                    min_timestamp.astimezone(UTC).isoformat() if min_timestamp else None,
                    min_timestamp.timestamp() if min_timestamp else None,
                    json.dumps(tuple(senders)),
                    after_rank,
                    after_rank,
                    after_rank,
                    after_id,
                    limit,
                ),
            ).fetchall()
        return [_message(row) for row in rows]
