"""D363 收件箱普通图片归档的数据库对象。"""

from sqlite3 import Connection

MEDIA_OBJECTS = {
    ("table", "inbox_media_assets"): """CREATE TABLE inbox_media_assets (
        digest TEXT PRIMARY KEY, mime TEXT NOT NULL, size INTEGER NOT NULL,
        available INTEGER NOT NULL, saved_at TEXT NOT NULL
    )""",
    ("table", "inbox_media_links"): """CREATE TABLE inbox_media_links (
        message_id INTEGER NOT NULL REFERENCES inbox_messages(id), position INTEGER NOT NULL,
        file_id TEXT NOT NULL, digest TEXT NOT NULL REFERENCES inbox_media_assets(digest),
        PRIMARY KEY(message_id, position)
    )""",
    (
        "index",
        "idx_inbox_media_digest",
    ): "CREATE INDEX idx_inbox_media_digest ON inbox_media_links(digest)",
    (
        "trigger",
        "inbox_media_removed",
    ): """CREATE TRIGGER inbox_media_removed AFTER DELETE ON inbox_messages
    BEGIN DELETE FROM inbox_media_links WHERE message_id=OLD.id; END""",
    (
        "trigger",
        "inbox_media_changed",
    ): """CREATE TRIGGER inbox_media_changed AFTER UPDATE OF direction,
    attachments ON inbox_messages
    BEGIN DELETE FROM inbox_media_links WHERE message_id=NEW.id AND (
        NEW.direction='recalled' OR json_extract(NEW.attachments, '$[' || position || ']')
            IS NOT json_extract(OLD.attachments, '$[' || position || ']')); END""",
}


def initialize_media_schema(connection: Connection) -> None:
    """建立普通图片归档表及消息关联。"""
    for (kind, _), sql in MEDIA_OBJECTS.items():
        prefix = f"CREATE {kind.upper()} "
        connection.execute(sql.replace(prefix, prefix + "IF NOT EXISTS ", 1))
