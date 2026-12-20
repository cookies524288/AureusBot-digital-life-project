"""Default all QQ groups to no moderation authority (D462)."""

from alembic import context, op

from aureus.common.qq_moderation import MODERATION_SCHEMA
from aureus.core.schema_matching import matches_definition

revision = "0030_qq_moderation"
down_revision = "0029_memory_exclusions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No prior session preference qualifies as a moderation grant."""
    key = ("table", "qq_moderation")
    if not context.is_offline_mode():
        existing = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
            .scalar_one_or_none()
        )
        if existing is not None:
            if not matches_definition(key, existing, (MODERATION_SCHEMA,)):
                raise ValueError("Unexpected QQ moderation table definition")
            return
    op.execute(MODERATION_SCHEMA)


def downgrade() -> None:
    """Prevent silent loss of live permissions."""
    if (
        not context.is_offline_mode()
        and op.get_bind()
        .exec_driver_sql("SELECT 1 FROM qq_moderation WHERE level!='off' LIMIT 1")
        .first()
    ):
        raise ValueError("Revoke QQ moderation grants before downgrade")
    op.drop_table("qq_moderation")
