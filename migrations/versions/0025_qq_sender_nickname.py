"""Retain the QQ nickname alongside the original console display (D417)."""

from alembic import context, op

from aureus.common.inbox_message_schema import ADD_SENDER_NICKNAME

revision = "0025_qq_sender_nickname"
down_revision = "0024_visible_incoming"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Accept the nullable text column installed by a standalone inbox."""
    if not context.is_offline_mode():
        for row in op.get_bind().exec_driver_sql("PRAGMA table_info(inbox_messages)"):
            if row[1] == "sender_nickname":
                if row[2].upper() != "TEXT" or row[3] or row[4] is not None:
                    raise ValueError("Unexpected column definition: inbox_messages.sender_nickname")
                return
    op.execute(ADD_SENDER_NICKNAME)


def downgrade() -> None:
    """Keep all original display names and read watermarks."""
    op.execute("ALTER TABLE inbox_messages DROP COLUMN sender_nickname")
