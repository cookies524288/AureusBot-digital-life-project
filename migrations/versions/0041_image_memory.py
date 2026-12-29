"""Fence existing originals and install long-term image memory (D524–D528)."""

from sqlite3 import Connection

from alembic import context, op

from aureus.common.image_memory_schema import (
    IMAGE_MEMORY_OBJECTS,
    IMAGE_SUPPORT_INDEXES,
    cutover_sql,
    open_image_memory,
)
from aureus.common.sqlite_script import normalize_sql

revision = "0041_image_memory"
down_revision = "0040_sent_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Install only references and the live boundary, never historical jobs or assets."""
    if context.is_offline_mode():
        for sql in IMAGE_MEMORY_OBJECTS.values():
            op.execute(sql)
        op.execute(cutover_sql({"inbox_messages", "inbox_message_sequence"}))
        return
    connection = op.get_bind().connection.driver_connection
    assert isinstance(connection, Connection)
    open_image_memory(connection)


def downgrade() -> None:
    """Check the entire generation before dropping any object."""
    if context.is_offline_mode():
        raise ValueError("离线降级无法核验图片记忆和处理进度")
    tables = [name for kind, name in reversed(IMAGE_MEMORY_OBJECTS) if kind == "table"]
    for name in tables:
        predicate = " WHERE sequence>0" if name == "memory_image_cutover" else ""
        if op.get_bind().exec_driver_sql(f"SELECT 1 FROM {name}{predicate} LIMIT 1").first():
            raise ValueError("旧版无法保留图片记忆、来源范围或处理进度")
    for (_, name), sql in IMAGE_SUPPORT_INDEXES.items():
        definition = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (name,))
            .scalar()
        )
        if not definition or normalize_sql(definition) != normalize_sql(sql):
            raise ValueError(f"Unexpected index definition for {name}")
    for _, name in IMAGE_SUPPORT_INDEXES:
        op.drop_index(name)
    for name in tables:
        op.drop_table(name)
