"""Keep a monotonic per-memo edit revision (D506)."""

from alembic import context, op

from aureus.core.memos_schema import MEMO_REVISION_COLUMN, MEMOS_TABLE, VERSIONED_MEMOS_TABLE
from aureus.core.schema_matching import matches_definition

revision = "0033_memo_revisions"
down_revision = "0032_memos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve memo IDs, the autoincrement sequence and the updated-at index."""
    if not context.is_offline_mode():
        key = ("table", "memos")
        existing = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
            .scalar_one_or_none()
        )
        if matches_definition(key, existing, (VERSIONED_MEMOS_TABLE,)):
            return
        if not matches_definition(key, existing, (MEMOS_TABLE,)):
            raise ValueError("Unexpected table definition for memos")
    op.execute(f"ALTER TABLE memos ADD COLUMN {MEMO_REVISION_COLUMN}")


def downgrade() -> None:
    """Prevent downgrades from discarding recorded revisions."""
    if (
        not context.is_offline_mode()
        and op.get_bind().exec_driver_sql("SELECT 1 FROM memos LIMIT 1").first()
    ):
        raise ValueError("旧版无法保留已有备忘录的版本号")
    op.execute("ALTER TABLE memos DROP COLUMN revision")
