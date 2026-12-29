"""Bind confirmed QQ media to their outgoing Inbox rows (D520)."""

from sqlite3 import Connection

from alembic import context, op

from aureus.common.inbox_sent_media_schema import SENT_MEDIA_OBJECTS, initialize_sent_media_schema

revision = "0040_sent_media"
down_revision = "0039_history_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Install the same definitions as a standalone Inbox without inferring old links."""
    if context.is_offline_mode():
        for sql in SENT_MEDIA_OBJECTS.values():
            op.execute(sql)
        return
    connection = op.get_bind().connection.driver_connection
    assert isinstance(connection, Connection)
    initialize_sent_media_schema(connection)


def downgrade() -> None:
    """Prevent deleting links or leaving captions unreadable by the previous reader."""
    if context.is_offline_mode():
        raise ValueError("离线降级无法核验已发送媒体和图片说明")
    database = op.get_bind()
    if (
        database.exec_driver_sql("SELECT 1 FROM inbox_sent_media LIMIT 1").first()
        or database.exec_driver_sql(
            """SELECT 1 FROM inbox_messages m, json_each(m.image_notes) note
               WHERE note.type='array' AND json_extract(note.value,'$[0]')
                  IN ('vlm_direct','vlm_exact') LIMIT 1"""
        ).first()
        or database.exec_driver_sql(
            """SELECT 1 FROM inbox_messages m, json_tree(m.components) part
               WHERE part.key IN ('forward_media_slots','media_slots') LIMIT 1"""
        ).first()
    ):
        raise ValueError("旧版无法保留已发送媒体或新版图片说明")
    for kind, name in reversed(SENT_MEDIA_OBJECTS):
        op.execute(f"DROP {kind.upper()} {name}")
