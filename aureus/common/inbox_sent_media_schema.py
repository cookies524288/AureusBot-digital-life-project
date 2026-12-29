"""D520 Inbox associations shared by standalone initialization and migration 0040."""

from sqlite3 import Connection

from .sqlite_script import normalize_sql

SENT_MEDIA_OBJECTS = {
    ("table", "inbox_sent_media"): """CREATE TABLE inbox_sent_media (
        message_id INTEGER NOT NULL REFERENCES inbox_messages(id) ON DELETE CASCADE,
        component_position INTEGER NOT NULL CHECK (component_position >= 0),
        kind TEXT NOT NULL CHECK (kind IN ('sticker','resend','asset')),
        digest TEXT NOT NULL CHECK (length(digest) = 64 AND digest NOT GLOB '*[^a-f0-9]*'
                                    AND instr(digest, char(0)) = 0),
        source_inbox_id INTEGER REFERENCES inbox_messages(id) ON DELETE CASCADE,
        source_file_id TEXT,
        source_position INTEGER,
        asset_name TEXT,
        PRIMARY KEY (message_id, component_position),
        CHECK (
            (kind = 'sticker' AND asset_name IS NULL AND source_inbox_id IS NULL
             AND source_file_id IS NULL AND source_position IS NULL)
            OR (kind IN ('resend','sticker') AND asset_name IS NULL
                AND source_inbox_id IS NOT NULL AND source_inbox_id > 0
                AND source_inbox_id < message_id
                AND source_file_id IS NOT NULL AND length(trim(source_file_id)) BETWEEN 1 AND 256
                AND source_file_id NOT GLOB '*[/:\\]*' AND instr(source_file_id, char(0)) = 0
                AND source_position IS NOT NULL AND source_position >= 0)
            OR (kind = 'asset' AND source_inbox_id IS NULL AND source_file_id IS NULL
                AND source_position IS NULL AND asset_name IS NOT NULL
                AND length(asset_name) BETWEEN 5 AND 101 AND asset_name NOT GLOB '[. ]*'
                AND asset_name NOT GLOB '*[/:\\]*' AND instr(asset_name, char(0)) = 0
                AND (lower(substr(asset_name, -4)) IN ('.png','.jpg','.gif')
                     OR lower(substr(asset_name, -5)) IN ('.jpeg','.webp')))
        )
    ) STRICT""",
    ("index", "idx_inbox_sent_media_source"): """CREATE INDEX idx_inbox_sent_media_source
        ON inbox_sent_media(source_inbox_id)""",
    # The shared runtime writer need not have foreign key enforcement enabled.
    ("trigger", "inbox_sent_media_removed"): """CREATE TRIGGER inbox_sent_media_removed
    AFTER DELETE ON inbox_messages
    BEGIN
        DELETE FROM inbox_sent_media WHERE message_id = OLD.id OR source_inbox_id = OLD.id;
    END""",
    ("trigger", "inbox_sent_media_changed"): """CREATE TRIGGER inbox_sent_media_changed
    AFTER UPDATE OF direction, conversation_id, message_id, sender_id, visibility, trust,
        content, components, attachments, quoted_message_id, source_message_id, source_timestamp,
        mentioned, sender_group_title, sender_group_level ON inbox_messages
    WHEN OLD.direction != NEW.direction OR OLD.conversation_id != NEW.conversation_id
        OR OLD.message_id != NEW.message_id OR OLD.sender_id != NEW.sender_id
        OR OLD.visibility != NEW.visibility OR OLD.trust != NEW.trust
        OR OLD.content != NEW.content OR OLD.components != NEW.components
        OR OLD.attachments != NEW.attachments OR OLD.mentioned != NEW.mentioned
        OR OLD.quoted_message_id IS NOT NEW.quoted_message_id
        OR OLD.source_message_id IS NOT NEW.source_message_id
        OR OLD.source_timestamp IS NOT NEW.source_timestamp
        OR OLD.sender_group_title IS NOT NEW.sender_group_title
        OR OLD.sender_group_level IS NOT NEW.sender_group_level
    BEGIN
        DELETE FROM inbox_sent_media WHERE message_id = OLD.id OR source_inbox_id = OLD.id;
    END""",
}


def initialize_sent_media_schema(database: Connection) -> None:
    """Recognize an earlier standalone open, including its constraints and triggers."""
    for key, sql in SENT_MEDIA_OBJECTS.items():
        row = database.execute(
            "SELECT type,sql FROM sqlite_master WHERE name=? COLLATE NOCASE", (key[1],)
        ).fetchone()
        if row is None:
            database.execute(sql)
        elif row[0] != key[0] or normalize_sql(row[1]) != normalize_sql(sql):
            raise ValueError(f"Unexpected {key[0]} definition for {key[1]}")
