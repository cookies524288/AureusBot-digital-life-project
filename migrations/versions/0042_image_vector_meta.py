"""Bind newly completed Inbox vectors to their actual embedding space and source."""

from sqlite3 import Connection

from alembic import context, op

from aureus.common.image_vector_schema import IMAGE_VECTOR_OBJECTS, open_image_vectors

revision = "0042_image_vector_meta"
down_revision = "0041_image_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve existing vector IDs and defer any historical encoding to its owner."""
    if context.is_offline_mode():
        for sql in IMAGE_VECTOR_OBJECTS.values():
            op.execute(sql)
        return
    connection = op.get_bind().connection.driver_connection
    assert isinstance(connection, Connection)
    open_image_vectors(connection)


def downgrade() -> None:
    """Do not silently discard a verified binding or an unexpected object."""
    if context.is_offline_mode():
        raise ValueError("离线降级无法检查图片向量记录")
    connection = op.get_bind().connection.driver_connection
    assert isinstance(connection, Connection)
    open_image_vectors(connection, validate_only=True)
    if connection.execute("SELECT 1 FROM inbox_image_vector_meta LIMIT 1").fetchone():
        raise ValueError("旧版无法保留图片向量的原件和空间记录")
    op.drop_table("inbox_image_vector_meta")
