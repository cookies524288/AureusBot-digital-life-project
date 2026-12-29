"""Inbox message definitions shared by migrations and the standalone store."""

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

# The separate rowid tracks intake order even when an older message is heard later.
HEARD_OBJECTS = {
    ("table", "inbox_heard"): """CREATE TABLE inbox_heard (
        message_id INTEGER NOT NULL UNIQUE REFERENCES inbox_messages(id)
    )""",
    ("trigger", "inbox_heard_removed"): """CREATE TRIGGER inbox_heard_removed
    AFTER DELETE ON inbox_messages
    BEGIN DELETE FROM inbox_heard WHERE message_id = OLD.id; END""",
    ("trigger", "inbox_heard_withdrawn"): """CREATE TRIGGER inbox_heard_withdrawn
    AFTER UPDATE OF direction ON inbox_messages WHEN NEW.direction != 'incoming'
    BEGIN DELETE FROM inbox_heard WHERE message_id = OLD.id; END""",
}
