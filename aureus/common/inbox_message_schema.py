"""Inbox message columns and index predicates shared by migration 0024 and the store."""

# Keep the historical ALTER order so upgraded inboxes still match the import schema.
ADD_ATTACHMENTS = "ALTER TABLE inbox_messages ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'"
ADD_DIRECTION = "ALTER TABLE inbox_messages ADD COLUMN direction TEXT NOT NULL DEFAULT 'incoming'"
ADD_SENDER_NICKNAME = "ALTER TABLE inbox_messages ADD COLUMN sender_nickname TEXT"

INCOMING_MESSAGE = "direction = 'incoming'"
USER_VISIBLE_MESSAGE = "visibility IN ('user_only', 'group', 'public')"
VISIBLE_INCOMING_INDEX = "inbox_messages_visible_incoming"
CREATE_VISIBLE_INCOMING_INDEX = (
    f"CREATE INDEX {VISIBLE_INCOMING_INDEX} ON inbox_messages (conversation_id) "
    f"WHERE {INCOMING_MESSAGE} AND {USER_VISIBLE_MESSAGE}"
)
