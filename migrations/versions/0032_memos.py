"""Create the memos table and clear legacy associative thought to-dos (D501)."""

from alembic import context, op

from aureus.core.memos_schema import (
    MEMOS_OBJECTS,
    MEMOS_TABLE,
    MEMOS_UPDATED_INDEX,
    VERSIONED_MEMOS_TABLE,
)
from aureus.core.schema_matching import matches_definition

revision = "0032_memos"
down_revision = "0031_feedback_responses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the memo table/index idempotently and purge legacy intent rows."""
    for key, statement in MEMOS_OBJECTS.items():
        if not context.is_offline_mode():
            existing = (
                op.get_bind()
                .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
                .scalar_one_or_none()
            )
            if existing is not None:
                # Replaying the chain on an unversioned import can encounter 0033 already.
                supported = (
                    (statement, VERSIONED_MEMOS_TABLE) if key[0] == "table" else (statement,)
                )
                if not matches_definition(key, existing, supported):
                    raise ValueError(f"Unexpected {key[0]} definition for {key[1]}")
                continue
        op.execute(statement)
    op.execute("DELETE FROM open_loops WHERE intent IS NOT NULL")


def downgrade() -> None:
    """Refuse to drop memos when user or bot entries exist."""
    if (
        not context.is_offline_mode()
        and op.get_bind().exec_driver_sql("SELECT 1 FROM memos LIMIT 1").first()
    ):
        raise ValueError("旧版无法表示已有的备忘录")
    op.drop_index("idx_memos_updated", table_name="memos")
    op.drop_table("memos")


__all__ = ["MEMOS_TABLE", "MEMOS_UPDATED_INDEX", "downgrade", "upgrade"]
