"""Index incoming messages visible in the conversation catalog (D404)."""

from alembic import context, op

from aureus.common.inbox_message_schema import (
    ADD_ATTACHMENTS,
    ADD_DIRECTION,
    CREATE_VISIBLE_INCOMING_INDEX,
    VISIBLE_INCOMING_INDEX,
)
from aureus.core.schema_matching import matches_definition

revision = "0024_visible_incoming"
down_revision = "0023_jargon_support"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Accept an existing standalone index only if its definition matches."""
    if not context.is_offline_mode():
        connection = op.get_bind()
        columns = {
            row[1] for row in connection.exec_driver_sql("PRAGMA table_info(inbox_messages)")
        }
        if "direction" not in columns:
            if "attachments" not in columns:
                op.execute(ADD_ATTACHMENTS)
            op.execute(ADD_DIRECTION)
        existing = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?",
            (VISIBLE_INCOMING_INDEX,),
        ).scalar_one_or_none()
        if existing is not None:
            if not matches_definition(
                ("index", VISIBLE_INCOMING_INDEX), existing, (CREATE_VISIBLE_INCOMING_INDEX,)
            ):
                raise ValueError(f"Unexpected index definition: {VISIBLE_INCOMING_INDEX}")
            return
    op.execute(CREATE_VISIBLE_INCOMING_INDEX)


def downgrade() -> None:
    """Keep the message history, including directions added for legacy rows."""
    op.drop_index(VISIBLE_INCOMING_INDEX, table_name="inbox_messages")
