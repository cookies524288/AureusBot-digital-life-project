"""持久收件箱的 SQLite 表结构、索引和旧版迁移。"""

from sqlite3 import Connection

from aureus.common.inbox_media_schema import initialize_media_schema
from aureus.common.inbox_message_schema import (
    ADD_ATTACHMENTS,
    ADD_DIRECTION,
    ADD_SENDER_NICKNAME,
    CREATE_VISIBLE_INCOMING_INDEX,
    HEARD_OBJECTS,
)
from aureus.common.inbox_sent_media_schema import initialize_sent_media_schema
from aureus.common.sqlite_script import execute_script

_SCHEMA = """
CREATE TABLE IF NOT EXISTS inbox_conversations (
    id INTEGER PRIMARY KEY, platform TEXT NOT NULL, account_id TEXT NOT NULL,
    kind TEXT NOT NULL, recipient_id TEXT NOT NULL, temporary_group_id TEXT NOT NULL,
    name TEXT NOT NULL, first_read_id INTEGER, last_read_id INTEGER,
    UNIQUE (platform, account_id, kind, recipient_id, temporary_group_id)
);
CREATE TABLE IF NOT EXISTS inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL, received_at TEXT,
    attachments TEXT NOT NULL DEFAULT '[]',
    components TEXT NOT NULL DEFAULT '[]',
    direction TEXT NOT NULL DEFAULT 'incoming',
    UNIQUE (conversation_id, message_id)
);
CREATE TABLE IF NOT EXISTS inbox_message_sequence (
    id INTEGER PRIMARY KEY CHECK (id = 1), high_water INTEGER NOT NULL
);
INSERT OR IGNORE INTO inbox_message_sequence SELECT 1, COALESCE(MAX(id), 0) FROM inbox_messages;
CREATE TRIGGER IF NOT EXISTS inbox_message_advance_sequence AFTER INSERT ON inbox_messages
BEGIN
    UPDATE inbox_message_sequence SET high_water = MAX(high_water, new.id) WHERE id = 1;
END;
CREATE TABLE IF NOT EXISTS inbox_history_exclusions (
    scope TEXT NOT NULL, source TEXT NOT NULL, source_key TEXT NOT NULL,
    PRIMARY KEY (scope, source, source_key)
);
CREATE TABLE IF NOT EXISTS inbox_history_cleanup_audit (
    proposal_id TEXT PRIMARY KEY, scope TEXT NOT NULL, visibility TEXT NOT NULL,
    cutoff TEXT NOT NULL, read_water INTEGER NOT NULL, inbox_water INTEGER NOT NULL,
    timeline_water INTEGER NOT NULL, originals INTEGER NOT NULL, timeline_only INTEGER NOT NULL,
    image_vectors INTEGER NOT NULL, confirmed_at TEXT NOT NULL
);
"""

# 旧库的 inbox_messages 可能还没有 direction；索引必须等列补齐后再建。
_INDEXES = """
CREATE INDEX IF NOT EXISTS inbox_messages_by_conversation
ON inbox_messages (conversation_id, id);
-- 会话列表按会话统计未读和最后一条；覆盖索引避免逐行回表，大收件箱从秒级降到百毫秒内（D129）。
CREATE INDEX IF NOT EXISTS inbox_messages_conversation_visibility
ON inbox_messages (conversation_id, id, direction, visibility);
-- 优先未读按会话查被点名的来信；部分索引只收需要的行，大收件箱也快（D137）。
CREATE INDEX IF NOT EXISTS inbox_messages_mentioned
ON inbox_messages (conversation_id, id) WHERE direction = 'incoming' AND mentioned = 1;
"""

_INVALIDATE_IMAGE_NOTES = """
CREATE TRIGGER IF NOT EXISTS inbox_image_notes_changed AFTER UPDATE OF attachments ON inbox_messages
WHEN OLD.attachments <> NEW.attachments
BEGIN
    UPDATE inbox_messages SET image_notes = (
        SELECT json_group_object(note.key, json(note.value)) FROM json_each(OLD.image_notes) note
        WHERE json_extract(OLD.attachments, '$[' || note.key || ']')
            IS json_extract(NEW.attachments, '$[' || note.key || ']')
    ) WHERE id = NEW.id;
END;
"""


def _migrate_read_range(database: Connection) -> None:
    # 库里原来的零散已处理记录由时间线中的入箱序号去重。游标只跨过连续已读。
    database.execute("""
        WITH boundaries AS MATERIALIZED (
            SELECT conversation_id, MIN(id) FILTER (WHERE is_read = 0) AS first_unread_id
            FROM inbox_messages GROUP BY conversation_id
        ), ranges AS MATERIALIZED (
            SELECT m.conversation_id, MIN(m.id) AS first_id, MAX(m.id) AS last_id
            FROM inbox_messages m JOIN boundaries b ON b.conversation_id = m.conversation_id
            WHERE b.first_unread_id IS NULL OR m.id < b.first_unread_id GROUP BY m.conversation_id
        )
        UPDATE inbox_conversations AS c SET first_read_id = r.first_id, last_read_id = r.last_id
        FROM ranges r WHERE c.id = r.conversation_id
    """)
    database.execute("DROP INDEX IF EXISTS inbox_messages_unread")
    database.execute("ALTER TABLE inbox_messages DROP COLUMN is_read")


def initialize_inbox_schema(database: Connection) -> None:
    """在调用方的写事务内建表并升级旧版收件箱。"""
    execute_script(database, _SCHEMA)
    columns = {column["name"] for column in database.execute("PRAGMA table_info(inbox_messages)")}
    if "attachments" not in columns:
        database.execute(ADD_ATTACHMENTS)
    if "direction" not in columns:
        database.execute(ADD_DIRECTION)
    if "components" not in columns:
        database.execute(
            "ALTER TABLE inbox_messages ADD COLUMN components TEXT NOT NULL DEFAULT '[]'"
        )
    if "received_at" not in columns:
        database.execute("ALTER TABLE inbox_messages ADD COLUMN received_at TEXT")
    if "image_notes" not in columns:
        database.execute(
            "ALTER TABLE inbox_messages ADD COLUMN image_notes TEXT NOT NULL DEFAULT '{}'"
        )
    if "sender_group_title" not in columns:
        database.execute("ALTER TABLE inbox_messages ADD COLUMN sender_group_title TEXT")
    if "sender_group_level" not in columns:
        database.execute("ALTER TABLE inbox_messages ADD COLUMN sender_group_level TEXT")
    if "sender_nickname" not in columns:
        database.execute(ADD_SENDER_NICKNAME)
    database.execute(_INVALIDATE_IMAGE_NOTES)
    if "is_read" in columns:
        database.execute("ALTER TABLE inbox_conversations ADD COLUMN first_read_id INTEGER")
        database.execute("ALTER TABLE inbox_conversations ADD COLUMN last_read_id INTEGER")
        _migrate_read_range(database)
    execute_script(database, _INDEXES)
    database.execute(
        CREATE_VISIBLE_INCOMING_INDEX.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
    )
    initialize_media_schema(database)
    initialize_sent_media_schema(database)
    for (kind, _), sql in HEARD_OBJECTS.items():
        prefix = f"CREATE {kind.upper()} "
        database.execute(sql.replace(prefix, prefix + "IF NOT EXISTS ", 1))
