"""验证收件箱 schema 使用公共事务内 SQLite 脚本执行器。"""

import sqlite3

from aureus.heartbeat.inbox_schema import initialize_inbox_schema


def test_initialize_inbox_schema_executes_trigger_statements_in_caller_transaction() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN")
        initialize_inbox_schema(connection)
        connection.execute(
            """INSERT INTO inbox_conversations
               (platform, account_id, kind, recipient_id, temporary_group_id, name)
               VALUES ('test', '1', 'private', '1', '', 'fixture')"""
        )
        connection.execute(
            """INSERT INTO inbox_messages
               (conversation_id, message_id, sender_id, sender_name, content,
                visibility, trust, mentioned, timestamp)
               VALUES (1, 'message', '1', 'fixture', 'hello', 'private', 'trusted', 0, 'now')"""
        )
        assert (
            connection.execute(
                "SELECT high_water FROM inbox_message_sequence WHERE id = 1"
            ).fetchone()[0]
            == 1
        )

        connection.rollback()
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'inbox_messages'"
            ).fetchone()
            is None
        )
    finally:
        connection.close()
